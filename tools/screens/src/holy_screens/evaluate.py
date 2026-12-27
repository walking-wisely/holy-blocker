"""Score predicted picture boxes against the ground truth of generated screens."""

from .geometry import area, covered_area, iou, union_area

COVER_THRESHOLD = 0.9
IOU_THRESHOLD = 0.5
FALSE_BOX_PICTURE_SHARE = 0.5
REGION_SHARE = 0.25
# The classifier sees a box with its short side at its input size; 96 px is the measured floor.
INPUT_SIZE = 224
SIZE_FLOOR = 96

SIZE_BUCKETS = (("tiny", 64), ("small", 160), ("medium", 384), ("large", float("inf")))


def size_bucket(box) -> str:
    """Bucket by the short side in image pixels."""
    short = min(box[2], box[3])
    return next(name for name, limit in SIZE_BUCKETS if short < limit)


def evaluate(
    truths: dict,
    predictions: dict,
    cover=COVER_THRESHOLD,
    min_iou=IOU_THRESHOLD,
    input_size=INPUT_SIZE,
) -> dict:
    """`covered` is the share of pictures whose visible area the predictions contain;
    `found` requires one box that matches the picture by IoU; `resolved` requires one box
    that covers it without shrinking it below the classifier's size floor, or several such
    boxes for a picture too long to fit one.
    """
    if truths.keys() != predictions.keys():
        missing = sorted(truths.keys() - predictions.keys())[:5]
        unknown = sorted(predictions.keys() - truths.keys())[:5]
        raise ValueError(f"screens differ: missing {missing}, unknown {unknown}")

    hits = []
    by_screen = {}
    false = {"total": 0, "text": 0, "chrome": 0, "flat": 0, "on_picture_free_screens": 0}
    sent = shown = total = 0.0

    for screen_id, truth in truths.items():
        boxes = [tuple(b) for b in predictions[screen_id]]
        if any(b[2] <= 0 or b[3] <= 0 for b in boxes):
            raise ValueError(f"{screen_id}: box with no area")
        frame = (0, 0, truth["width"], truth["height"])
        boxes_area = union_area(boxes)
        everything = [tuple(r) for p in truth["pictures"] for r in p["visible"]]
        counted = [p for p in truth["pictures"] if not p["ignore"]]
        ignored = [tuple(r) for r in truth.get("ignore_regions", [])]

        sent += covered_area([frame], boxes)
        shown += union_area(everything)
        total += area(frame)

        for picture in counted:
            visible = [tuple(r) for r in picture["visible"]]
            hit = {
                "covered": covered_area(visible, boxes) >= cover * sum(map(area, visible)),
                "found": any(iou(b, tuple(picture["box"])) >= min_iou for b in boxes),
                "resolved": _resolved(picture["box"], visible, boxes, cover, input_size),
                "size": size_bucket(picture["box"]),
                # A picture under the floor can only be enlarged, which adds no detail.
                "floor": "floor_and_up" if min(picture["box"][2:]) >= SIZE_FLOOR else "under_floor",
                "tags": picture["tags"],
                "layout": truth["layout"],
            }
            hits.append(hit)
            by_screen.setdefault(screen_id, []).append(hit["covered"])

        if not boxes_area:
            continue
        for box in boxes:
            # A hidden picture's bounding box holds little of it and is still the right answer.
            if _share(box, everything + ignored) >= FALSE_BOX_PICTURE_SHARE or any(
                iou(box, tuple(p["box"])) >= min_iou for p in truth["pictures"]
            ):
                continue
            false["total"] += 1
            if _share(box, truth["text"]) >= REGION_SHARE:
                false["text"] += 1
            elif _share(box, truth["chrome"]) >= REGION_SHARE:
                false["chrome"] += 1
            else:
                false["flat"] += 1
            if not counted:
                false["on_picture_free_screens"] += 1

    rates = {sid: sum(found) / len(found) for sid, found in by_screen.items()}
    worst = min(rates, key=lambda sid: (rates[sid], sid)) if rates else None
    return {
        "screens": len(truths),
        "recall": _recall(hits),
        "resolved_by_floor": _grouped(hits, lambda h: [h["floor"]]),
        "recall_by_size": _grouped(hits, lambda h: [h["size"]]),
        "recall_by_tag": _grouped(hits, lambda h: h["tags"]),
        "recall_by_layout": _grouped(hits, lambda h: [h["layout"]]),
        "screen_recall": {
            "mean": sum(rates.values()) / len(rates) if rates else None,
            "worst": rates[worst] if rates else None,
            "worst_screen": worst,
        },
        "false_boxes": false,
        "area": {
            "sent": sent / total if total else None,
            "picture": shown / total if total else None,
            "sent_over_picture": sent / shown if shown else None,
        },
    }


def _resolved(box, visible, boxes, cover, input_size) -> bool:
    short, long = sorted(box[2:])
    views = [b for b in boxes if min(b[2:]) * SIZE_FLOOR <= input_size * short]
    needed = cover * sum(map(area, visible))
    if long * SIZE_FLOOR <= input_size * short:
        return any(covered_area(visible, [view]) >= needed for view in views)
    return bool(views) and covered_area(visible, views) >= needed


def _share(box, regions) -> float:
    return covered_area([box], [tuple(r) for r in regions]) / area(box)


def _recall(hits: list[dict]) -> dict:
    count = len(hits)
    return {
        "covered": sum(h["covered"] for h in hits) / count if count else None,
        "found": sum(h["found"] for h in hits) / count if count else None,
        "resolved": sum(h["resolved"] for h in hits) / count if count else None,
        "pictures": count,
    }


def _grouped(hits: list[dict], keys) -> dict:
    groups = {}
    for hit in hits:
        for key in keys(hit):
            groups.setdefault(key, []).append(hit)
    return {key: _recall(groups[key]) for key in sorted(groups)}
