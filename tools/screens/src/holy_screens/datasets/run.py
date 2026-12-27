"""Run the finder over prepared datasets and report aggregate figures only."""

import hashlib
import inspect
import json
import signal
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

from . import audit, metrics
from .download import ROOT, private_dir
from .prepare import DATASETS

SYNTHETIC = ("synthetic-photo", "synthetic-drawn", "synthetic-cel")
CRATE = Path(__file__).parents[5] / "packages" / "image-sandbox"
SUFFIXES = ("png", "jpg", "webp")
CHUNK = 500


def build_finder() -> Path:
    subprocess.run(
        ["cargo", "build", "--release", "--example", "screen_boxes"], cwd=CRATE, check=True
    )
    return CRATE / "target" / "release" / "examples" / "screen_boxes"


def load_truths(screens: Path, ids=None) -> dict:
    manifest = json.loads((screens / "manifest.json").read_text())
    truths = {}
    for screen_id in manifest["screens"] if ids is None else ids:
        truth = json.loads((screens / f"{screen_id}.json").read_text())
        for picture in truth["pictures"]:
            picture.setdefault("type", manifest.get("art", "picture"))
        truths[screen_id] = truth | {"id": screen_id}
    return truths


def screen_paths(screens: Path, ids) -> dict:
    return {
        i: next(p for s in SUFFIXES if (p := screens / f"{i}.{s}").exists()) for i in ids
    }


def save(path: Path, records: dict) -> None:
    partial = path.with_name(path.name + ".part")
    partial.write_text(json.dumps(records))
    partial.replace(path)


def saved(store: Path) -> dict:
    records = {}
    for path in sorted(store.glob("*.json")):
        records |= json.loads(path.read_text())
    return records


def pending(ids: dict, done: dict, chunk=CHUNK) -> list[tuple]:
    """`(dataset, index, count)` for each shard with a screen not done. A shard takes every
    `count`th screen, so whatever is done is spread over its set, and the order advances all sets
    together.
    """
    tasks = []
    for dataset, names in ids.items():
        count = max(1, -(-len(names) // chunk))
        tasks += [
            (dataset, index, count)
            for index in range(count)
            if not done[dataset].issuperset(names[index::count])
        ]
    return sorted(tasks, key=lambda t: (t[1] / t[2], t[2]))


def _shard(task, binary: Path, root: Path, store: Path, deadline: float) -> None:
    """Runs the finder on one shard and saves its records, unless the time is up."""
    if time.time() >= deadline:
        return
    dataset, index, count = task
    screens = root / dataset
    target = store / dataset / f"{index}of{count}.tmp"
    subprocess.run(
        [binary, screens, target, "--shard", f"{index}/{count}"],
        check=True,
        stdout=subprocess.DEVNULL,
    )
    crops = json.loads(target.read_text())
    gate = json.loads(Path(f"{target}.gate").read_text())
    for suffix in ("", ".gate", ".passes"):
        Path(f"{target}{suffix}").unlink()
    truths = load_truths(screens, crops)
    records = {i: metrics.screen(t, gate[i], crops[i]) for i, t in truths.items()}
    save(store / dataset / f"{index}of{count}.json", records)


def store_of(out: Path, binary: Path) -> Path:
    """Records are resumed only for the same finder and the same scoring of a screen."""
    scoring = (metrics.screen, metrics._miss, metrics._false_boxes, metrics._within)
    source = "".join(map(inspect.getsource, scoring)).encode()
    digest = hashlib.sha256(binary.read_bytes() + source)
    store = out / digest.hexdigest()[:12]
    store.mkdir(mode=0o700, exist_ok=True)
    (out / "current").write_text(store.name)
    return store


def _records(out: Path, dataset: str) -> dict:
    return saved(out / (out / "current").read_text() / dataset)


def strip(report: dict) -> dict:
    return {k: v for k, v in report.items() if k != "replicates"}


def run(out: Path, jobs=6, root: Path = ROOT, resamples=2000, minutes=None) -> dict:
    """Continues where the last run stopped. After `minutes` no further shard is started, and
    the report is of the screens done so far.
    """
    private_dir(out)
    binary = build_finder()
    store = store_of(out, binary)
    ids, done = {}, {}
    for dataset in (*DATASETS, *SYNTHETIC):
        manifest = root / dataset / "manifest.json"
        if not manifest.exists():
            print(f"{dataset}: not prepared, skipped")
            continue
        ids[dataset] = sorted(json.loads(manifest.read_text())["screens"])
        (store / dataset).mkdir(exist_ok=True)
        done[dataset] = set(saved(store / dataset))
    tasks = pending(ids, done)
    deadline = float("inf") if minutes is None else time.time() + 60 * minutes
    # A worker that caught the interrupt would go on to its next shard, so it dies of it instead.
    pool = ProcessPoolExecutor(jobs, initializer=signal.signal, initargs=(signal.SIGINT, signal.SIG_DFL))
    try:
        work = [pool.submit(_shard, t, binary, root, store, deadline) for t in tasks]
        for number, future in enumerate(as_completed(work), 1):
            future.result()
            if number % 10 == 0:
                print(f"{number} of {len(tasks)} shards", flush=True)
    except KeyboardInterrupt:
        pool.shutdown(cancel_futures=True)
        raise SystemExit("interrupted; run again to continue") from None
    pool.shutdown()

    reports = {"tune": {}, "held_out": {}, "all": {}, "synthetic": {}}
    for dataset in ids:
        records = list(saved(store / dataset).values())
        print(f"{dataset}: {len(records)} of {len(ids[dataset])} screens")
        if not records:
            continue
        if dataset in SYNTHETIC:
            reports["synthetic"][dataset] = metrics.summarise(records, resamples)
            continue
        sides = {"tune": [], "held_out": [], "all": records}
        for record in records:
            sides[metrics.split_of(dataset, record["group"])].append(record)
        for side, chosen in sides.items():
            if chosen:
                reports[side][dataset] = metrics.summarise(chosen, resamples)

    result = {}
    for side, by_dataset in reports.items():
        if not by_dataset:
            continue
        combined = metrics.combine(by_dataset) if side != "synthetic" else {}
        result[side] = {"datasets": {d: strip(r) for d, r in by_dataset.items()}} | combined
    (out / "report.json").write_text(json.dumps(result, indent=1))
    return result


HEADLINE = [
    ("fnr", "miss, 96 px and up, first 6 passes", "%"),
    ("fnr_uncovered", "of which not covered", "%"),
    ("fnr_shrunk", "of which shrunk below 96 px", "%"),
    ("split_across_crops", "covered only across several crops", "%"),
    ("fnr_all_scans", "miss after all passes", "%"),
    ("fnr_small", "miss, under 96 px, first 6 passes", "%"),
    ("screens_with_miss", "screens with a miss, of those with a 96 px picture", "%"),
    ("passes_over_6", "screens over 6 passes", "%"),
    ("false_per_screen", "false crops per screen", "n"),
    ("fdr", "false discovery share, crops", "%"),
    ("pixel_fpr", "pixel false positive rate, crops", "%"),
    ("boxes_false_per_screen", "false finder boxes per screen", "n"),
    ("boxes_fdr", "false discovery share, finder boxes", "%"),
    ("boxes_pixel_fpr", "pixel false positive rate, finder boxes", "%"),
]


def _cell(entry, unit) -> str:
    if not entry or entry["value"] is None:
        return "n/a"
    scale = 100 if unit == "%" else 1
    digits = 1 if unit == "%" else 2
    text = f"{entry['value'] * scale:.{digits}f}"
    if entry["interval"]:
        low, high = entry["interval"]
        text += f" [{low * scale:.{digits}f}, {high * scale:.{digits}f}]"
    return text


def markdown(result: dict, side: str) -> str:
    section = result[side]
    names = list(section["datasets"])
    columns = names + [c for c in ("mean", "worst") if c in section]
    lines = [
        "| Figure | " + " | ".join(columns) + " |",
        "| --- |" + " --- |" * len(columns),
    ]
    for key, label, unit in HEADLINE:
        cells = [_cell(section["datasets"][d][key], unit) for d in names]
        cells += [_cell(section[c].get(key), unit) for c in ("mean", "worst") if c in section]
        lines.append(f"| {label} | " + " | ".join(cells) + " |")
    for key, label in (("passes", "passes per screen p50 / p95 / max"),
                       ("find_ms", "finder CPU ms p50 / p95 / max")):  # fmt: skip
        cells = [
            " / ".join(f"{section['datasets'][d][key][p]:.3g}" for p in ("p50", "p95", "max"))
            for d in names
        ]
        lines.append(f"| {label} | " + " | ".join(cells + [""] * (len(columns) - len(names))) + " |")
    for key in ("screens", "groups", "pictures", "small_pictures"):
        cells = [str(section["datasets"][d]["counts"][key]) for d in names]
        lines.append(f"| {key} | " + " | ".join(cells + [""] * (len(columns) - len(names))) + " |")
    for title, key in (("size", "by_size"), ("type", "by_type")):
        lines += ["", f"| dataset | {title} | pictures | miss | not covered | shrunk |", "| --- |" * 1 + " --- |" * 5]
        for d in names:
            for name, row in section["datasets"][d][key].items():
                lines.append(
                    f"| {d} | {name} | {row['pictures']} | {row['fnr'] * 100:.1f} "
                    f"| {row['uncovered'] * 100:.1f} | {row['shrunk'] * 100:.1f} |"
                )
    return "\n".join(lines)


def audit_sample(
    out: Path, target: Path, root: Path = ROOT, crops=150, screens=50, overwrite_answers=False
) -> None:
    """Tune side only, so that nothing held out is ever looked at."""
    private_dir(target)
    filled = [d for d in DATASETS if audit.answered(target / d / "answers.csv")]
    if filled and not overwrite_answers:
        raise ValueError(f"filled answers.csv under {target}: {', '.join(filled)}")
    for dataset in DATASETS:
        if not _records(out, dataset):
            continue
        records = {
            i: r
            for i, r in _records(out, dataset).items()
            if metrics.split_of(dataset, r["group"]) == "tune"
        }
        directory = root / dataset
        truths = load_truths(directory, records)
        audit.sample(
            records,
            screen_paths(directory, records),
            truths,
            target / dataset,
            crops,
            screens,
        )


def audit_score(out: Path, target: Path, root: Path = ROOT) -> dict:
    import csv

    report = json.loads((out / "report.json").read_text())["tune"]["datasets"]
    corrected = {}
    for dataset, rates in report.items():
        answers = target / dataset / "answers.csv"
        if not answers.exists():
            continue
        with answers.open(newline="") as handle:
            rows = list(csv.DictReader(handle))
        screens = [r["screen"] for r in rows if r["kind"] == "screen"]
        truths = load_truths(root / dataset, screens)
        records = _records(out, dataset)
        # The overlay numbers the counted pictures in the order the records hold them.
        missed = {
            i: [
                bool(p["miss"])
                for p in records[i]["pictures"]
                if p["short"] >= metrics.SIZE_FLOOR
            ]
            for i in screens
        }
        assert all(len(missed[i]) == len(audit.counted(truths[i])) for i in missed)
        values = {k: rates[k]["value"] for k in ("fdr", "false_per_screen")}
        corrected[dataset] = audit.correct(values, rows, missed)
    return corrected
