"""Turn the measured DOM of one screen into ground truth in image pixels."""

from math import sqrt

from .geometry import area, bounding, subtract

# A visible remainder whose largest piece is thinner than this many CSS pixels cannot be
# recognised, so finding it is neither required nor wrong.
MIN_VISIBLE_SIDE = 12
CORNER_STEPS = 4


def occluder_rects(box, radius) -> list:
    """A rounded surface as rectangles, each corner stepped in `CORNER_STEPS` bands."""
    x, y, w, h = box
    r = min(radius, w / 2, h / 2)
    if r <= 0:
        return [(x, y, w, h)]
    rects = [(x, y + r, w, h - 2 * r)]
    step = r / CORNER_STEPS
    for band in range(CORNER_STEPS):
        inset = r - sqrt(r * r - (r - (band + 0.5) * step) ** 2)
        width = w - 2 * inset
        rects.append((x + inset, y + band * step, width, step))
        rects.append((x + inset, y + h - (band + 1) * step, width, step))
    return rects


def build_truth(dom: dict, width: int, height: int, scale: int) -> dict:
    """`chain` is the list of `data-layer` values from the root down; comparing chains
    orders two surfaces, and an ancestor always sorts below its descendants.
    """
    pictures, regions = [], {"text": [], "chrome": []}
    for item in dom["items"]:
        occluders = [
            rect
            for layer in dom["layers"]
            if layer["chain"] > item["chain"]
            for rect in occluder_rects(layer["box"], layer["radius"])
        ]
        clipped = tuple(item["box"])
        pieces = subtract(clipped, occluders) if area(clipped) > 0 else []
        visible = [p for p in (_pixels(p, scale) for p in pieces) if p[2] > 0 and p[3] > 0]
        if not visible:
            continue
        if item["kind"] != "picture":
            regions[item["kind"]].extend(visible)
            continue
        tags = set(item["tags"]) - {""}
        if sum(map(area, pieces)) < area(clipped):
            tags.add("occluded")
        if area(clipped) < 0.99 * area(tuple(item["full"])):
            tags.add("clipped")
        pictures.append(
            {
                "box": list(bounding(visible)),
                "visible": [list(p) for p in visible],
                "tags": sorted(tags),
                "ignore": max(min(p[2], p[3]) for p in pieces) < MIN_VISIBLE_SIDE,
            }
        )
    tags = {t for p in pictures if not p["ignore"] for t in p["tags"]}
    if not any(not p["ignore"] for p in pictures):
        tags.add("no_pictures")
    return {
        "width": width * scale,
        "height": height * scale,
        "tags": sorted(tags),
        "pictures": pictures,
        "text": [list(r) for r in regions["text"]],
        "chrome": [list(r) for r in regions["chrome"]],
    }


def _pixels(rect, scale) -> tuple:
    left, top = round(rect[0] * scale), round(rect[1] * scale)
    right, bottom = round((rect[0] + rect[2]) * scale), round((rect[1] + rect[3]) * scale)
    return (left, top, right - left, bottom - top)
