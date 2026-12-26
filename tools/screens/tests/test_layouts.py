import random

import pytest

from holy_screens.layouts import LAYOUTS, Ctx
from holy_screens.plan import screen_specs


def render(name, seed, no_pictures=False):
    ctx = Ctx(random.Random(seed), 1280, 800, ["a.jpg", "b.jpg"], no_pictures)
    return LAYOUTS[name](ctx)


@pytest.mark.parametrize("name", sorted(LAYOUTS))
def test_same_seed_gives_the_same_html(name):
    assert render(name, 3) == render(name, 3)


@pytest.mark.parametrize("name", sorted(LAYOUTS))
def test_picture_free_screens_reference_no_photo(name):
    for seed in range(20):
        html = render(name, seed, no_pictures=True)
        assert "photos.test" not in html
        assert 'data-gt="picture"' not in html


def test_specs_are_stable_and_cover_every_layout_theme_and_scale():
    specs = screen_specs(7, 240)
    assert specs == screen_specs(7, 240)
    assert specs[:10] == screen_specs(7, 10)
    assert {(s["layout"], s["theme"], s["scale"]) for s in specs} == {
        (layout, theme, scale)
        for layout in LAYOUTS
        for theme in ("light", "dark")
        for scale in (1, 2)
    }
    assert any(s["no_pictures"] for s in specs)
