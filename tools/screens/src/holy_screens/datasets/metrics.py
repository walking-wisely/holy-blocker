"""Miss rates, false boxes and cost of the finder, per dataset and across them.

Rates are ratios of counts inside one dataset. Across datasets they are only ever averaged or
compared, never pooled. Intervals resample whole apps or sites.
"""

import hashlib

import numpy as np

from ..evaluate import COVER_THRESHOLD, FALSE_BOX_PICTURE_SHARE, IOU_THRESHOLD, _resolved, _share
from ..geometry import area, covered_area, iou, union_area

# The model input, and the smallest short side it reads.
INPUT_SIZE = 448
SIZE_FLOOR = 96
BUDGET = 6
BUCKETS = (("<64", 64), ("<96", 96), ("<160", 160), ("<384", 384), (">=384", float("inf")))


def size_bucket(box) -> str:
    short = min(box[2], box[3])
    return next(name for name, limit in BUCKETS if short < limit)


def split_of(dataset: str, group: str) -> str:
    """Half of the apps or sites are held out; a screen never decides."""
    digest = hashlib.sha256(f"{dataset}:{group}".encode()).digest()
    return "held_out" if digest[0] & 1 else "tune"


def _miss(box, visible, crops) -> tuple:
    needed = COVER_THRESHOLD * sum(map(area, visible))
    if covered_area(visible, crops) < needed:
        return "uncovered", False
    short = min(box[2], box[3])
    views = [c for c in crops if min(c[2], c[3]) * SIZE_FLOOR <= INPUT_SIZE * short]
    if covered_area(visible, views) < needed:
        return "shrunk", False
    return None, not _resolved(box, visible, crops, COVER_THRESHOLD, INPUT_SIZE)


def _false_boxes(boxes, frame, pictures, ignored) -> tuple[dict, list]:
    counts = {"true": 0, "false": 0, "fp_pixels": 0}
    false = []
    for box in boxes:
        on_picture = _share(box, pictures) >= FALSE_BOX_PICTURE_SHARE or any(
            iou(box, p) >= IOU_THRESHOLD for p in pictures
        )
        if on_picture:
            counts["true"] += 1
        elif _share(box, pictures + ignored) < FALSE_BOX_PICTURE_SHARE:
            counts["false"] += 1
            false.append(list(box))
    truth = [r for r in (_within(r, frame) for r in pictures + ignored) if r]
    counts["fp_pixels"] = int(union_area(list(boxes) + truth) - union_area(truth))
    return counts, false


def _within(rect, frame):
    x, y = max(rect[0], 0), max(rect[1], 0)
    w = min(rect[0] + rect[2], frame[0]) - x
    h = min(rect[1] + rect[3], frame[1]) - y
    return (x, y, w, h) if w > 0 and h > 0 else None


def screen(truth: dict, finder: dict, crops) -> dict:
    """One screen's figures. `crops` are the finder's crops without the gate's whole-frame pass."""
    frame = (truth["width"], truth["height"])
    crops = [tuple(c) for c in crops]
    first = [tuple(c) for c in finder["first"]]
    all_ = [tuple(c) for c in finder["all"]]
    shown = [tuple(r) for p in truth["pictures"] for r in p["visible"]]
    ignored = [tuple(r) for r in truth.get("ignore_regions", [])]

    pictures = []
    for picture in truth["pictures"]:
        if picture["ignore"]:
            continue
        box = picture["box"]
        visible = [tuple(r) for r in picture["visible"]]
        miss, split = _miss(box, visible, first)
        pictures.append(
            {
                "short": min(box[2], box[3]),
                "bucket": size_bucket(box),
                "type": picture.get("type", "picture"),
                "miss": miss,
                "split": split,
                "miss_all": _miss(box, visible, all_)[0],
            }
        )

    counts, false = _false_boxes(crops, frame, shown, ignored)
    raw, _ = _false_boxes([tuple(b) for b in finder["boxes"]], frame, shown, ignored)
    known = [r for r in (_within(r, frame) for r in shown + ignored) if r]
    return {
        "group": truth.get("group", truth.get("id", "")),
        "pictures": pictures,
        "passes": finder["passes"],
        "crops": counts,
        "false_crops": false,
        "boxes": raw,
        "negative_pixels": int(frame[0] * frame[1] - union_area(known)),
        "find_ms": finder["find_ms"],
    }


def _terms(record: dict) -> dict:
    """Numerator and denominator of every rate, for one screen."""
    big = [p for p in record["pictures"] if p["short"] >= SIZE_FLOOR]
    small = [p for p in record["pictures"] if p["short"] < SIZE_FLOOR]
    crops, raw = record["crops"], record["boxes"]
    return {
        "fnr": (sum(bool(p["miss"]) for p in big), len(big)),
        "fnr_uncovered": (sum(p["miss"] == "uncovered" for p in big), len(big)),
        "fnr_shrunk": (sum(p["miss"] == "shrunk" for p in big), len(big)),
        "split_across_crops": (sum(p["split"] for p in big), len(big)),
        "fnr_all_scans": (sum(bool(p["miss_all"]) for p in big), len(big)),
        "fnr_small": (sum(bool(p["miss"]) for p in small), len(small)),
        "screens_with_miss": (any(p["miss"] for p in big), bool(big)),
        "passes_over_6": (record["passes"] > BUDGET, 1),
        "false_per_screen": (crops["false"], 1),
        "fdr": (crops["false"], crops["false"] + crops["true"]),
        "pixel_fpr": (crops["fp_pixels"], record["negative_pixels"]),
        "boxes_false_per_screen": (raw["false"], 1),
        "boxes_fdr": (raw["false"], raw["false"] + raw["true"]),
        "boxes_pixel_fpr": (raw["fp_pixels"], record["negative_pixels"]),
    }


def _percentiles(values) -> dict:
    ordered = sorted(values)
    at = lambda share: ordered[min(len(ordered) - 1, int(len(ordered) * share))]
    return {"p50": at(0.5), "p95": at(0.95), "max": ordered[-1]}


def _ratio(numerator, denominator):
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(denominator > 0, numerator / np.maximum(denominator, 1), np.nan)


def _interval(replicates):
    if np.isnan(replicates).all():
        return None
    return [round(float(v), 6) for v in np.nanpercentile(replicates, [2.5, 97.5])]


def _rates(found) -> dict:
    return {
        "pictures": len(found),
        "fnr": sum(bool(p["miss"]) for p in found) / len(found),
        "uncovered": sum(p["miss"] == "uncovered" for p in found) / len(found),
        "shrunk": sum(p["miss"] == "shrunk" for p in found) / len(found),
    }


def _breakdown(pictures, key, order=sorted) -> dict:
    groups = {}
    for picture in pictures:
        groups.setdefault(picture[key], []).append(picture)
    return {name: _rates(groups[name]) for name in order(groups)}


def summarise(records: list[dict], resamples=2000, seed=1) -> dict:
    """`replicates` are the bootstrap draws, for `combine`."""
    terms = [_terms(r) for r in records]
    names = list(terms[0])
    groups = {}
    for record, term in zip(records, terms):
        row = groups.setdefault(record["group"], np.zeros((len(names), 2)))
        row += np.array([term[n] for n in names], dtype=float)
    table = np.stack([groups[g] for g in sorted(groups)])
    total = table.sum(axis=0)

    rng = np.random.default_rng(seed)
    count = len(table)
    draws = np.zeros((resamples, len(names), 2))
    for start in range(0, resamples, 100):
        size = min(100, resamples - start)
        weights = rng.multinomial(count, np.full(count, 1 / count), size=size)
        draws[start : start + size] = np.tensordot(weights, table, axes=1)

    report, replicates = {}, {}
    for i, name in enumerate(names):
        value = float(_ratio(total[i, 0], total[i, 1]))
        replicates[name] = _ratio(draws[:, i, 0], draws[:, i, 1])
        report[name] = {
            "value": None if np.isnan(value) else value,
            "interval": _interval(replicates[name]),
        }
    pictures = [p for r in records for p in r["pictures"]]
    short = [p["short"] for p in pictures]
    report |= {
        "passes": _percentiles([r["passes"] for r in records]),
        "find_ms": _percentiles([r["find_ms"] for r in records]),
        "counts": {
            "screens": len(records),
            "groups": count,
            "pictures": sum(s >= SIZE_FLOOR for s in short),
            "small_pictures": sum(s < SIZE_FLOOR for s in short),
        },
        "by_size": _breakdown(pictures, "bucket", lambda found: [n for n, _ in BUCKETS if n in found]),
        "by_type": _breakdown([p for p in pictures if p["short"] >= SIZE_FLOOR], "type"),
        "replicates": replicates,
    }
    return report


def combine(reports: dict) -> dict:
    """The unweighted mean and the worst dataset for every rate, all of which are better lower."""
    out = {"mean": {}, "worst": {}}
    first = next(iter(reports.values()))
    for name in first["replicates"]:
        have = {d: r for d, r in reports.items() if r[name]["value"] is not None}
        if not have:
            continue
        values = {d: r[name]["value"] for d, r in have.items()}
        stacked = np.stack([r["replicates"][name] for r in have.values()])
        worst = max(values, key=values.get)
        out["mean"][name] = {
            "value": sum(values.values()) / len(values),
            "interval": _interval(stacked.mean(axis=0)),
        }
        out["worst"][name] = {
            "value": values[worst],
            "interval": _interval(stacked.max(axis=0)),
            "dataset": worst,
        }
    return out
