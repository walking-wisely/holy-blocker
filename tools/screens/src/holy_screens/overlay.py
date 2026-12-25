"""Draw the truth, and optionally predictions, over a screen."""

from pathlib import Path

from PIL import Image, ImageDraw

COLOURS = {"chrome": (255, 150, 0), "text": (0, 120, 255)}
PICTURE, IGNORED, PREDICTED = (0, 220, 0), (150, 150, 150), (255, 0, 0)


def draw(screen: Path, truth: dict, target: Path, predicted=()) -> None:
    with Image.open(screen) as source:
        image = source.convert("RGB")
    pen = ImageDraw.Draw(image)
    width = 2 * truth["scale"]

    def box(rect, colour, line):
        x, y, w, h = rect
        pen.rectangle((x, y, x + w - 1, y + h - 1), outline=colour, width=line)

    for kind, colour in COLOURS.items():
        for rect in truth[kind]:
            box(rect, colour, 1)
    for picture in truth["pictures"]:
        box(picture["box"], IGNORED if picture["ignore"] else PICTURE, width)
    for rect in predicted:
        box(rect, PREDICTED, width)
    image.save(target)
