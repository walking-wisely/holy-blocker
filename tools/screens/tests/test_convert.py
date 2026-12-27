import pytest

from holy_screens.datasets import convert


def boxes(screen):
    return [(p["type"], p["box"]) for p in screen["pictures"]]


def test_screen2ax_keeps_images_as_clipped_xywh():
    objects = {
        "bbox": [[10, 20, 210, 120], [0, 0, 50, 50], [-5, 90, 40, 400], [7, 7, 7, 30]],
        "category": ["AXImage", "AXButton", "AXImage", "AXImage"],
    }

    screen = convert.screen2ax(objects, 300, 200, "com_acme_App_1724068718.jpg")

    assert boxes(screen) == [("AXImage", [10, 20, 200, 100]), ("AXImage", [0, 90, 40, 110])]
    assert screen["group"] == "com_acme_App"
    assert (screen["width"], screen["height"]) == (300, 200)


@pytest.mark.parametrize(
    "device,scale",
    [
        ("default_1280-720", 1),
        ("iPad-Mini", 2),
        ("iPad-Pro", 2),
        ("iPhone-13 Pro", 3),
        ("iPhone-SE", 3),
    ],
)
def test_webui_scale_follows_the_device(device, scale):
    assert convert.webui_scale(device) == scale


def test_webui_scale_refuses_an_unknown_device():
    with pytest.raises(ValueError):
        convert.webui_scale("Pixel-9")


def test_webui_takes_img_and_figure_once_and_ignores_what_it_cannot_describe():
    labels = [["img"], ["figure"], ["Iframe"], ["Canvas", "generic"], ["button"], ["img"], ["figure"]]
    content = [
        [10, 10, 110, 110],
        [8, 8, 120, 140],
        [200, 0, 260, 60],
        [0, 200, 50, 250],
        [0, 0, 5, 5],
        [10, 10, 110, 111],
        [300, 300, 340, 340],
    ]

    screen = convert.webui(labels, content, "iPad-Pro", "1655_iPad-Pro-screenshot.webp", 1000, 1000)

    assert boxes(screen) == [("img", [20, 20, 200, 200]), ("figure", [600, 600, 80, 80])]
    assert screen["ignore_regions"] == [[400, 0, 120, 120], [0, 400, 100, 100]]
    assert screen["group"] == "1655"


def node(pointer, bounds, *children):
    return {"pointer": pointer, "bounds": bounds, "children": list(children)}


def semantic(label, bounds, *children):
    return {"componentLabel": label, "bounds": bounds, "children": list(children)}


def test_rico_scales_clay_boxes_to_the_screenshot_and_ignores_what_is_not_a_picture():
    root = node(
        "r",
        [0, 0, 1440, 2560],
        node("img", [0, 0, 400, 400]),
        node("icon", [400, 0, 560, 160]),
        node("map", [0, 400, 400, 800]),
        node("ad", [0, 800, 1440, 960]),
        node("noise", [0, 960, 400, 1200]),
        node("bg", [0, 1200, 1440, 2560]),
    )
    labels = {"img": 1, "icon": 2, "map": 7, "ad": 15, "noise": 0, "bg": 1}
    notes = semantic("", [0, 0, 1440, 2560], semantic("Background Image", [0, 1200, 1440, 2560]))

    screen = convert.rico(root, labels, notes, 1080, 1920, "com.acme")

    assert boxes(screen) == [("IMAGE", [0, 0, 300, 300])]
    assert screen["ignore_regions"] == [
        [300, 0, 120, 120],
        [0, 300, 300, 300],
        [0, 600, 1080, 120],
        [0, 900, 1080, 1020],
    ]


def test_rico_landscape_screens_are_scaled_from_the_landscape_hierarchy():
    root = node("r", [0, 0, 2560, 1440], node("img", [1280, 720, 2560, 1440]))

    screen = convert.rico(root, {"img": 1}, None, 1920, 1080, "com.acme")

    assert boxes(screen) == [("IMAGE", [960, 540, 960, 540])]
