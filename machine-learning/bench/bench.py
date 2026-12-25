"""Core ML conversion and placement bench. See README.md."""

import argparse
import datetime
import functools
import importlib.metadata
import json
import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path

from nsfwbench.config import COMPUTE_UNITS, FILES, MODEL_ID, REVISION, VARIANTS
from nsfwbench.hashing import sha256_file, sha256_sources
from nsfwbench.manifest import build_manifest, conversion_environment, run_command
from nsfwbench.rawjson import to_json
from nsfwbench.report import render
from nsfwbench.scrub import Scrubber, local_scrubber

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]


@dataclass
class Run:
    id: str
    dir: Path
    cache: Path
    args: argparse.Namespace
    scrub: Scrubber
    environment: dict

    def write(self, name: str, data) -> None:
        (self.dir / name).write_text(to_json(self.scrub(data)))


def stage_fetch(run: Run) -> None:
    from nsfwbench.fetch import fetch

    run.write("fetch.json", fetch(run.cache, run.args.seed_from))


def stage_convert(run: Run) -> None:
    from nsfwbench.convert import convert

    for record in convert(run.cache, run.args.variant, run.environment, run.id, run.scrub):
        run.write(f"convert-{record['variant']}.json", record)
        print(f"{record['variant']}: {record['status']}", flush=True)


def stage_ops(run: Run) -> None:
    from nsfwbench.cache import load_converted
    from nsfwbench.computeplan import compute_plan

    for variant in run.args.variant:
        record, package = load_converted(run.cache / "models", variant, REVISION, run.environment)
        run.write(f"convert-{variant}.json", record)
        if package is None:
            continue
        for units in COMPUTE_UNITS:
            run.write(
                f"plan-{variant}-{units}.json",
                {
                    "variant": variant,
                    "compute_units": units,
                    "package_sha256": record["package_sha256"],
                    "operations": compute_plan(package, units),
                },
            )
            print(f"{variant}: plan for {units}", flush=True)


def stage_latency(run: Run) -> None:
    import coremltools as ct
    import numpy as np

    from nsfwbench.cache import load_converted
    from nsfwbench.convert import synthetic_input
    from nsfwbench.ioreport import open_reader
    from nsfwbench.latency import max_prob_diff, measure

    feed = {"image": synthetic_input(run.environment["seed"]).numpy()}
    models, records, skipped = {}, {}, []
    for variant in run.args.variant:
        record, package = load_converted(run.cache / "models", variant, REVISION, run.environment)
        run.write(f"convert-{variant}.json", record)
        if package is None:
            skipped.append({"variant": variant, "reason": record["status"]})
            continue
        for units in COMPUTE_UNITS:
            models[variant, units] = ct.models.MLModel(str(package), compute_units=ct.ComputeUnit[units])
        records[variant] = record
        print(f"{variant}: loaded", flush=True)

    reader, reason = open_reader()
    diffs = {
        (variant, units): max_prob_diff(model.predict(feed)["logits"], records[variant]["parity"]["reference_probs"])
        for (variant, units), model in models.items()
    }
    windows = measure(
        {key: functools.partial(model.predict, feed) for key, model in models.items()},
        repeats=run.args.repeats,
        seconds=run.args.seconds,
        warmup=run.args.warmup,
        reader=reader,
    )
    run.write(
        "latency.json",
        {
            "settings": {k: getattr(run.args, k) for k in ("repeats", "seconds", "warmup")},
            "traffic": {"status": "unavailable", "reason": reason} if reason else {"status": "ok"},
            "results": [
                {
                    "variant": variant,
                    "compute_units": units,
                    "package_sha256": records[variant]["package_sha256"],
                    "max_abs_prob_diff": diffs[variant, units],
                    "windows": windows[variant, units],
                }
                for variant, units in models
            ],
            "skipped": skipped,
        },
    )


STAGES = {"fetch": stage_fetch, "convert": stage_convert, "ops": stage_ops, "latency": stage_latency}


def check_cache(run: Run) -> None:
    """Refuse before a results folder exists, so a stale cache leaves no half run behind."""
    from nsfwbench.cache import StaleModel, load_converted

    try:
        for variant in run.args.variant:
            load_converted(run.cache / "models", variant, REVISION, run.environment)
    except StaleModel as stale:
        sys.exit(str(stale))


def installed_packages() -> dict[str, str]:
    # version() resolves by sys.path order, so an overlay from `uv run --with` wins as it does on import.
    names = sorted({d.name for d in importlib.metadata.distributions()})
    return {name: importlib.metadata.version(name) for name in names}


def new_run(args, argv) -> Run:
    cache = args.cache_dir.resolve()
    scrub = local_scrubber(REPO, cache)
    now = datetime.datetime.now(datetime.UTC).strftime("%Y%m%dT%H%M%SZ")
    run_id = f"{now}-{run_command(['git', 'rev-parse', '--short', 'HEAD'], cwd=REPO).strip()}"
    manifest = build_manifest(
        run=run_command,
        repo=REPO,
        argv=argv,
        packages=installed_packages(),
        lock_sha256=sha256_file(HERE / "uv.lock"),
        model={"id": MODEL_ID, "revision": REVISION, "files": FILES},
        run_id=run_id,
        source_sha256=sha256_sources(HERE),
        python=platform.python_version(),
        uv=os.environ.get("UV", "uv"),
    )
    environment = conversion_environment(manifest, args.seed)
    run = Run(run_id, args.results_dir.resolve() / run_id, cache, args, scrub, environment)
    if args.stage in ("ops", "latency"):
        check_cache(run)
    if manifest["git"]["dirty"]:
        print("warning: uncommitted changes, this run does not match its recorded commit", file=sys.stderr)
    run.dir.mkdir(parents=True)
    run.write("manifest.json", manifest)
    return run


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=[*STAGES, "all", "summarize"])
    parser.add_argument("run_dir", nargs="?", type=Path, help="run folder, for summarize")
    parser.add_argument("--variant", action="append", choices=list(VARIANTS), help="default: all")
    parser.add_argument("--seed", type=int, default=0, help="synthetic input seed")
    parser.add_argument("--repeats", type=int, default=3, help="latency: rounds over all variants")
    parser.add_argument("--seconds", type=float, default=8.0, help="latency: time per variant per round")
    parser.add_argument("--warmup", type=int, default=5, help="latency: untimed predicts before each window")
    parser.add_argument("--seed-from", type=Path, help="fetch: copy matching files instead of downloading")
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--results-dir", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    args.variant = args.variant or list(VARIANTS)
    if (args.stage == "summarize") != (args.run_dir is not None):
        parser.error("summarize takes a run folder, other stages take none")
    if args.repeats < 1 or args.seconds <= 0 or args.warmup < 0:
        parser.error("latency needs --repeats >= 1, --seconds > 0 and --warmup >= 0")
    return args


def main(argv) -> None:
    args = parse(argv)
    if args.stage == "summarize":
        (args.run_dir / "summary.md").write_text(render(args.run_dir))
        return
    run = new_run(args, argv)
    for name in STAGES if args.stage == "all" else [args.stage]:
        STAGES[name](run)
    (run.dir / "summary.md").write_text(run.scrub(render(run.dir)))
    print(run.scrub(str(run.dir)))


if __name__ == "__main__":
    main(sys.argv[1:])
