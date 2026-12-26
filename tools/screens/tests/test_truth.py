from holy_screens.geometry import intersect, union_area
from holy_screens.truth import build_truth, occluder_rects


def item(kind, box, chain=(), tags=(), radius=0):
    return {
        "kind": kind,
        "box": box,
        "full": box,
        "chain": list(chain),
        "tags": list(tags),
        "radius": radius,
    }


def layer(rect, chain, radius=0):
    return {"box": rect, "chain": list(chain), "radius": radius}


def truth(items, layers=(), scale=1):
    return build_truth({"items": list(items), "layers": list(layers)}, 200, 200, scale)


def test_a_higher_layer_cuts_the_visible_part():
    result = truth([item("picture", [0, 0, 100, 100])], [layer([0, 0, 100, 50], [1])])
    [picture] = result["pictures"]
    assert picture["box"] == [0, 50, 100, 50]
    assert "occluded" in picture["tags"]


def test_own_layer_and_lower_layers_do_not_cut():
    result = truth(
        [item("picture", [0, 0, 100, 100], chain=[2])],
        [layer([0, 0, 100, 100], [2]), layer([0, 0, 100, 100], [1])],
    )
    assert result["pictures"][0]["box"] == [0, 0, 100, 100]


def test_a_layer_nested_in_a_lower_window_stays_below_a_higher_window():
    result = truth(
        [item("picture", [0, 0, 100, 100], chain=[20])],
        [layer([0, 0, 100, 100], [10, 50])],
    )
    assert result["pictures"][0]["box"] == [0, 0, 100, 100]


def test_clipping_is_tagged_and_scale_converts_to_image_pixels():
    clipped = item("picture", [0, 0, 100, 40])
    clipped["full"] = [0, -60, 100, 100]
    [picture] = truth([clipped], scale=2)["pictures"]
    assert picture["box"] == [0, 0, 200, 80]
    assert "clipped" in picture["tags"]


def test_a_sliver_is_kept_but_ignored_and_a_hidden_picture_is_dropped():
    result = truth(
        [item("picture", [0, 0, 100, 6]), item("picture", [120, 120, 20, 20])],
        [layer([110, 110, 50, 50], [1])],
    )
    [picture] = result["pictures"]
    assert picture["ignore"] is True


def test_rounded_occluders_leave_only_the_outer_corners_uncovered():
    rects = occluder_rects([0, 0, 100, 100], 20)
    corner_left_visible = 400 - union_area(
        [hit for r in rects if (hit := intersect(r, (0, 0, 20, 20)))]
    )
    assert 60 < corner_left_visible < 110
    assert union_area(occluder_rects([0, 0, 100, 100], 0)) == 10000


def test_screen_tags_collect_picture_tags_and_mark_picture_free_screens():
    tagged = truth([item("picture", [0, 0, 100, 100], tags=["dark"])])
    assert tagged["tags"] == ["dark"]
    assert truth([item("text", [0, 0, 50, 10])])["tags"] == ["no_pictures"]
