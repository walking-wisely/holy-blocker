import shutil
import urllib.request
from pathlib import Path

from .config import FILES, MODEL_ID, REVISION
from .hashing import HashMismatch, sha256_file, verify_files


def weights_dir(cache: Path) -> Path:
    return cache / "hf" / REVISION


def fetch(cache: Path, seed_from: Path | None = None) -> dict:
    target = weights_dir(cache)
    target.mkdir(parents=True, exist_ok=True)
    origin = {}
    for name, digest in FILES.items():
        path = target / name
        if path.is_file() and sha256_file(path) == digest:
            origin[name] = "cached"
            continue
        partial = path.with_name(name + ".part")
        if seed_from and (seed_from / name).is_file():
            shutil.copyfile(seed_from / name, partial)
            origin[name] = "seeded from a local copy"
        else:
            url = f"https://huggingface.co/{MODEL_ID}/resolve/{REVISION}/{name}"
            with urllib.request.urlopen(url) as response, open(partial, "wb") as out:
                shutil.copyfileobj(response, out)
            origin[name] = "downloaded"
        if sha256_file(partial) != digest:
            partial.unlink()
            raise HashMismatch(f"{name}: {origin[name]} file does not match the pinned sha256")
        partial.replace(path)
    return {"revision": REVISION, "sha256": verify_files(target, FILES), "origin": origin}
