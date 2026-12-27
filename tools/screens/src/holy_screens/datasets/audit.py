"""A sample of unmatched crops and of screens for hand-checking, and rates corrected by it.

The images are dataset screenshots that nobody has screened, so they stay beside the datasets.
"""

import csv
import random
from pathlib import Path

from PIL import Image, ImageDraw

from .download import private_dir
from .metrics import SIZE_FLOOR

COLUMNS = [
    "kind",
    "file",
    "screen",
    "answer",
    "not_picture",
    "missed_unlabelled",
    "found_unlabelled",
]
CONTEXT = 0.5


def sample(records: dict, paths: dict, truths: dict, out: Path, crops=150, screens=50, seed=1):
    """`records`, `paths` and `truths` are keyed by screen id. Pictures a screen overlay numbers
    are the ones the headline miss rate counts.
    """
    private_dir(out)
    rng = random.Random(seed)
    unmatched = [(i, box) for i, r in sorted(records.items()) for box in r["false_crops"]]
    rows = []
    for number, (screen_id, box) in enumerate(rng.sample(unmatched, min(crops, len(unmatched)))):
        x, y, w, h = box
        margin = int(max(w, h) * CONTEXT)
        image = _outlined(paths[screen_id], [(box, (255, 0, 0), "")])
        name = f"crop-{number:03}.png"
        image.crop(
            (
                max(0, x - margin),
                max(0, y - margin),
                min(image.width, x + w + margin),
                min(image.height, y + h + margin),
            )
        ).save(out / name)
        rows.append({"kind": "crop", "file": name, "screen": screen_id})
    chosen = rng.sample(sorted(records), min(screens, len(records)))
    for number, screen_id in enumerate(chosen):
        marks = [
            (p["box"], (0, 220, 0), str(n))
            for n, p in enumerate(counted(truths[screen_id]))
        ]
        marks += [(box, (255, 0, 0), "") for box in records[screen_id]["false_crops"]]
        name = f"screen-{number:02}.png"
        _outlined(paths[screen_id], marks).save(out / name)
        rows.append({"kind": "screen", "file": name, "screen": screen_id})
    with (out / "answers.csv").open("w", newline="") as handle:
        writer = csv.DictWriter(handle, COLUMNS, restval="")
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def answered(path: Path) -> bool:
    """Whether the file holds anything a person typed. One saved in another layout counts."""
    if not path.exists():
        return False
    with path.open(newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames != COLUMNS:
            return True
        typed = COLUMNS[COLUMNS.index("answer") :]
        return any((row[column] or "").strip() for row in reader for column in typed)


def counted(truth: dict) -> list[dict]:
    return [
        p for p in truth["pictures"] if not p["ignore"] and min(p["box"][2:]) >= SIZE_FLOOR
    ]


def _outlined(path: Path, marks) -> Image.Image:
    with Image.open(path) as source:
        image = source.convert("RGB")
    pen = ImageDraw.Draw(image)
    for (x, y, w, h), colour, label in marks:
        pen.rectangle((x, y, x + w - 1, y + h - 1), outline=colour, width=3)
        if label:
            pen.text((x + 4, y + 4), label, fill=colour, font_size=24)
    return image


def correct(rates: dict, rows: list[dict], screens: dict) -> dict:
    """`screens` maps a screen id to whether each numbered picture was missed.

    A crop row answers `picture`, `not` or `unsure`. A screen row has any `answer` once checked,
    with the numbers of boxes that are no picture and the counts of pictures without a box.
    """
    answers = [r["answer"].strip() for r in rows if r["kind"] == "crop"]
    pictures, others = answers.count("picture"), answers.count("not")
    kept = others / (pictures + others) if pictures + others else None
    out = {"crops_answered": pictures + others}
    for name in ("fdr", "false_per_screen"):
        value = rates.get(name)
        out[name] = None if value is None or kept is None else value * kept

    misses = total = fixed_misses = fixed_total = checked = 0
    for row in rows:
        if row["kind"] != "screen" or not row["answer"].strip():
            continue
        checked += 1
        labelled = screens[row["screen"]]
        wrong = {int(n) for n in (row.get("not_picture") or "").split()}
        missed = int(row.get("missed_unlabelled") or 0)
        found = int(row.get("found_unlabelled") or 0)
        misses += sum(labelled)
        total += len(labelled)
        fixed_misses += sum(m for n, m in enumerate(labelled) if n not in wrong) + missed
        fixed_total += len(labelled) - len(wrong & set(range(len(labelled)))) + missed + found
    out |= {
        "screens_answered": checked,
        "sample_fnr_labelled": misses / total if total else None,
        "sample_fnr_corrected": fixed_misses / fixed_total if fixed_total else None,
    }
    return out
