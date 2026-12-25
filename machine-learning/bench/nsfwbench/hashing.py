import hashlib
from pathlib import Path


class HashMismatch(RuntimeError):
    pass


def sha256_file(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def sha256_tree(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(f"{path.relative_to(root).as_posix()}\0{sha256_file(path)}\n".encode())
    return digest.hexdigest()


def sha256_sources(root: Path) -> str:
    digest = hashlib.sha256()
    for path in [root / "bench.py", *sorted((root / "nsfwbench").rglob("*.py"))]:
        digest.update(f"{path.relative_to(root).as_posix()}\0{sha256_file(path)}\n".encode())
    return digest.hexdigest()


def verify_files(directory: Path, pins: dict[str, str]) -> dict[str, str]:
    if not pins:
        raise ValueError("no pinned hashes")
    for name, expected in pins.items():
        path = directory / name
        if not path.is_file():
            raise HashMismatch(f"{name}: missing")
        actual = sha256_file(path)
        if actual != expected:
            raise HashMismatch(f"{name}: sha256 {actual}, pinned {expected}")
    return dict(pins)
