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
from nsfwbench.energy import CONDITIONS, OnCharger
from nsfwbench.hashing import sha256_file, sha256_sources
from nsfwbench.manifest import (
    build_manifest,
    conversion_environment,
    power_source,
    run_command,
)
from nsfwbench.rawjson import to_json
from nsfwbench.report import render
from nsfwbench.scrub import Scrubber, local_scrubber

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
ENERGY_VARIANTS = sorted({c[0] for c in CONDITIONS.values() if c})
ENERGY_DEFAULTS = {
    "battery": {"rate": 4.0, "seconds": 180.0, "settle": 45.0},
    "power": {"rate": 1.0, "seconds": 60.0, "settle": 15.0},
}


@dataclass
class Run:
    id: str
    dir: Path
    cache: Path
    args: argparse.Namespace
    scrub: Scrubber
    environment: dict

    def write(self, name: str, data) -> None:
        partial = self.dir / f"{name}.partial"
        partial.write_text(to_json(self.scrub(data)))
        partial.replace(self.dir / name)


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

    from nsfwbench.cache import load_converted
    from nsfwbench.convert import synthetic_input
    from nsfwbench.ioreport import open_reader
    from nsfwbench.latency import max_prob_diff, measure

    feed = {"image": synthetic_input(run.environment["seed"]).numpy()}
    loaders, skipped = {}, []

    def loader(variant, units, package, record):
        def load():
            model = ct.models.MLModel(str(package), compute_units=ct.ComputeUnit[units])
            print(f"{variant}: {units}", flush=True)
            logits = model.predict(feed)["logits"]
            return functools.partial(model.predict, feed), {
                "variant": variant,
                "compute_units": units,
                "package_sha256": record["package_sha256"],
                "max_abs_prob_diff": max_prob_diff(logits, record["parity"]["reference_probs"]),
            }

        return load

    for variant in run.args.variant:
        record, package = load_converted(run.cache / "models", variant, REVISION, run.environment)
        run.write(f"convert-{variant}.json", record)
        if package is None:
            skipped.append({"variant": variant, "reason": record["status"]})
            continue
        for units in COMPUTE_UNITS:
            loaders[variant, units] = loader(variant, units, package, record)

    reader, reason = open_reader()
    document = {
        "settings": {k: getattr(run.args, k) for k in ("repeats", "seconds", "warmup")},
        "traffic": {"status": "unavailable", "reason": reason} if reason else {"status": "ok"},
        "results": [],
        "skipped": skipped,
        "failed": [],
    }
    write = functools.partial(run.write, "latency.json")
    write(document)
    measure(
        loaders,
        repeats=run.args.repeats,
        seconds=run.args.seconds,
        warmup=run.args.warmup,
        reader=reader,
        document=document,
        write=write,
    )


def energy_packages(run: Run) -> dict:
    from nsfwbench.cache import load_converted

    packages = {}
    for variant in ENERGY_VARIANTS:
        record, package = load_converted(run.cache / "models", variant, REVISION, run.environment)
        run.write(f"convert-{variant}.json", record)
        if package is None:
            sys.exit(f"{variant}: conversion {record['status']}")
        packages[variant] = package
    return packages


def energy_settings(run: Run) -> dict:
    defaults = ENERGY_DEFAULTS[run.args.stage]
    given = {"rate": run.args.rate, "seconds": run.args.window, "settle": run.args.settle}
    return {
        "repeats": run.args.repeats,
        **{k: defaults[k] if v is None else v for k, v in given.items()},
    }


def stage_battery(run: Run) -> None:
    from nsfwbench.collect import battery

    settings = energy_settings(run)
    document = {"settings": settings, "conditions": CONDITIONS, "runs": []}
    battery(
        energy_packages(run), seed=run.environment["seed"], document=document,
        write=functools.partial(run.write, "battery.json"), **settings,
    )


def stage_power(run: Run) -> None:
    from nsfwbench.collect import power

    settings = energy_settings(run)
    source = power_source(run_command)["source"]
    document = {"settings": settings, "conditions": CONDITIONS, "power_source": source, "runs": []}
    power(
        energy_packages(run), run.dir, seed=run.environment["seed"], document=document,
        write=functools.partial(run.write, "power.json"), **settings,
    )


PIPELINE = {"fetch": stage_fetch, "convert": stage_convert, "ops": stage_ops, "latency": stage_latency}
STAGES = {**PIPELINE, "battery": stage_battery, "power": stage_power}


def check_cache(run: Run) -> None:
    """Refuse before a results folder exists, so a stale cache leaves no half run behind."""
    from nsfwbench.cache import StaleModel, load_converted

    try:
        for variant in ENERGY_VARIANTS if run.args.stage in ENERGY_DEFAULTS else run.args.variant:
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
    if args.stage in ("ops", "latency", *ENERGY_DEFAULTS):
        check_cache(run)
    if args.stage == "battery":
        from nsfwbench.collect import read_battery

        try:
            read_battery()
        except OnCharger as plugged:
            sys.exit(str(plugged))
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
    parser.add_argument("--repeats", type=int, default=3, help="latency, battery, power: rounds over all rows")
    parser.add_argument("--seconds", type=float, default=8.0, help="latency: time per variant per round")
    parser.add_argument("--warmup", type=int, default=5, help="latency: untimed predicts before each window")
    parser.add_argument("--rate", type=float, help="battery, power: scans per second (4, 1)")
    parser.add_argument("--window", type=float, help="battery, power: seconds per row (180, 60)")
    parser.add_argument("--settle", type=float, help="battery, power: seconds before a window (45, 15)")
    parser.add_argument("--seed-from", type=Path, help="fetch: copy matching files instead of downloading")
    parser.add_argument("--cache-dir", type=Path, default=HERE / ".cache")
    parser.add_argument("--results-dir", type=Path, default=HERE / "results")
    args = parser.parse_args(argv)
    args.variant = args.variant or list(VARIANTS)
    if (args.stage == "summarize") != (args.run_dir is not None):
        parser.error("summarize takes a run folder, other stages take none")
    if args.repeats < 1 or args.seconds <= 0 or args.warmup < 0:
        parser.error("latency needs --repeats >= 1, --seconds > 0 and --warmup >= 0")
    if any(v is not None and v <= 0 for v in (args.rate, args.window)) or (args.settle or 0) < 0:
        parser.error("battery and power need --rate > 0, --window > 0 and --settle >= 0")
    return args


def main(argv) -> None:
    args = parse(argv)
    if args.stage == "summarize":
        (args.run_dir / "summary.md").write_text(render(args.run_dir))
        return
    run = new_run(args, argv)
    for name in PIPELINE if args.stage == "all" else [args.stage]:
        STAGES[name](run)
    (run.dir / "summary.md").write_text(run.scrub(render(run.dir)))
    print(run.scrub(str(run.dir)))


if __name__ == "__main__":
    main(sys.argv[1:])
