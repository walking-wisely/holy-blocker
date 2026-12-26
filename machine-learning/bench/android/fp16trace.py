"""Finds where a converted model stops working in float16.

`fix` converts the model again with the scaled LayerNorm, into the cache.
`mac` emulates float16 arithmetic on this computer. `device` cuts the model after chosen operators
and runs each piece on a device's GPU delegate. Only synthetic input is used.
"""

import argparse
import contextlib
import json
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import numpy as np  # noqa: E402
import torch  # noqa: E402

from androidbench import device as devices  # noqa: E402
from androidbench import fp16sim as sim  # noqa: E402
from androidbench.convert import VARIANTS, load_converted  # noqa: E402
from androidbench.pins import RUNTIME, downloads_dir  # noqa: E402
from androidbench.plan import run_model_args  # noqa: E402
from nsfwbench.hashing import sha256_file  # noqa: E402
from nsfwbench.torchmodel import load_torch, synthetic_input  # noqa: E402

MODES = {
    "ieee": sim.Mode(),
    "ftz": sim.Mode(flush_subnormals=True),
    "ftz-sums": sim.Mode(flush_subnormals=True, fp16_sums=True),
    "naive-softmax": sim.Mode(naive_softmax=True),
}
REMOTE = "/data/local/tmp/hb-fp16trace"


def overflow_report(rows: list[dict]) -> dict:
    broken = lambda r: r["value"]["inf"] or r["value"]["nan"]  # noqa: E731
    return {
        "first_non_finite": sim.first(rows, broken),
        "first_nan": sim.first(rows, lambda r: r["value"]["nan"]),
        "first_error_over_half": sim.first(rows, lambda r: r["relative_error"] > 0.5),
        "non_finite_operators": sum(1 for r in rows if broken(r)),
        "largest_reference": max((r["reference"]["max_abs"] or 0, r["op"], r["label"]) for r in rows),
        "smallest_reference": min(
            (r["reference"]["min_nonzero"], r["op"], r["label"]) for r in rows if r["reference"]["min_nonzero"]
        ),
    }


def fixed_path(cache: Path, variant: str) -> Path:
    return cache / "models" / f"{variant}-scalednorm.tflite"


def fix(args) -> dict:
    import litert_torch

    from androidbench.rank4 import rank4_rope
    from androidbench.scaled_norm import scaled_norms

    precision, attention, rank4 = VARIANTS[args.variant]
    if precision != "fp32":
        sys.exit("fix converts from the fp32 weights only")
    target = fixed_path(args.cache_dir, args.variant)
    x = synthetic_input(args.seed)
    with rank4_rope() if rank4 else contextlib.nullcontext(), scaled_norms():
        litert_torch.convert(load_torch(args.cache_dir, attention), (x,)).export(str(target))
    return {"model": target.name, "sha256": sha256_file(target)}


def mac(args, path: Path, record: dict) -> dict:
    graph, shapes = sim.Graph(path), sim.tensor_shapes(path)
    x = synthetic_input(args.seed)
    reference = torch.tensor(record["parity"]["reference_probs"])
    modes = {"float32": sim.Mode(fp16=False), **{n: MODES[n] for n in args.mode or MODES}}
    report = {}
    for name, mode in modes.items():
        out, rows, _ = sim.run(graph, x, mode, shapes)
        probs = out.reshape(-1).softmax(-1)
        report[name] = {
            "logits": out.reshape(-1).tolist(),
            "max_abs_prob_diff": float((probs - reference).abs().max()),
            **overflow_report(rows),
        }
        if args.rows:
            (args.rows / f"{args.variant}-{name}.json").write_text(json.dumps(rows))
        print(f"{name}: diff {report[name]['max_abs_prob_diff']:.3g}", file=sys.stderr, flush=True)
    return report


def device(args, path: Path, record: dict) -> dict:
    graph, shapes = sim.Graph(path), sim.tensor_shapes(path)
    probes = sorted(args.op or [len(graph.ops) - 1])
    x = synthetic_input(args.seed)
    _, _, references = sim.run(graph, x, sim.Mode(fp16=False), shapes, keep=frozenset(probes))
    adb = devices.Adb(args.adb, args.serial)
    downloads = downloads_dir(args.cache_dir)
    report = {}
    adb.shell(f"mkdir -p {REMOTE}")
    try:
        for name in RUNTIME:
            adb.push(downloads / name, f"{REMOTE}/{name}")
        adb.shell(f"chmod 755 {REMOTE}/run_model")
        with tempfile.TemporaryDirectory() as scratch:
            scratch = Path(scratch)
            raw = scratch / "args_0.raw"
            raw.write_bytes(x.numpy().astype("<f4").tobytes())
            adb.push(raw, f"{REMOTE}/{raw.name}")
            for probe in probes:
                cut, output = scratch / "cut.tflite", scratch / "output.raw"
                sim.truncate(path, probe, cut)
                adb.push(cut, f"{REMOTE}/cut.tflite")
                adb.shell(f"rm -rf {REMOTE}/out && mkdir {REMOTE}/out")
                code, log = adb.execute(REMOTE, run_model_args("cut.tflite", args.backend, REMOTE), timeout=900)
                output.unlink(missing_ok=True)
                adb.run("pull", f"{REMOTE}/out/output_0.raw", str(output))
                op = graph.ops[probe]
                row = {"kind": op.kind, "label": op.label}
                if code or not output.is_file():
                    row["error"] = log.strip().splitlines()[-3:]
                else:
                    value = torch.from_numpy(np.fromfile(output, "<f4").copy())
                    reference = references[probe].reshape(-1)
                    row |= {"relative_error": sim.relative_error(value, reference), **sim.stats(value)}
                    if op.output == graph.output:
                        probs = value.softmax(-1) - torch.tensor(record["parity"]["reference_probs"])
                        row["max_abs_prob_diff"] = float(probs.abs().max())
                report[probe] = row
                print(probe, json.dumps(row), file=sys.stderr, flush=True)
    finally:
        adb.shell(f"rm -rf {REMOTE}")
    return report


def main(argv) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fix", "mac", "device"])
    parser.add_argument("--variant", default="fp32-rank4", choices=list(VARIANTS))
    parser.add_argument("--model", type=Path, help="a .tflite to trace in place of the variant's")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--mode", action="append", choices=list(MODES), help="mac: default all")
    parser.add_argument("--rows", type=Path, help="mac: folder for the per-operator tables")
    parser.add_argument("--serial", help="device: adb serial")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--backend", default="gpu-fp16", help="device: cpu, gpu-fp16 or gpu-fp32")
    parser.add_argument("--op", action="append", type=int, help="device: cut after this operator, default the last")
    args = parser.parse_args(argv)
    if args.stage == "device" and not args.serial:
        parser.error("device needs --serial, so that no device is picked by accident")
    torch.set_num_threads(args.threads)
    record, path = load_converted(args.cache_dir, args.variant)
    path = args.model or path
    if args.stage == "fix":
        report = fix(args)
    else:
        report = mac(args, path, record) if args.stage == "mac" else device(args, path, record)
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main(sys.argv[1:])
