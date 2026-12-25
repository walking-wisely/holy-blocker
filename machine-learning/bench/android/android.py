"""Android LiteRT conversion and device bench. See README.md."""

import argparse
import datetime
import functools
import hashlib
import importlib.metadata
import json
import platform
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
REPO = BENCH.parents[1]
sys.path.insert(0, str(BENCH))

from androidbench import device as devices  # noqa: E402
from androidbench.convert import VARIANTS  # noqa: E402
from androidbench.pins import BINARIES, LITERT_VERSION, fetch_binaries  # noqa: E402
from androidbench.plan import BACKENDS  # noqa: E402
from androidbench.report import render_convert, render_host, render_run  # noqa: E402
from nsfwbench.config import FILES, MODEL_ID, REVISION  # noqa: E402
from nsfwbench.hashing import sha256_file  # noqa: E402
from nsfwbench.manifest import git_state, run_command  # noqa: E402
from nsfwbench.rawjson import to_json  # noqa: E402
from nsfwbench.scrub import Scrubber, local_scrubber  # noqa: E402



def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=["fetch", "convert", "host", "run", "summarize"])
    parser.add_argument("run_dir", nargs="?", type=Path, help="run folder, for summarize")
    parser.add_argument("--variant", action="append", choices=list(VARIANTS), help="default: all")
    parser.add_argument("--seed", type=int, default=0, help="synthetic input seed")
    parser.add_argument("--threads", type=int, default=4, help="host, run: CPU threads")
    parser.add_argument("--repeats", type=int, default=3, help="host: rounds over all models")
    parser.add_argument("--predicts", type=int, default=5, help="host: timed predicts per round")
    parser.add_argument("--serial", help="run: adb serial or ip:port of the device")
    parser.add_argument("--adb", default="adb")
    parser.add_argument("--backend", action="append", choices=BACKENDS, help="run: default all")
    parser.add_argument("--vendor-libs", type=Path, help="run: folder of NPU vendor .so files")
    parser.add_argument("--runs", type=int, default=30, help="run: timed inferences")
    parser.add_argument("--warmup", type=int, default=2, help="run: untimed inferences first")
    parser.add_argument("--cooldown", type=float, default=30.0, help="run: seconds idle before each benchmark")
    parser.add_argument("--timeout", type=float, default=900.0, help="run: seconds per benchmark")
    parser.add_argument("--seed-from", type=Path, help="fetch: copy matching weights instead of downloading")
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--results-dir", type=Path, default=BENCH / "results")
    args = parser.parse_args(argv)
    args.variant = args.variant or list(VARIANTS)
    args.backend = args.backend or list(BACKENDS)
    if (args.stage == "summarize") != (args.run_dir is not None):
        parser.error("summarize takes a run folder, other stages take none")
    if args.stage == "run" and not args.serial:
        parser.error("run needs --serial, so that no device is picked by accident")
    return args


def manifest(args, argv, run_id: str) -> dict:
    lock = HERE / "uv.lock"
    sources = [HERE / "android.py", *sorted((HERE / "androidbench").glob("*.py"))]
    sources += sorted((BENCH / "nsfwbench").glob("*.py"))
    digest = hashlib.sha256()
    for path in sources:
        digest.update(f"{path.relative_to(BENCH).as_posix()}\0{sha256_file(path)}\n".encode())
    names = sorted({d.name for d in importlib.metadata.distributions()})
    return {
        "run_id": run_id,
        "git": git_state(run_command, REPO),
        "chip": run_command(["sysctl", "-n", "machdep.cpu.brand_string"]).strip(),
        "macos": run_command(["sw_vers", "-productVersion"]).strip(),
        "python": platform.python_version(),
        "packages": {n: importlib.metadata.version(n) for n in names},
        "lock_sha256": sha256_file(lock),
        "source_sha256": digest.hexdigest(),
        "model": {"id": MODEL_ID, "revision": REVISION, "files": FILES},
        "litert_binaries": {"version": LITERT_VERSION, "sha256": {n: d for n, (_, d) in BINARIES.items()}},
        "arguments": list(argv),
    }


def main(argv) -> None:
    args = parse(argv)
    if args.stage == "summarize":
        summary = summarize(args.run_dir)
        (args.run_dir / "summary.md").write_text(summary)
        return
    cache = args.cache_dir.resolve()
    if args.stage == "fetch":
        from nsfwbench.fetch import fetch

        print(json.dumps({"model": fetch(cache, args.seed_from), "runtime": fetch_binaries(cache)}, indent=1))
        return

    scrub = local_scrubber(REPO, cache)
    kind, adb, device = args.stage, None, None
    if args.stage == "run":
        adb = devices.Adb(args.adb, args.serial)
        secrets = {args.serial, adb.shell("getprop ro.serialno").strip()}
        scrub = Scrubber(dict(scrub.paths), {s: "<serial>" for s in secrets if s})
        device = devices.describe(adb.shell)
        kind = "android-emulator" if device["emulator"] else "android-device"
        if device["abi"] != "arm64-v8a":
            sys.exit(f"only arm64-v8a binaries are pinned, the device is {device['abi']}")
    else:
        kind = f"android-{args.stage}"

    now = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{now}-{run_command(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO).strip()}-{kind}"
    header = manifest(args, argv, run_id)
    if device:
        header["device"] = device
    if header["git"]["dirty"]:
        print("warning: uncommitted changes, this run does not match its recorded commit", file=sys.stderr)
    run_dir = args.results_dir.resolve() / run_id
    run_dir.mkdir(parents=True)

    def write(name: str, data) -> None:
        partial = run_dir / f"{name}.partial"
        partial.write_text(to_json(scrub(data)))
        partial.replace(run_dir / name)

    write("manifest.json", header)
    if args.stage == "convert":
        from androidbench.convert import convert

        write("convert.json", convert(cache, args.variant, args.seed, scrub))
    elif args.stage == "host":
        from androidbench.host import compare

        write("host.json", compare(cache, args.variant, seed=args.seed, threads=args.threads, repeats=args.repeats, predicts=args.predicts))
    else:
        from androidbench.run import run

        document = {"runs": [], "skipped": []}
        run(adb, cache, run_dir, args=args, device=device, document=document, write=functools.partial(write, "runs.json"), scrub=scrub)
        write("runs.json", document)
    (run_dir / "summary.md").write_text(scrub(summarize(run_dir)))
    print(scrub(str(run_dir)))


def summarize(run_dir: Path) -> str:
    header = json.loads((run_dir / "manifest.json").read_text())
    for name, render in (
        ("convert.json", render_convert),
        ("host.json", lambda d: render_host(header, d)),
        ("runs.json", lambda d: render_run(header, d)),
    ):
        if (run_dir / name).is_file():
            return render(json.loads((run_dir / name).read_text()))
    sys.exit(f"{run_dir}: nothing to summarize")


if __name__ == "__main__":
    main(sys.argv[1:])
