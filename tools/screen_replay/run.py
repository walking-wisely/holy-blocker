"""Compare the CPU cost of the screen scan's Rust path between checkouts, off screen.

    python3 -m tools.screen_replay.run --model <model.mlpackage> <checkout>[=<model>] <checkout>[=<model>] [...]

A checkout is a repository root, and =<model> gives it a model package of its own in place of
--model, for builds whose model inputs differ. The frames are the scrolling feed of motion-window.swift, drawn
once into a temporary directory. Each build is this directory's harness linked against one
checkout's packages/image-sandbox-ffi, which it hands the frames at the pace of the live loop,
with that checkout's thresholds and its model on the Neural Engine. Nothing is written into the
checkouts. No window is opened and no permission is asked for.

CPU is the replay process's own, with reading the frames from disk taken out ("cpu"), or the part
spent inside the call ("in-call cpu").

Left out: capture, the window server, the Swift side (tick, lock, lending the buffer, the UniFFI
crossing) and whatever Core ML has other processes and the kernel do.

Unlike the live loop:
  - a frame is scanned every --interval exactly. Live, the 0.25 s timer and the 0.5 s image
    cadence give 0.5 s or 0.75 s;
  - a scan that overruns delays the next one, where live the tick is dropped ("overruns" counts);
  - the frame is an ordinary buffer read from a file, not an IOSurface;
  - the feed fills the whole screen, with no menu bar, and is drawn in sRGB, where a capture is in
    the display's colour space;
  - no scroll events, application switches, locks or resets.
"""

import argparse
import json
import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from tools.screen_replay import report

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
FEED = ROOT / "native-modules/mac-daemon/scripts/motion-window.swift"
# The first declaration of motion-window.swift that has to do with windows.
FEED_END = "/// A borderless window takes no keys"
TARGET = "aarch64-apple-darwin"


def run(command, **options):
    result = subprocess.run([str(part) for part in command], **options)
    if result.returncode:
        if result.stderr:
            sys.stderr.write(result.stderr)
        sys.exit(f"failed ({result.returncode}): {command[0]}")
    return result


def render(work, interval, count):
    source = FEED.read_text()
    if FEED_END not in source:
        sys.exit(f"{FEED} no longer has the line the renderer is cut at")
    script = work / "render-main.swift"
    script.write_text(source.split(FEED_END)[0] + (HERE / "render.swift").read_text())
    run(["swiftc", "-O", "-o", work / "render", script])
    frames = work / "frames"
    frames.mkdir()
    run([work / "render", frames, interval, count])
    return sorted(frames.glob("*.bgra"))


def build(work, checkout):
    crate = checkout / "packages/image-sandbox-ffi"
    work.mkdir()
    # A JSON string is a TOML basic string.
    (work / "Cargo.toml").write_text(
        "[package]\n"
        'name = "screen-replay"\n'
        'version = "0.0.0"\n'
        'edition = "2024"\n'
        "publish = false\n"
        "[workspace]\n"
        "[[bin]]\n"
        'name = "screen-replay"\n'
        f"path = {json.dumps(str(HERE / 'harness.rs'))}\n"
        "[dependencies]\n"
        f"image-sandbox-ffi = {{ path = {json.dumps(str(crate))}, "
        'features = ["coreml"] }\n'
    )
    # Each build keeps the dependency versions its own checkout locks.
    shutil.copy(crate / "Cargo.lock", work / "Cargo.lock")
    target = work / "target"
    # Run from the checkout so that its pinned toolchain builds it.
    run(
        ["cargo", "build", "--release", "--target", TARGET, "--manifest-path",
         work / "Cargo.toml", "--target-dir", target],
        cwd=checkout,
    )
    return target / TARGET / "release/screen-replay"


def revision(checkout):
    def git(*arguments):
        return run(["git", "-C", checkout, *arguments], capture_output=True, text=True).stdout

    changes = " + changes" if git("status", "--porcelain").strip() else ""
    return git("rev-parse", "--short", "HEAD").strip() + changes


def thresholds(checkout):
    settings = json.loads((checkout / "native-modules/mac-daemon/image-model.json").read_text())
    return settings["sexy_threshold"], settings["explicit_threshold"]


def shown(value):
    return "-" if value is None else f"{value:.2f}"


def table(rows, builds):
    print(f"{'':22}" + "".join(f"{f'build {i}':>12}" for i in range(builds)))
    for name in rows[0]:
        print(f"{name:22}" + "".join(f"{shown(row[name]):>12}" for row in rows))


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "checkouts", nargs="+", metavar="checkout[=model]",
        help="repository roots; the first is the baseline",
    )
    parser.add_argument("--model", help="the model.mlpackage of checkouts that name none")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--seconds", type=float, default=60, help="of feed, per run")
    parser.add_argument("--interval", type=float, default=0.5, help="of feed, between scans")
    parser.add_argument("--keep", action="store_true", help="keep frames, builds and raw output")
    args = parser.parse_args()
    if platform.system() != "Darwin" or len(args.checkouts) < 2 or args.rounds < 1:
        parser.error("needs macOS, two or more checkouts and a round")
    try:
        specs = [report.build_spec(spec, args.model) for spec in args.checkouts]
    except ValueError as error:
        parser.error(str(error))
    checkouts = [Path(checkout).resolve() for checkout, _ in specs]
    models = [Path(model).expanduser().resolve() for _, model in specs]
    for model in models:
        if not model.is_dir():
            parser.error(f"no model package at {model}")
    count = round(args.seconds / args.interval)
    # A millisecond over, so that the scan 30 s after a whole-frame pass is reliably due for the next.
    pace_ms = round(args.interval * 1000) + 1

    work = Path(tempfile.mkdtemp(prefix="screen-replay-"))
    try:
        binaries = []
        for index, checkout in enumerate(checkouts):
            print(f"== building {index}: {checkout}", flush=True)
            binaries.append(build(work / f"build{index}", checkout))
        compiled = []
        for index, model in enumerate(models):
            out = work / f"model{index}"
            run(["xcrun", "coremlcompiler", "compile", model, out], stdout=subprocess.DEVNULL)
            compiled.append(out / f"{model.stem}.mlmodelc")
        print(f"== drawing {count} frames", flush=True)
        frames = render(work, args.interval, count)

        runs = [[] for _ in checkouts]
        for round_index in range(args.rounds):
            for index in report.order(round_index, len(checkouts)):
                print(f"== round {round_index + 1} of {args.rounds}, build {index}", flush=True)
                output = run(
                    [binaries[index], compiled[index], *thresholds(checkouts[index]), pace_ms, *frames],
                    capture_output=True, text=True,
                ).stdout
                (work / f"build{index}-round{round_index + 1}.jsonl").write_text(output)
                result = report.parse(output)
                runs[index].append(result)
                summary = report.summarise(result, pace_ms / 1000)
                print(f"   cpu {shown(summary['cpu ms/scan'])} ms/scan, {summary['passes']} passes")

        print(f"\nmeans of {args.rounds} runs of {count} scans")
        for index, checkout in enumerate(checkouts):
            print(f"build {index}: {checkout} at {revision(checkout)}, model {models[index]}")
        means = [
            report.mean([report.summarise(r, pace_ms / 1000) for r in results]) for results in runs
        ]
        table(means, len(checkouts))
        print()
        for index, results in enumerate(runs):
            compared = [report.compare(runs[0][0], result) for result in results]
            print(
                f"build {index} against build 0, first run: scans with different work or verdict "
                f"per run {[c[0] for c in compared]}, largest score difference "
                f"{max(c[1] for c in compared):.4f}"
            )
        for name in ("cpu ms/scan", "cpu ms/pass"):
            base = means[0][name]
            for index in range(1, len(checkouts)):
                if base and means[index][name] is not None:
                    change = 100 * (means[index][name] / base - 1)
                    print(f"{name}, build {index} against build 0: {change:+.1f}%")
    finally:
        if args.keep:
            print(f"kept: {work}")
        else:
            shutil.rmtree(work)


if __name__ == "__main__":
    main()
