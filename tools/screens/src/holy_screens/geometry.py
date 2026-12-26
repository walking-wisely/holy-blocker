"""Axis-aligned rectangles as (x, y, width, height)."""

Rect = tuple[float, float, float, float]


def area(rect: Rect) -> float:
    return rect[2] * rect[3]


def intersect(a: Rect, b: Rect) -> Rect | None:
    left, top = max(a[0], b[0]), max(a[1], b[1])
    right = min(a[0] + a[2], b[0] + b[2])
    bottom = min(a[1] + a[3], b[1] + b[3])
    if right <= left or bottom <= top:
        return None
    return (left, top, right - left, bottom - top)


def subtract(rect: Rect, occluders: list[Rect]) -> list[Rect]:
    pieces = [rect]
    for occluder in occluders:
        pieces = [part for piece in pieces for part in _cut(piece, occluder)]
    return pieces


def _cut(rect: Rect, occluder: Rect) -> list[Rect]:
    hole = intersect(rect, occluder)
    if hole is None:
        return [rect]
    x, y, w, h = rect
    hx, hy, hw, hh = hole
    parts = [
        (x, y, w, hy - y),
        (x, hy + hh, w, y + h - hy - hh),
        (x, hy, hx - x, hh),
        (hx + hw, hy, x + w - hx - hw, hh),
    ]
    return [p for p in parts if p[2] > 0 and p[3] > 0]


def bounding(rects: list[Rect]) -> Rect:
    left = min(r[0] for r in rects)
    top = min(r[1] for r in rects)
    right = max(r[0] + r[2] for r in rects)
    bottom = max(r[1] + r[3] for r in rects)
    return (left, top, right - left, bottom - top)


def union_area(rects: list[Rect]) -> float:
    edges = sorted({x for r in rects for x in (r[0], r[0] + r[2])})
    total = 0.0
    for left, right in zip(edges, edges[1:]):
        spans = sorted((r[1], r[1] + r[3]) for r in rects if r[0] <= left and r[0] + r[2] >= right)
        end = float("-inf")
        for top, bottom in spans:
            if bottom > end:
                total += (right - left) * (bottom - max(top, end))
                end = bottom
    return total


def covered_area(region: list[Rect], by: list[Rect]) -> float:
    """Area of the disjoint `region` pieces that lies inside the union of `by`."""
    return sum(
        union_area([hit for other in by if (hit := intersect(piece, other))]) for piece in region
    )


def iou(a: Rect, b: Rect) -> float:
    hit = intersect(a, b)
    if hit is None:
        return 0.0
    return area(hit) / (area(a) + area(b) - area(hit))
