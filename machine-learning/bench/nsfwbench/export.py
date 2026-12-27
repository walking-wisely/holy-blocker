"""Writes the artifact the macOS bundle takes: the converted model, its provenance and notices."""

import json
import shutil
import tempfile
from pathlib import Path

from .config import FILES, MODEL_ID, REVISION

VARIANT = ("fp16", "fused")
# Largest difference in any level's probability from PyTorch on the synthetic input.
# The fp16 conversion measured 0.0005 on CPU_ONLY.
TOLERANCE = 0.01
SEED = 0
NOTICES = Path(__file__).parent / "notices"


class ExportFailed(RuntimeError):
    pass


def check_parity(record: dict) -> None:
    if record["status"] != "converted":
        raise ExportFailed(f"conversion failed:\n{record.get('error')}")
    difference = record["parity"]["max_abs_prob_diff"]
    if not difference <= TOLERANCE:
        raise ExportFailed(f"probabilities differ from PyTorch by {difference}, limit {TOLERANCE}")


def write_artifact(out: Path, package: Path, record: dict, probes: tuple[Path, ...] = ()) -> None:
    check_parity(record)
    out.mkdir(parents=True, exist_ok=True)
    for name, source in [("model.mlpackage", package)] + [(probe.name, probe) for probe in probes]:
        shutil.rmtree(out / name, ignore_errors=True)
        shutil.copytree(source, out / name)
    for notice in sorted(NOTICES.iterdir()):
        shutil.copyfile(notice, out / notice.name)
    described = {
        "model": MODEL_ID,
        "revision": REVISION,
        "files": FILES,
        "variant": "-".join(VARIANT),
        "input": "image",
        "max_abs_prob_diff": record["parity"]["max_abs_prob_diff"],
    }
    (out / "model.json").write_text(json.dumps(described, indent=1) + "\n")


def _passthrough(torch):
    """Identity convolutions, so that the probe runs the input preamble where the model runs it.

    Core ML leaves the preamble on the CPU alone or before one 3-channel convolution.
    """
    layers = [torch.nn.Conv2d(3, 64, 3, padding=1, bias=False), torch.nn.Conv2d(64, 3, 1, bias=False)]
    for layer in layers:
        torch.nn.init.dirac_(layer.weight)
    return torch.nn.Sequential(*layers)


def export(cache: Path, out: Path, seed_from: Path | None = None) -> dict:
    import torch

    from .convert import convert_pixel_model, convert_tensor_probe, load_torch, pixel_parity
    from .fetch import fetch

    fetch(cache, seed_from)
    precision, attention = VARIANT
    with tempfile.TemporaryDirectory() as work:
        package = Path(work) / "model.mlpackage"
        probe = Path(work) / "input_probe.mlpackage"
        tensor_probe = Path(work) / "tensor_probe.mlpackage"
        converted = convert_pixel_model(load_torch(cache, attention), package, precision, "logits")
        convert_pixel_model(_passthrough(torch), probe, precision, "normalized")
        convert_tensor_probe(tensor_probe, precision)
        record = {"status": "converted", "parity": pixel_parity(converted, cache, SEED)}
        write_artifact(out, package, record, (probe, tensor_probe))
    return record
