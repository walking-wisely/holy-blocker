import json
from pathlib import Path

from .hashing import sha256_tree


class StaleModel(RuntimeError):
    pass


def record_converted(models: Path, variant: str, record: dict) -> dict:
    if record["status"] == "converted":
        record = {**record, "package_sha256": sha256_tree(models / f"{variant}.mlpackage")}
    (models / f"{variant}.json").write_text(json.dumps(record))
    return record


def load_converted(models: Path, variant: str, revision: str) -> tuple[dict, Path | None]:
    sidecar = models / f"{variant}.json"
    if not sidecar.is_file():
        raise StaleModel(f"{variant}: nothing cached, run the convert stage")
    record = json.loads(sidecar.read_text())
    if record["revision"] != revision:
        raise StaleModel(f"{variant}: cached from revision {record['revision']}, pinned {revision}")
    if record["status"] != "converted":
        return record, None
    package = models / f"{variant}.mlpackage"
    if not package.is_dir() or sha256_tree(package) != record["package_sha256"]:
        raise StaleModel(f"{variant}: cached package changed since conversion")
    return record, package
