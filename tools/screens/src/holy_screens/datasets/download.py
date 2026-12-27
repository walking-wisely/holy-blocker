"""Fetch the approved public datasets, pinned by revision and checksum.

None of them is filtered for adult imagery, so they stay in an owner-only directory outside any
repository and out of Time Machine backups. Nothing here runs anything a dataset contains.
"""

import hashlib
import json
import subprocess
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path.home() / ".cache" / "holy-screens" / "datasets"

_HF = "https://huggingface.co/datasets/{repo}/resolve/{revision}/{path}"
_RICO = "https://storage.googleapis.com/crowdstf-rico-uiuc-4540/rico_dataset_v0.1/"
_CLAY = (
    "https://raw.githubusercontent.com/google-research-datasets/clay/"
    "eca50f8b351a10245d16d1efe72c10d266d7f528/"
)


@dataclass(frozen=True)
class File:
    dataset: str
    name: str
    url: str
    size: int
    sha256: str


def _hf(dataset, repo, revision, name, size, sha256):
    url = _HF.format(repo=repo, revision=revision, path=f"data/{name}")
    return File(dataset, name, url, size, sha256)


_SCREEN2AX = ("screen2ax", "macpaw-research/Screen2AX-Element",
              "1077e7cb5b8a05aeec67a8477cfc5a4a4da63bd7")  # fmt: skip
_WEBUI = ("webui", "biglab/webui-7k-elements", "9074021bf56a046dce359daf0e5d5dd85e5a033d")

FILES = [
    _hf(*_SCREEN2AX, "test-00000-of-00001.parquet", 17020460,
        "759beb48cca04af9e00352d1f3f13352333506c89e786b8bab9c825597828f73"),
    _hf(*_SCREEN2AX, "train-00000-of-00001.parquet", 86247049,
        "61e65730ef578d4ced9e8554e83c645bbd6aa5034178a944acc4ebd9fe078443"),
    _hf(*_SCREEN2AX, "valid-00000-of-00001.parquet", 16120501,
        "980197d902d3a4400c74f882ab69ae9e651ac33f5c90678bbf77b47e508107c2"),
    _hf(*_WEBUI, "train-00000-of-00004.parquet", 315882468,
        "5e6ec637da2c4f455793fa68358eca8d092e38b4a4026fbabdd82a5acd2ffdd1"),
    _hf(*_WEBUI, "train-00001-of-00004.parquet", 317067947,
        "d038c130436f37f08148a8c021d77ddc002b570e082094d654b4828e35ed7b48"),
    _hf(*_WEBUI, "train-00002-of-00004.parquet", 334638536,
        "a60baf9e09b93961b2ca2730ce5feaae3b8b87cb1da53d198ae86608e3ee17a7"),
    _hf(*_WEBUI, "train-00003-of-00004.parquet", 340222177,
        "60635e9f30fd48e30beab5832acd4c142f2c4c83ff60dab45102807f7088cd9f"),
    File("rico", "unique_uis.tar.gz", _RICO + "unique_uis.tar.gz", 6471262799,
         "53f0374357273f22aee5359b7d9254b4bd9fc80f4f0c3aa9133899ee2d6976f1"),
    File("rico", "ui_details.csv", _RICO + "ui_details.csv", 2405809,
         "0b80662bf5e06a480dcf382f64510a93107e5018ec56453ccff082ae4e4f4bc6"),
    File("rico", "semantic_annotations.zip", _RICO + "semantic_annotations.zip", 157800634,
         "c5c11d750cb9505e45a0ee57f2bb6186d6448f005bd8731615181310aeea0d70"),
    File("rico", "clay_labels.csv", _CLAY + "clay_labels.csv", 24464810,
         "325204b6f04b1297b29894cc11c728427162776afb298cbb0f2a9111b8e2e6db"),
]  # fmt: skip


def private_dir(path: Path) -> Path:
    """Owner-only and excluded from backups."""
    path = path.resolve()
    if any((parent / ".git").exists() for parent in (path, *path.parents)):
        raise ValueError(f"refusing to write inside a repository: {path}")
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    if sys.platform == "darwin":
        subprocess.run(["/usr/bin/tmutil", "addexclusion", str(path)], check=True)
    return path


def sha256_of(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _copy(source, out, room: int, name: str) -> None:
    while chunk := source.read(1 << 20):
        room -= len(chunk)
        if room < 0:
            Path(out.name).unlink()
            raise ValueError(f"{name}: more than the pinned size was served")
        out.write(chunk)


def fetch(file: File, root: Path, attempts: int = 6) -> Path:
    target = root / "raw" / file.dataset / file.name
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if target.exists() and target.stat().st_size == file.size:
        if sha256_of(target) == file.sha256:
            return target
        target.unlink()
    partial = target.with_name(target.name + ".part")
    for attempt in range(1, attempts + 1):
        have = partial.stat().st_size if partial.exists() else 0
        if have >= file.size:
            break
        request = urllib.request.Request(file.url)
        if have:
            request.add_header("Range", f"bytes={have}-")
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                if not response.url.startswith("https://"):
                    raise ValueError(f"{file.name}: not served over https")
                mode = "ab" if response.status == 206 else "wb"
                with partial.open(mode) as out:
                    _copy(response, out, file.size - out.tell(), file.name)
        except OSError:
            if attempt == attempts:
                raise
    got = sha256_of(partial)
    if got != file.sha256:
        partial.unlink()
        raise ValueError(f"{file.name}: sha256 {got}, expected {file.sha256}")
    partial.replace(target)
    return target


def download(datasets: list[str], root: Path = ROOT) -> None:
    private_dir(root)
    for file in FILES:
        if file.dataset in datasets:
            path = fetch(file, root)
            print(json.dumps({"file": str(path.relative_to(root)), "sha256": file.sha256}))
