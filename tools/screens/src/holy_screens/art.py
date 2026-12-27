"""Procedural drawn pictures, to measure the finder on flat colour. Every shape is original.

`drawn` is flat-filled illustration with outlines; `cel` adds the two or three hard-edged tone
bands of cel shading. Both are painted at twice the size and reduced, which anti-aliases edges.
"""

import colorsys
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw

SIZE = (640, 480)
_SCALE = 2
_INK = (30, 24, 36)


def _colour(rng, hue=None, light=None) -> tuple:
    r, g, b = colorsys.hls_to_rgb(
        rng.random() if hue is None else hue,
        rng.uniform(0.35, 0.75) if light is None else light,
        rng.uniform(0.35, 0.85),
    )
    return (int(r * 255), int(g * 255), int(b * 255))


def _shade(colour, factor) -> tuple:
    return tuple(min(255, int(c * factor)) for c in colour)


def _shape(image, rng, box, fill, cel, line):
    """An ellipse or polygon with an outline, shaded on one side and lit on the other for cel."""
    x0, y0, x1, y1 = box
    mask = Image.new("1", image.size)
    pen = ImageDraw.Draw(mask)
    if rng.random() < 0.6:
        outline = None
        pen.ellipse(box, fill=1)
    else:
        outline = [
            (rng.uniform(x0, x1), y0),
            (x1, rng.uniform(y0, y1)),
            (rng.uniform((x0 + x1) / 2, x1), y1),
            (rng.uniform(x0, (x0 + x1) / 2), y1),
            (x0, rng.uniform(y0, y1)),
        ]
        pen.polygon(outline, fill=1)
    image.paste(fill, (0, 0), mask)
    if cel:
        for factor, dx, dy in ((0.68, 0.3, 0.25), (1.3, -0.55, -0.5)):
            moved = Image.new("1", image.size)
            offset = (int((x1 - x0) * dx), int((y1 - y0) * dy))
            ImageDraw.Draw(moved).ellipse(
                (x0 + offset[0], y0 + offset[1], x1 + offset[0], y1 + offset[1]), fill=1
            )
            image.paste(_shade(fill, factor), (0, 0), ImageChops.logical_and(mask, moved))
    pen = ImageDraw.Draw(image)
    if outline is None:
        pen.ellipse(box, outline=_INK, width=line)
    else:
        pen.line(outline + outline[:1], fill=_INK, width=line, joint="curve")


def draw(kind: str, number: int) -> Image.Image:
    rng = random.Random(f"{kind}:{number}")
    cel = kind == "cel"
    width, height = SIZE[0] * _SCALE, SIZE[1] * _SCALE
    line = rng.randint(2, 5) * _SCALE
    image = Image.new("RGB", (width, height), _colour(rng, light=rng.uniform(0.6, 0.85)))
    pen = ImageDraw.Draw(image)

    horizon = rng.uniform(0.45, 0.75) * height
    for depth in range(rng.randint(2, 4)):
        base = horizon + depth * (height - horizon) / 4
        ridge = [(x, base - rng.uniform(0, 0.18) * height) for x in range(0, width + 160, 160)]
        ground = [(0, height), *ridge, (ridge[-1][0], height)]
        pen.polygon(ground, fill=_colour(rng))
        pen.line(ridge, fill=_INK, width=line, joint="curve")

    for _ in range(rng.randint(3, 8)):
        w, h = rng.uniform(0.1, 0.45) * width, rng.uniform(0.12, 0.55) * height
        x, y = rng.uniform(-0.1, 0.9) * width, rng.uniform(-0.1, 0.85) * height
        _shape(image, rng, (x, y, x + w, y + h), _colour(rng), cel, line)

    # A round creature with eyes and a mouth, for fine dark lines inside a flat field.
    size = rng.uniform(0.3, 0.6) * height
    x, y = rng.uniform(0.1, 0.6) * width, rng.uniform(0.15, 0.4) * height
    _shape(image, rng, (x, y, x + size, y + size), _colour(rng, light=0.72), cel, line)
    pen = ImageDraw.Draw(image)
    for eye in (0.3, 0.62):
        ex, ey, r = x + size * eye, y + size * 0.36, size * 0.07
        pen.ellipse((ex - r, ey - r, ex + r, ey + r * 1.5), fill=_INK)
        pen.ellipse((ex - r / 2, ey - r / 2, ex, ey), fill=(255, 255, 255))
    pen.arc(
        (x + size * 0.32, y + size * 0.45, x + size * 0.68, y + size * 0.72),
        20,
        160,
        fill=_INK,
        width=line,
    )
    return image.resize(SIZE, Image.Resampling.LANCZOS)


def write(kind: str, directory: Path, count: int) -> list[str]:
    directory.mkdir(parents=True, exist_ok=True)
    names = [f"{kind}-{n:03}.png" for n in range(count)]
    for number, name in enumerate(names):
        draw(kind, number).save(directory / name)
    return names
