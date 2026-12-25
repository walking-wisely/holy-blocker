"""torch -> .tflite through litert-torch, fp16 weight casting, and parity on the LiteRT CPU interpreter."""

import collections
import contextlib
import json
import time
import traceback
from pathlib import Path

import numpy as np
import torch

from nsfwbench.config import LABELS, REVISION
from nsfwbench.hashing import sha256_file
from nsfwbench.torchmodel import load_torch, synthetic_input

from .rank4 import rank4_rope

# name -> (weight precision, attention, rank-4 RoPE); "perhead" is nsfwbench/ane_attention.py
VARIANTS = {
    f"{precision}-{name}": (precision, attention, rank4)
    for name, attention, rank4 in (("fused", "fused", False), ("perhead", "ane", False), ("rank4", "fused", True))
    for precision in ("fp32", "fp16")
}


def interpreter(path: Path, threads: int, *, delegates: bool = True):
    from ai_edge_litert.interpreter import Interpreter, OpResolverType

    resolver = OpResolverType.AUTO if delegates else OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES
    loaded = Interpreter(model_path=str(path), num_threads=threads, experimental_op_resolver_type=resolver)
    loaded.allocate_tensors()
    return loaded


def predict(loaded, x: np.ndarray) -> np.ndarray:
    loaded.set_tensor(loaded.get_input_details()[0]["index"], x)
    loaded.invoke()
    return loaded.get_tensor(loaded.get_output_details()[0]["index"]).copy()


def census(path: Path) -> dict:
    """Ops as stored in the file, and those touching a tensor of rank 5 or more."""
    loaded = interpreter(path, 1, delegates=False)
    ranks = {t["index"]: len(t["shape"]) for t in loaded.get_tensor_details()}
    ops, wide = collections.Counter(), collections.Counter()
    for op in loaded._get_ops_details():
        ops[op["op_name"]] += 1
        if any(ranks.get(int(i), 0) > 4 for i in [*op["inputs"], *op["outputs"]]):
            wide[op["op_name"]] += 1
    return {"ops": dict(sorted(ops.items())), "ops_over_rank_4": dict(sorted(wide.items()))}


def _export_fp32(cache: Path, attention: str, rank4: bool, x: torch.Tensor, path: Path) -> None:
    import litert_torch

    with rank4_rope() if rank4 else contextlib.nullcontext():
        litert_torch.convert(load_torch(cache, attention), (x,)).export(str(path))


def _cast_fp16(source: Path, path: Path) -> None:
    from litert_quantizer import qtyping, quantizer
    from litert_quantizer.algorithm_manager import AlgorithmName

    casting = quantizer.Quantizer(str(source))
    casting.update_quantization_recipe(
        regex=".*",
        operation_name=qtyping.TFLOperationName.ALL_SUPPORTED,
        op_config=qtyping.OpQuantizationConfig(
            weight_tensor_config=qtyping.TensorQuantizationConfig(num_bits=16, dtype=qtyping.TensorDataType.FLOAT),
            compute_precision=qtyping.ComputePrecision.FLOAT,
            explicit_dequantize=True,
        ),
        algorithm_key=AlgorithmName.FLOAT_CASTING,
    )
    casting.quantize().export_model(path, overwrite=True)


def convert(cache: Path, variants: list[str], seed: int, scrub) -> dict:
    models = cache / "models"
    models.mkdir(parents=True, exist_ok=True)
    x = synthetic_input(seed)
    with torch.inference_mode():
        reference = load_torch(cache, "fused")(x)[0].softmax(-1)
    records = []
    for variant in variants:
        precision, attention, rank4 = VARIANTS[variant]
        path = models / f"{variant}.tflite"
        record = {"variant": variant, "seed": seed, "revision": REVISION}
        started = time.monotonic()
        try:
            fp32 = models / f"{variant.replace(precision, 'fp32')}.tflite"
            if precision == "fp32" or not fp32.is_file():
                _export_fp32(cache, attention, rank4, x, fp32)
            if precision == "fp16":
                _cast_fp16(fp32, path)
            logits = torch.from_numpy(predict(interpreter(path, 4), x.numpy()))[0]
            record |= {
                "status": "converted",
                "seconds": round(time.monotonic() - started, 1),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
                "parity": {
                    "runtime": "LiteRT CPU on the Mac",
                    "labels": list(LABELS),
                    "reference_probs": reference.tolist(),
                    "probs": logits.softmax(-1).tolist(),
                    "max_abs_prob_diff": float((logits.softmax(-1) - reference).abs().max()),
                },
                **census(path),
            }
        except Exception:
            record |= {"status": "failed", "error": scrub(traceback.format_exc())}
        (models / f"{variant}.json").write_text(json.dumps(record))
        print(f"{variant}: {record['status']}", flush=True)
        records.append(record)
    return {"variants": records}


def load_converted(cache: Path, variant: str) -> tuple[dict, Path]:
    models = cache / "models"
    sidecar, path = models / f"{variant}.json", models / f"{variant}.tflite"
    if not sidecar.is_file():
        raise RuntimeError(f"{variant}: nothing cached, run the convert stage")
    record = json.loads(sidecar.read_text())
    if record["revision"] != REVISION or record["status"] != "converted" or sha256_file(path) != record["sha256"]:
        raise RuntimeError(f"{variant}: no usable cached conversion, run the convert stage")
    return record, path
