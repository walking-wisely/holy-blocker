"""Turn each dataset's labels into the truth format of the evaluator.

A picture is a box the finder must cover. `ignore_regions` hold what is neither required nor
wrong to box: video, canvas, maps, page backgrounds, icons and content the labels cannot describe.
"""

import re

from ..geometry import area, intersect, iou

SAME_BOX = 0.9

_WEBUI_SCALES = {"default": 1, "iPad-Mini": 2, "iPad-Pro": 2, "iPhone-13 Pro": 3, "iPhone-SE": 3}
_WEBUI_PICTURES = ("img", "figure")
# Accessibility roles, lower case.
_WEBUI_IGNORED = {
    "application",
    "canvas",
    "embeddedobject",
    "graphics-symbol",
    "iframe",
    "iframepresentational",
    "map",
    "pluginobject",
    "video",
}

# clay/label_map.txt
_CLAY_IMAGE = 1
_CLAY_IGNORED = {2, 7, 15}  # PICTOGRAM, MAP, ADVERTISEMENT
_SEMANTIC_DROPS_PICTURE = {"Video", "Background Image", "Map View"}
_SEMANTIC_IGNORED = _SEMANTIC_DROPS_PICTURE | {"Web View", "Advertisement"}
# Rico view hierarchies are in the pixels of a 1440x2560 device.
_RICO_SHORT, _RICO_LONG = 1440, 2560


def screen2ax(objects: dict, width: int, height: int, name: str) -> dict:
    """Boxes are `[x_min, y_min, x_max, y_max]` in image pixels; the file name ends in a timestamp."""
    found = [
        _clip(box, width, height)
        for box, category in zip(objects["bbox"], objects["category"])
        if category == "AXImage"
    ]
    group = re.sub(r"_\d+(\.\w+)?$", "", name)
    return _screen(width, height, group, [("AXImage", b) for b in found if b], [])


def webui_scale(device: str) -> int:
    name = device.split("_")[0]
    if name not in _WEBUI_SCALES:
        raise ValueError(f"unknown device {device!r}")
    return _WEBUI_SCALES[name]


def webui(labels, content_boxes, device: str, name: str, width: int, height: int) -> dict:
    """`contentBoxes` are `[x_min, y_min, x_max, y_max]` in CSS pixels. The file name starts with
    the page's id; the repack holds no address, so a site cannot be told apart from a page.
    """
    scale = webui_scale(device)
    pictures, ignored = [], []
    for names, box in zip(labels, content_boxes):
        if box is None:
            continue
        clipped = _clip([v * scale for v in box], width, height)
        if not clipped:
            continue
        names = {n.lower() for n in names}
        kind = next((n for n in _WEBUI_PICTURES if n in names), None)
        if names & _WEBUI_IGNORED:
            ignored.append(clipped)
        elif kind:
            pictures.append((kind, clipped))

    kept = []
    for kind, box in sorted(pictures, key=lambda p: _WEBUI_PICTURES.index(p[0])):
        # A figure around an image also holds its caption.
        duplicate = any(
            iou(tuple(box), tuple(other)) >= SAME_BOX
            or (kind == "figure" and k == "img" and _inside(other, box))
            for k, other in kept
        )
        if not duplicate:
            kept.append((kind, box))
    return _screen(width, height, name.split("_")[0], kept, ignored)


def rico(root, labels: dict, semantic, width: int, height: int, package: str) -> dict:
    """`labels` maps a node's `pointer` to its CLAY label; `semantic` is Rico's annotation tree."""
    wide, tall = (_RICO_LONG, _RICO_SHORT) if width > height else (_RICO_SHORT, _RICO_LONG)

    def scaled(bounds):
        x0, y0, x1, y1 = bounds
        return _clip(
            [x0 * width / wide, y0 * height / tall, x1 * width / wide, y1 * height / tall],
            width,
            height,
        )

    notes = [
        (node.get("componentLabel"), box)
        for node in _walk(semantic)
        if node.get("componentLabel") in _SEMANTIC_IGNORED and (box := scaled(node["bounds"]))
    ]
    dropping = [b for label, b in notes if label in _SEMANTIC_DROPS_PICTURE]
    pictures, ignored = [], []
    for node in _walk(root):
        label = labels.get(node.get("pointer"))
        if label != _CLAY_IMAGE and label not in _CLAY_IGNORED:
            continue
        box = scaled(node["bounds"])
        if not box:
            continue
        if label in _CLAY_IGNORED:
            ignored.append(box)
        elif not any(iou(tuple(box), tuple(d)) >= SAME_BOX for d in dropping):
            if not any(iou(tuple(box), tuple(p)) >= SAME_BOX for _, p in pictures):
                pictures.append(("IMAGE", box))
    ignored += [b for _, b in notes if b not in ignored]
    return _screen(width, height, package, pictures, ignored)


def _walk(node):
    stack = [node] if node else []
    while stack:
        node = stack.pop()
        yield node
        stack.extend(child for child in reversed(node.get("children") or []) if child)


def _clip(box, width: int, height: int):
    """`[x_min, y_min, x_max, y_max]` as `[x, y, width, height]` inside the image, or None."""
    x0, y0 = max(0, round(box[0])), max(0, round(box[1]))
    x1, y1 = min(width, round(box[2])), min(height, round(box[3]))
    return [x0, y0, x1 - x0, y1 - y0] if x1 > x0 and y1 > y0 else None


def _inside(inner, outer) -> bool:
    hit = intersect(tuple(inner), tuple(outer))
    return hit is not None and area(hit) >= SAME_BOX * area(tuple(inner))


def _screen(width, height, group, pictures, ignored) -> dict:
    return {
        "width": width,
        "height": height,
        "group": group,
        "layout": "real",
        "tags": [] if pictures else ["no_pictures"],
        "pictures": [
            {"box": box, "visible": [box], "tags": [], "type": kind, "ignore": False}
            for kind, box in pictures
        ],
        "text": [],
        "chrome": [],
        "ignore_regions": ignored,
    }
