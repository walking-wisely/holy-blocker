import numpy as np

from holy_screens.render import check_mask


def screen(box, painted):
    x, y, w, h = painted
    pixels = np.zeros((100, 100, 3), dtype=np.uint8)
    pixels[y : y + h, x : x + w] = (255, 0, 255)
    picture = {"box": list(box), "visible": [list(box)], "tags": [], "ignore": False}
    return {"pictures": [picture]}, pixels


def test_a_box_that_matches_the_paint_passes():
    assert check_mask(*screen((10, 10, 40, 40), (10, 10, 40, 40))) == []


def test_a_shifted_box_fails_both_ways():
    assert len(check_mask(*screen((10, 10, 40, 40), (20, 10, 40, 40)))) == 2


def test_a_box_looser_than_the_paint_fails():
    assert len(check_mask(*screen((10, 10, 60, 60), (10, 10, 40, 40)))) == 1
