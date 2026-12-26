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


def write_artifact(out: Path, package: Path, record: dict) -> None:
    check_parity(record)
    out.mkdir(parents=True, exist_ok=True)
    target = out / "model.mlpackage"
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(package, target)
    for notice in sorted(NOTICES.iterdir()):
        shutil.copyfile(notice, out / notice.name)
    described = {
        "model": MODEL_ID,
        "revision": REVISION,
        "files": FILES,
        "variant": "-".join(VARIANT),
        "max_abs_prob_diff": record["parity"]["max_abs_prob_diff"],
    }
    (out / "model.json").write_text(json.dumps(described, indent=1) + "\n")


def export(cache: Path, out: Path, seed_from: Path | None = None) -> dict:
    import torch

    from .convert import _convert_one, load_torch, synthetic_input
    from .fetch import fetch

    fetch(cache, seed_from)
    x = synthetic_input(SEED)
    with torch.inference_mode():
        reference = load_torch(cache, "fused")(x).clone()
    with tempfile.TemporaryDirectory() as work:
        package = Path(work) / "model.mlpackage"
        record = _convert_one(cache, package, *VARIANT, x, reference)
        write_artifact(out, package, record)
    return record
