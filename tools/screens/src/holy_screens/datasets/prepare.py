"""Write each dataset as screenshots with truth files, the layout the finder and evaluator read.

Archive members are read by name into files named here, so no path from an archive is used.
"""

import csv
import io
import json
import re
import shutil
import sys
import tarfile
import zipfile
from pathlib import Path

from PIL import Image

from . import convert
from .download import private_dir

_SUFFIXES = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
_RICO_MEMBER = re.compile(r"^combined/(\d+)\.(jpg|json)$")
_MEMBER_LIMIT = 20 * 1024 * 1024
DATASETS = ("screen2ax", "webui", "rico")


def prepare(dataset: str, root: Path) -> dict:
    if dataset not in DATASETS:
        raise ValueError(f"unknown dataset {dataset!r}")
    out = private_dir(root) / dataset
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(mode=0o700)
    screens, failures = [], []
    for screen_id, data, build in {"screen2ax": _screen2ax, "webui": _webui, "rico": _rico}[
        dataset
    ](root):
        try:
            with Image.open(io.BytesIO(data)) as image:
                suffix = _SUFFIXES[image.format]
                truth = build(*image.size)
        except (OSError, KeyError, ValueError, Image.DecompressionBombError) as error:
            failures.append(f"{screen_id}: {type(error).__name__}: {error}")
            continue
        (out / f"{screen_id}.{suffix}").write_bytes(data)
        (out / f"{screen_id}.json").write_text(
            json.dumps({"id": screen_id} | truth, separators=(",", ":"))
        )
        screens.append(screen_id)
    (out / "manifest.json").write_text(json.dumps({"screens": screens}))
    for failure in failures[:20]:
        print(failure, file=sys.stderr)
    return {"dataset": dataset, "screens": len(screens), "failed": len(failures)}


def _parquet_rows(root: Path, dataset: str):
    import pyarrow.parquet as parquet

    for path in sorted((root / "raw" / dataset).glob("*.parquet")):
        for batch in parquet.ParquetFile(path).iter_batches(batch_size=32):
            yield from batch.to_pylist()


def _screen2ax(root):
    for number, row in enumerate(_parquet_rows(root, "screen2ax")):
        build = lambda w, h, row=row: convert.screen2ax(
            row["objects"], w, h, row["image"]["path"]
        )
        yield f"{number:06}", row["image"]["bytes"], build


def _webui(root):
    for number, row in enumerate(_parquet_rows(root, "webui")):
        build = lambda w, h, row=row: convert.webui(
            row["labels"], row["contentBoxes"], row["key_name"], row["image"]["path"], w, h
        )
        yield f"{number:06}", row["image"]["bytes"], build


def _rico(root):
    raw = root / "raw" / "rico"
    with (raw / "ui_details.csv").open(newline="") as handle:
        packages = {r["UI Number"]: r["App Package Name"] for r in csv.DictReader(handle)}
    labels = {}
    with (raw / "clay_labels.csv").open(newline="") as handle:
        for row in csv.DictReader(handle):
            labels.setdefault(row["screen_id"], {})[row["node_id"]] = int(row["label"])

    stage = root / "rico-stage"
    stage.mkdir(mode=0o700, exist_ok=True)
    with tarfile.open(raw / "unique_uis.tar.gz", "r|gz") as archive:
        for member in archive:
            match = _RICO_MEMBER.match(member.name)
            if not match or match[1] not in labels or not member.isfile():
                continue
            if member.size <= _MEMBER_LIMIT:
                data = archive.extractfile(member).read()
                (stage / f"{int(match[1])}.{match[2]}").write_bytes(data)

    with zipfile.ZipFile(raw / "semantic_annotations.zip") as notes:
        names = set(notes.namelist())
        for screen_id in sorted(labels, key=int):
            picture, hierarchy = stage / f"{screen_id}.jpg", stage / f"{screen_id}.json"
            if not picture.exists() or not hierarchy.exists():
                print(f"{screen_id}: not in the archive", file=sys.stderr)
                continue
            name = f"semantic_annotations/{screen_id}.json"
            semantic = json.loads(notes.read(name)) if name in names else None

            def build(w, h, screen_id=screen_id, hierarchy=hierarchy, semantic=semantic):
                tree = json.loads(hierarchy.read_bytes())["activity"]["root"]
                package = packages.get(screen_id, f"unknown-{screen_id}")
                return convert.rico(tree, labels[screen_id], semantic, w, h, package)

            yield f"{int(screen_id):06}", picture.read_bytes(), build
    shutil.rmtree(stage)
