"""Google's LiteRT Android arm64 binaries, pinned by bucket generation and sha256."""

import shutil
import urllib.request
from pathlib import Path

from nsfwbench.hashing import HashMismatch, sha256_file

LITERT_VERSION = "2.5.0"
BASE_URL = f"https://storage.googleapis.com/litert/binaries/{LITERT_VERSION}/android_arm64"

BINARIES = {
    "benchmark_model": (1797466587831028, "391dbcc76ffa29f7047b743c1900897bfaf0d8009ba169ee70744a74e72d7dca"),
    "run_model": (1797466587881373, "07f6392a9b34504a8cd36958597eaf976fc9a14a3049e0a124ee339dbb83b5ae"),
    "libLiteRt.so": (1797466587365108, "70e19e7f70e9ae0b5ebb51f4510806ea9ee17dac418478fe24c8602fbf767e1b"),
    "libLiteRtClGlAccelerator.so": (1797466587782814, "612d284f7ccc9fa2fefab2fdba2be49732b82f9d84044c84a0dd09c9263bbc3a"),
    "libLiteRtCompilerPlugin_Qualcomm.so": (1797466587647534, "97cfee8dff2fbb56765a82fd3f0a8b24b3525efead3584cb4b4e7ef8363a5afa"),
    "libLiteRtDispatch_Qualcomm.so": (1797466587123164, "04395a32803ee761446b51ee9ea9d46a63788a8a47dcbc69ff1cc6ac36efa457"),
    "libLiteRtCompilerPlugin_MediaTek.so": (1797466587702817, "08c4ff7fef7f59233addfcfaeaaa31c36e50a1479a85e103df28212a8d995f42"),
    "libLiteRtDispatch_MediaTek.so": (1797466587021349, "af155f8772a814e78680a53ee9152c12a4bf96744003ef99836b1e419c8115c0"),
}
RUNTIME = ("benchmark_model", "run_model", "libLiteRt.so", "libLiteRtClGlAccelerator.so")


def downloads_dir(cache: Path) -> Path:
    return cache / "downloads" / f"litert-{LITERT_VERSION}"


def fetch_binaries(cache: Path) -> dict:
    target = downloads_dir(cache)
    target.mkdir(parents=True, exist_ok=True)
    origin = {}
    for name, (generation, digest) in BINARIES.items():
        path = target / name
        if path.is_file() and sha256_file(path) == digest:
            origin[name] = "cached"
            continue
        partial = path.with_name(name + ".part")
        with urllib.request.urlopen(f"{BASE_URL}/{name}?generation={generation}") as response, open(partial, "wb") as out:
            shutil.copyfileobj(response, out)
        if sha256_file(partial) != digest:
            partial.unlink()
            raise HashMismatch(f"{name}: downloaded file does not match the pinned sha256")
        partial.replace(path)
        origin[name] = "downloaded"
    return {"litert": LITERT_VERSION, "url": BASE_URL, "origin": origin}
