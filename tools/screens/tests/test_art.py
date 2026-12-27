import numpy as np
import pytest
from PIL import Image

from holy_screens import art


def flat_cells(image) -> float:
    """Share of 8x8 cells whose commonest colour covers at least 30% of them."""
    pixels = np.asarray(image.convert("RGB")).astype(np.uint32)
    packed = pixels[..., 0] << 16 | pixels[..., 1] << 8 | pixels[..., 2]
    h, w = packed.shape
    flat = total = 0
    for y in range(0, h - 7, 8):
        for x in range(0, w - 7, 8):
            _, counts = np.unique(packed[y : y + 8, x : x + 8], return_counts=True)
            flat += counts.max() >= 0.3 * 64
            total += 1
    return flat / total


@pytest.mark.parametrize("kind", ["drawn", "cel"])
def test_art_is_reproducible_and_varies_with_the_number(kind):
    assert art.draw(kind, 3).tobytes() == art.draw(kind, 3).tobytes()
    assert art.draw(kind, 3).tobytes() != art.draw(kind, 4).tobytes()


@pytest.mark.parametrize("kind", ["drawn", "cel"])
def test_art_is_mostly_flat_colour_with_edges(kind):
    image = art.draw(kind, 1)

    assert flat_cells(image) > 0.7
    assert len(image.getcolors(1 << 20)) > 16


def test_written_art_is_named_in_order(tmp_path):
    names = art.write("cel", tmp_path, 3)

    assert names == ["cel-000.png", "cel-001.png", "cel-002.png"]
    assert Image.open(tmp_path / names[2]).size == art.SIZE
