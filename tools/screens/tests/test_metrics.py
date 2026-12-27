import pytest

from holy_screens.datasets import metrics


def truth(pictures, ignore=(), width=2000, height=1000, group="a"):
    return {
        "width": width,
        "height": height,
        "group": group,
        "pictures": [
            {"box": list(b), "visible": [list(b)], "tags": [], "type": "img", "ignore": False}
            for b in pictures
        ],
        "ignore_regions": [list(r) for r in ignore],
    }


def finder(first, all_=None, passes=1, boxes=(), find_ms=1.0):
    return {
        "first": [list(b) for b in first],
        "all": [list(b) for b in (first if all_ is None else all_)],
        "passes": passes,
        "boxes": [list(b) for b in boxes],
        "find_ms": find_ms,
    }


def test_a_picture_outside_the_crops_is_uncovered_and_one_in_a_wide_crop_is_shrunk():
    whole = (0, 0, 2000, 1000)
    screen = truth([(0, 0, 100, 100), (500, 500, 300, 300)])

    record = metrics.screen(screen, finder([whole]), [])

    assert [p["miss"] for p in record["pictures"]] == ["shrunk", None]
    record = metrics.screen(screen, finder([(500, 500, 300, 300)]), [])
    assert [p["miss"] for p in record["pictures"]] == ["uncovered", None]


def test_first_scan_and_all_scans_are_scored_apart():
    screen = truth([(0, 0, 100, 100)])

    record = metrics.screen(screen, finder([], [(0, 0, 100, 100)]), [])

    assert record["pictures"][0]["miss"] == "uncovered"
    assert record["pictures"][0]["miss_all"] is None


def test_a_picture_split_between_two_crops_is_covered_but_flagged():
    screen = truth([(0, 0, 200, 200)])

    record = metrics.screen(screen, finder([(0, 0, 110, 200), (100, 0, 110, 200)]), [])

    assert record["pictures"][0]["miss"] is None
    assert record["pictures"][0]["split"]


@pytest.mark.parametrize(
    "side,bucket", [(63, "<64"), (64, "<96"), (96, "<160"), (383, "<384"), (384, ">=384")]
)
def test_size_buckets_split_at_their_limits(side, bucket):
    assert metrics.size_bucket((0, 0, side, 900)) == bucket


def test_false_boxes_pixels_and_neutral_boxes():
    screen = truth([(0, 0, 100, 100)], ignore=[(500, 0, 100, 100)], width=1000, height=100)
    crops = [(0, 0, 100, 100), (500, 0, 100, 100), (800, 0, 100, 100)]

    record = metrics.screen(screen, finder(crops), crops)

    assert record["crops"] == {"true": 1, "false": 1, "fp_pixels": 10_000}
    assert record["negative_pixels"] == 80_000
    assert record["false_crops"] == [[800, 0, 100, 100]]


def records(*groups):
    """One record per (group, pictures, misses)."""
    out = []
    for group, pictures, misses in groups:
        screen = truth([(i * 100, 0, 96, 96) for i in range(pictures)], group=group)
        found = [(i * 100, 0, 96, 96) for i in range(misses, pictures)]
        out.append(metrics.screen(screen, finder(found, passes=1 + 6 * misses), []))
    return out


def test_dataset_rates_are_ratios_of_counts():
    report = metrics.summarise(records(("a", 3, 1), ("b", 1, 1), ("c", 0, 0)), resamples=200)

    assert report["fnr"]["value"] == pytest.approx(0.5)
    assert report["screens_with_miss"]["value"] == pytest.approx(1.0)
    assert report["passes_over_6"]["value"] == pytest.approx(2 / 3)
    assert report["passes"] == {"p50": 7, "p95": 7, "max": 7}
    assert report["counts"] == {"screens": 3, "groups": 3, "pictures": 4, "small_pictures": 0}


def test_the_interval_resamples_whole_groups():
    one = metrics.summarise(records(("a", 2, 2), ("a", 2, 0)), resamples=200)
    two = metrics.summarise(records(("a", 2, 2), ("b", 2, 0)), resamples=200)

    assert one["fnr"]["interval"] == [0.5, 0.5]
    assert two["fnr"]["interval"] == [0.0, 1.0]


def test_datasets_are_averaged_without_pooling_and_the_worst_is_the_highest():
    combined = metrics.combine(
        {
            "big": metrics.summarise(records(*[("a", 4, 0)] * 9), resamples=100),
            "small": metrics.summarise(records(("b", 2, 2)), resamples=100),
        }
    )

    assert combined["mean"]["fnr"]["value"] == pytest.approx(0.5)
    assert combined["worst"]["fnr"] == {"value": 1.0, "interval": [1.0, 1.0], "dataset": "small"}


def test_a_group_is_on_one_side_of_the_split_and_both_sides_are_used():
    sides = {metrics.split_of("web", f"site{i}.com") for i in range(40)}

    assert sides == {"tune", "held_out"}
    assert metrics.split_of("web", "x.com") == metrics.split_of("web", "x.com")


def test_breakdowns_list_sizes_in_order_and_types_only_from_the_headline_sizes():
    screen = truth([(0, 0, 40, 40), (100, 100, 400, 400), (600, 0, 100, 100)])

    report = metrics.summarise([metrics.screen(screen, finder([]), [])], resamples=50)

    assert list(report["by_size"]) == ["<64", "<160", ">=384"]
    assert report["by_type"]["img"]["pictures"] == 2
