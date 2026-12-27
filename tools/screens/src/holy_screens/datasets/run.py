"""Run the finder over prepared datasets and report aggregate figures only."""

import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import audit, metrics
from .download import ROOT, private_dir
from .prepare import DATASETS

SYNTHETIC = ("synthetic-photo", "synthetic-drawn", "synthetic-cel")
CRATE = Path(__file__).parents[5] / "packages" / "image-sandbox"
SUFFIXES = ("png", "jpg", "webp")


def build_finder() -> Path:
    subprocess.run(
        ["cargo", "build", "--release", "--example", "screen_boxes"], cwd=CRATE, check=True
    )
    return CRATE / "target" / "release" / "examples" / "screen_boxes"


def find(binary: Path, screens: Path, out: Path, jobs: int) -> tuple[dict, dict]:
    """Predicted crops and the gate's figures, keyed by screen id."""

    def shard(index):
        target = out / f"shard-{index}.json"
        subprocess.run(
            [binary, screens, target, "--shard", f"{index}/{jobs}"],
            check=True,
            stdout=subprocess.DEVNULL,
        )
        gate = json.loads(Path(f"{target}.gate").read_text())
        crops = json.loads(target.read_text())
        for path in (target, Path(f"{target}.gate"), Path(f"{target}.passes")):
            path.unlink()
        return crops, gate

    crops, gate = {}, {}
    with ThreadPoolExecutor(jobs) as pool:
        for some_crops, some_gate in pool.map(shard, range(jobs)):
            crops |= some_crops
            gate |= some_gate
    return crops, gate


def load_truths(screens: Path) -> dict:
    manifest = json.loads((screens / "manifest.json").read_text())
    truths = {}
    for screen_id in manifest["screens"]:
        truth = json.loads((screens / f"{screen_id}.json").read_text())
        for picture in truth["pictures"]:
            picture.setdefault("type", manifest.get("art", "picture"))
        truths[screen_id] = truth | {"id": screen_id}
    return truths


def screen_paths(screens: Path, ids) -> dict:
    return {
        i: next(p for s in SUFFIXES if (p := screens / f"{i}.{s}").exists()) for i in ids
    }


def records_for(binary, screens: Path, out: Path, jobs: int) -> dict:
    crops, gate = find(binary, screens, out, jobs)
    truths = load_truths(screens)
    return {i: metrics.screen(t, gate[i], crops[i]) for i, t in truths.items()}


def strip(report: dict) -> dict:
    return {k: v for k, v in report.items() if k != "replicates"}


def run(out: Path, jobs=4, root: Path = ROOT, resamples=2000) -> dict:
    private_dir(out)
    binary = build_finder()
    reports = {"tune": {}, "held_out": {}, "all": {}, "synthetic": {}}
    for dataset in (*DATASETS, *SYNTHETIC):
        screens = root / dataset
        if not (screens / "manifest.json").exists():
            print(f"{dataset}: not prepared, skipped")
            continue
        records = records_for(binary, screens, out, jobs)
        (out / f"{dataset}.records.json").write_text(json.dumps(records))
        print(f"{dataset}: {len(records)} screens")
        if dataset in SYNTHETIC:
            reports["synthetic"][dataset] = metrics.summarise(list(records.values()), resamples)
            continue
        sides = {"tune": [], "held_out": [], "all": list(records.values())}
        for record in records.values():
            sides[metrics.split_of(dataset, record["group"])].append(record)
        for side, chosen in sides.items():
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
    ("screens_with_miss", "screens with a miss", "%"),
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


def _records(out: Path, dataset: str) -> dict:
    return json.loads((out / f"{dataset}.records.json").read_text())


def audit_sample(out: Path, target: Path, root: Path = ROOT, crops=150, screens=50) -> None:
    """Tune side only, so that nothing held out is ever looked at."""
    private_dir(target)
    for dataset in DATASETS:
        if not (out / f"{dataset}.records.json").exists():
            continue
        records = {
            i: r
            for i, r in _records(out, dataset).items()
            if metrics.split_of(dataset, r["group"]) == "tune"
        }
        directory = root / dataset
        truths = load_truths(directory)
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
        truths = load_truths(root / dataset)
        records = _records(out, dataset)
        # The overlay numbers the counted pictures in the order the records hold them.
        missed = {
            i: [
                bool(p["miss"])
                for p in records[i]["pictures"]
                if p["short"] >= metrics.SIZE_FLOOR
            ]
            for i in (r["screen"] for r in rows if r["kind"] == "screen")
        }
        assert all(len(missed[i]) == len(audit.counted(truths[i])) for i in missed)
        values = {k: rates[k]["value"] for k in ("fdr", "false_per_screen")}
        corrected[dataset] = audit.correct(values, rows, missed)
    return corrected
