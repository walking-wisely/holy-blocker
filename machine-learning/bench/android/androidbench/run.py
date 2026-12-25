"""Push the runtime and models to a device, benchmark each backend, and check the outputs."""

import math
import struct
import tempfile
import time
from pathlib import Path

import torch

from nsfwbench.hashing import verify_files
from nsfwbench.torchmodel import synthetic_input

from . import device as devices
from .convert import load_converted
from .parse import parse_benchmark, parse_peak_kb, strip_timings, verdict
from .pins import BINARIES, RUNTIME, downloads_dir
from .plan import benchmark_args, npu_plan, run_model_args

REMOTE_ROOT = "/data/local/tmp/hb-bench"
INPUT_NAME = "args_0"
OUTPUT_NAME = "output_0"


def compare_outputs(data: bytes, reference: list[float]) -> dict:
    if len(data) != 4 * len(reference):
        return {"error": f"output is {len(data)} bytes, expected {4 * len(reference)}"}
    logits = list(struct.unpack(f"<{len(reference)}f", data))
    if not all(math.isfinite(v) for v in logits):
        return {"error": f"non-finite output: {logits}"}
    probs = torch.tensor(logits).softmax(-1)
    return {"logits": logits, "max_abs_prob_diff": float((probs - torch.tensor(reference)).abs().max())}


def functional(adb, remote: str, model: str, backend: str, reference: list[float]) -> dict:
    """Runs the synthetic input once on the backend and compares the result with PyTorch's."""
    argv = run_model_args(model, backend, remote)
    adb.shell(f"rm -rf {remote}/out && mkdir {remote}/out")
    code, out = adb.execute(remote, argv, timeout=900)
    peak = {"peak_rss_kb": parse_peak_kb(out)}
    with tempfile.TemporaryDirectory() as scratch:
        local = Path(scratch) / "output"
        pulled = adb.run("pull", f"{remote}/out/{OUTPUT_NAME}.raw", str(local))
        if code or pulled.returncode:
            return {**peak, "error": f"run_model exit {code}: " + " / ".join(out.strip().splitlines()[-3:])}
        return {**peak, **compare_outputs(local.read_bytes(), reference)}


def run(adb, cache: Path, run_dir: Path, *, args, device: dict, document: dict, write, scrub) -> None:
    downloads = downloads_dir(cache)
    verify_files(downloads, {name: digest for name, (_, digest) in BINARIES.items()})
    if device["emulator"]:
        # Timings are dropped, so repeating an inference would only cost time.
        args.runs = args.warmup = 1
    vendor = devices.npu_vendor(device["soc_manufacturer"])
    backends = []
    npu_files = []
    for backend in args.backend:
        if backend != "npu":
            backends.append(backend)
            continue
        plan = npu_plan(vendor, has_vendor_libs=args.vendor_libs is not None)
        if "skip" in plan:
            document["skipped"].append({"backend": "npu", "reason": plan["skip"]})
        else:
            backends.append(backend)
            npu_files = plan["files"]
    write(document)

    remote = f"{REMOTE_ROOT}-{run_dir.name}"
    logs = run_dir / "logs"
    logs.mkdir()
    adb.shell(f"mkdir -p {remote}/npu-cache")
    try:
        for name in [*RUNTIME, *npu_files]:
            adb.push(downloads / name, f"{remote}/{name}")
        if args.vendor_libs and "npu" in backends:
            for library in sorted(args.vendor_libs.glob("*.so")):
                adb.push(library, f"{remote}/{library.name}")
        adb.shell(f"chmod 755 {remote}/benchmark_model {remote}/run_model")
        with tempfile.TemporaryDirectory() as scratch:
            raw = Path(scratch) / f"{INPUT_NAME}.raw"
            raw.write_bytes(synthetic_input(args.seed).numpy().astype("<f4").tobytes())
            adb.push(raw, f"{remote}/{raw.name}")
        for variant in args.variant:
            record, path = load_converted(cache, variant)
            adb.push(path, f"{remote}/{path.name}")
            for backend in backends:
                row = _one(adb, remote, path.name, backend, args, device, record, logs, scrub)
                document["runs"].append({"variant": variant, "model_sha256": record["sha256"], **row})
                write(document)
                print(f"{variant} {backend}: {row['verdict']}", flush=True)
            adb.shell(f"rm {remote}/{path.name}")
    finally:
        adb.shell(f"rm -rf {remote}")


def _one(adb, remote, model, backend, args, device, record, logs, scrub) -> dict:
    if not device["emulator"]:
        time.sleep(args.cooldown)
    before = devices.conditions(adb.shell)
    argv = benchmark_args(
        model, backend, remote,
        threads=args.threads, runs=args.runs, warmup=args.warmup,
    )
    code, out = adb.execute(remote, argv, timeout=args.timeout)
    after = devices.conditions(adb.shell)
    parsed = parse_benchmark(out)
    if device["emulator"]:
        out, parsed["timings"] = strip_timings(out), {}
    log = logs / f"{model.removesuffix('.tflite')}-{backend}.txt"
    log.write_text(scrub(out))
    row = {
        "backend": backend,
        "argv": argv,
        "exit": code,
        "verdict": verdict(parsed, backend, code),
        "before": before,
        "after": after,
        **{k: parsed[k] for k in ("timings", "memory", "nodes", "unsupported", "gpu_backend", "errors")},
        "functional": scrub(functional(adb, remote, model, backend, record["parity"]["reference_probs"])),
    }
    if row["verdict"] == "failed":
        tail = parsed["errors"][-3:] or out.strip().splitlines()[-3:]
        row["error"] = scrub(f"exit {code}: " + " / ".join(tail))
    return row
