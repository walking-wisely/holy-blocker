import importlib.metadata
import logging
import time
import traceback
import warnings
from pathlib import Path

import coremltools as ct
import numpy as np
import torch

from .ane_attention import use_ane_attention
from .cache import record_converted
from .config import (
    ARCHITECTURE,
    FILES,
    INPUT_SHAPE,
    LABELS,
    MEAN,
    REVISION,
    STD,
    VARIANTS,
    WEIGHT_PREFIX,
)
from .fetch import weights_dir
from .hashing import verify_files


def load_torch(cache: Path, attention: str) -> torch.nn.Module:
    import timm
    from safetensors.torch import load_file

    verify_files(weights_dir(cache), FILES)
    state = load_file(weights_dir(cache) / "model.safetensors")
    model = timm.create_model(ARCHITECTURE, num_classes=len(LABELS))
    model.load_state_dict({k.removeprefix(WEIGHT_PREFIX): v.float() for k, v in state.items()}, strict=True)
    for module in model.modules():
        if hasattr(module, "fused_attn"):
            module.fused_attn = attention == "fused"
    if attention == "ane":
        use_ane_attention(model)
    return model.eval()


def synthetic_input(seed: int) -> torch.Tensor:
    pixels = torch.rand(INPUT_SHAPE, generator=torch.Generator().manual_seed(seed))
    mean, std = (torch.tensor(v).reshape(1, 3, 1, 1) for v in (MEAN, STD))
    return (pixels - mean) / std


def _workarounds() -> list[str]:
    numpy = importlib.metadata.version("numpy")
    if tuple(int(p) for p in numpy.split(".")[:2]) >= (2, 4):
        return []
    return [
        f"numpy {numpy} is locked below 2.4: with 2.5.5 coremltools 9.0 fails on an int op with "
        "'only 0-dimensional arrays can be converted to Python scalars'"
    ]


class _Errors(logging.Handler):
    def __init__(self):
        super().__init__(logging.ERROR)
        self.messages = []

    def emit(self, record):
        self.messages.append(record.getMessage())


def _convert_one(cache: Path, package: Path, precision: str, attention: str, x, reference) -> dict:
    model = load_torch(cache, attention)
    log = _Errors()
    logging.getLogger("coremltools").addHandler(log)
    started = time.monotonic()
    try:
        with warnings.catch_warnings(record=True) as caught, torch.no_grad():
            warnings.simplefilter("always")
            traced = torch.jit.trace(model, x, check_trace=False)
            tracer_warnings = sorted(
                {str(w.message) for w in caught if issubclass(w.category, torch.jit.TracerWarning)}
            )
            converted = ct.convert(
                traced,
                inputs=[ct.TensorType(name="image", shape=x.shape)],
                outputs=[ct.TensorType(name="logits")],
                convert_to="mlprogram",
                compute_precision=ct.precision.FLOAT16 if precision == "fp16" else ct.precision.FLOAT32,
                minimum_deployment_target=ct.target.macOS15,
                compute_units=ct.ComputeUnit.CPU_ONLY,
            )
        seconds = time.monotonic() - started
        converted.save(str(package))
        logits = torch.from_numpy(np.asarray(converted.predict({"image": x.numpy()})["logits"], np.float32))
    except Exception:
        return {"status": "failed", "error": traceback.format_exc(), "log_errors": log.messages}
    finally:
        logging.getLogger("coremltools").removeHandler(log)

    # coremltools has no public accessor for the converted program with its torch module scopes.
    operations = converted._mil_program.functions["main"].operations
    scopes = {source.name: source for op in operations for source in op.scopes}
    type_scope = scopes.get("TORCHSCRIPT_MODULE_TYPE")
    probs, expected = logits.softmax(-1)[0], reference.softmax(-1)[0]
    return {
        "status": "converted",
        "seconds": round(seconds, 1),
        "tracer_warnings": tracer_warnings,
        "const_count": sum(op.op_type == "const" for op in operations),
        "mil_ops": [
            {
                "op": op.op_type,
                "outputs": [v.name for v in op.outputs],
                "type_scope": list(op.scopes.get(type_scope, [])),
            }
            for op in operations
            if op.op_type != "const"
        ],
        "parity": {
            "compute_units": "CPU_ONLY",
            "labels": list(LABELS),
            "reference_probs": expected.tolist(),
            "probs": probs.tolist(),
            "max_abs_prob_diff": float((probs - expected).abs().max()),
            "max_abs_logit_diff": float((logits - reference).abs().max()),
        },
    }


def convert(cache: Path, variants: list[str], environment: dict, run_id: str, scrub):
    seed = environment["seed"]
    models = cache / "models"
    models.mkdir(parents=True, exist_ok=True)
    x = synthetic_input(seed)
    with torch.inference_mode():
        reference = load_torch(cache, "fused")(x).clone()
    for variant in variants:
        precision, attention = VARIANTS[variant]
        result = _convert_one(cache, models / f"{variant}.mlpackage", precision, attention, x, reference)
        record = {
            "variant": variant,
            "precision": precision,
            "attention": attention,
            "revision": REVISION,
            "seed": seed,
            "environment": environment,
            "deployment_target": "macOS15",
            "converted_in_run": run_id,
            "workarounds": _workarounds(),
            **result,
        }
        yield record_converted(models, variant, scrub(record))
