import pytest

from holy_screens.evaluate import evaluate, size_bucket


def screen(pictures=(), text=(), chrome=(), layout="chat", tags=()):
    return {
        "layout": layout,
        "width": 1000,
        "height": 1000,
        "tags": list(tags),
        "pictures": [
            {"box": list(p), "visible": [list(p)], "tags": [], "ignore": False} for p in pictures
        ],
        "text": [list(t) for t in text],
        "chrome": [list(c) for c in chrome],
    }


@pytest.mark.parametrize(
    ("box", "bucket"),
    [
        ((0, 0, 63, 500), "tiny"),
        ((0, 0, 64, 64), "small"),
        ((0, 0, 160, 900), "medium"),
        ((0, 0, 384, 384), "large"),
    ],
)
def test_size_bucket_uses_the_short_side(box, bucket):
    assert size_bucket(box) == bucket


def test_exact_predictions_give_full_recall_and_no_false_boxes():
    truth = {"a": screen(pictures=[(0, 0, 100, 100), (500, 500, 400, 400)])}
    report = evaluate(truth, {"a": [[0, 0, 100, 100], [500, 500, 400, 400]]})
    assert report["recall"] == {"covered": 1.0, "found": 1.0, "resolved": 1.0, "pictures": 2}
    assert report["false_boxes"]["total"] == 0
    assert report["area"]["sent_over_picture"] == 1.0


def test_one_whole_screen_box_covers_but_does_not_find():
    truth = {"a": screen(pictures=[(0, 0, 100, 100)])}
    report = evaluate(truth, {"a": [[0, 0, 1000, 1000]]})
    assert report["recall"]["covered"] == 1.0
    assert report["recall"]["found"] == 0.0
    assert report["area"]["sent"] == 1.0
    assert report["area"]["sent_over_picture"] == 100.0


def test_recall_is_split_by_size_and_reports_the_worst_screen():
    truth = {
        "a": screen(pictures=[(0, 0, 40, 40)]),
        "b": screen(pictures=[(0, 0, 400, 400)]),
    }
    report = evaluate(truth, {"a": [], "b": [[0, 0, 400, 400]]})
    assert report["recall_by_size"]["tiny"]["covered"] == 0.0
    assert report["recall_by_size"]["large"]["covered"] == 1.0
    assert report["screen_recall"] == {"mean": 0.5, "worst": 0.0, "worst_screen": "a"}


def test_false_boxes_are_attributed_to_text_chrome_or_flat():
    truth = {"a": screen(text=[(0, 0, 100, 100)], chrome=[(200, 200, 100, 100)])}
    preds = {"a": [[0, 0, 100, 100], [200, 200, 100, 100], [600, 600, 50, 50]]}
    report = evaluate(truth, preds)
    assert report["false_boxes"] == {
        "total": 3,
        "text": 1,
        "chrome": 1,
        "flat": 1,
        "on_picture_free_screens": 3,
    }
    assert report["recall"] == {"covered": None, "found": None, "resolved": None, "pictures": 0}
    assert report["area"]["sent_over_picture"] is None


def test_box_over_text_on_a_picture_is_not_false():
    truth = {"a": screen(pictures=[(0, 0, 300, 300)], text=[(0, 0, 300, 50)])}
    assert evaluate(truth, {"a": [[0, 0, 300, 50]]})["false_boxes"]["total"] == 0


def test_ignored_slivers_count_neither_way():
    truth = {"a": screen(pictures=[(0, 0, 100, 4)])}
    truth["a"]["pictures"][0]["ignore"] = True
    report = evaluate(truth, {"a": [[0, 0, 100, 4]]})
    assert report["recall"]["pictures"] == 0
    assert report["false_boxes"]["total"] == 0


@pytest.mark.parametrize("preds", [{}, {"a": [], "b": []}, {"a": [[0, 0, 0, 5]]}])
def test_missing_unknown_or_degenerate_predictions_are_errors(preds):
    with pytest.raises(ValueError):
        evaluate({"a": screen()}, preds)


def test_the_box_of_a_mostly_hidden_picture_is_not_false():
    truth = {"a": screen(pictures=[(0, 0, 100, 100)])}
    truth["a"]["pictures"][0]["visible"] = [[0, 0, 100, 10], [0, 10, 10, 90]]
    report = evaluate(truth, {"a": [[0, 0, 100, 100]]})
    assert report["false_boxes"]["total"] == 0


def test_a_picture_is_resolved_only_by_a_box_not_much_larger_than_it():
    truth = {"a": screen(pictures=[(0, 0, 90, 90), (500, 500, 500, 500)])}
    report = evaluate(truth, {"a": [[0, 0, 1000, 1000]]})
    assert report["recall"]["resolved"] == 0.5
    assert report["recall_by_size"]["small"]["resolved"] == 0.0
    assert report["recall_by_size"]["large"]["resolved"] == 1.0


def test_a_larger_model_input_resolves_pictures_in_larger_boxes():
    truth = {"a": screen(pictures=[(0, 0, 250, 250)])}
    preds = {"a": [[0, 0, 1000, 1000]]}
    assert evaluate(truth, preds)["recall"]["resolved"] == 0.0
    assert evaluate(truth, preds, input_size=448)["recall"]["resolved"] == 1.0


def test_a_picture_too_long_for_one_view_is_resolved_by_several():
    truth = {"a": screen(pictures=[(0, 0, 600, 100)])}
    windows = [[0, 0, 200, 200], [200, 0, 200, 200], [400, 0, 200, 200]]
    assert evaluate(truth, {"a": windows})["recall"]["resolved"] == 1.0
    assert evaluate(truth, {"a": windows[:2]})["recall"]["resolved"] == 0.0


def test_a_picture_that_fits_one_view_is_not_resolved_by_parts():
    truth = {"a": screen(pictures=[(0, 0, 200, 100)])}
    halves = [[0, 0, 100, 100], [100, 0, 100, 100]]
    assert evaluate(truth, {"a": halves})["recall"]["resolved"] == 0.0


def test_resolved_is_split_by_the_model_floor():
    truth = {"a": screen(pictures=[(0, 0, 40, 40), (500, 500, 200, 200)])}
    report = evaluate(truth, {"a": [[0, 0, 40, 40]]})
    assert report["resolved_by_floor"]["under_floor"] == {
        "covered": 1.0,
        "found": 1.0,
        "resolved": 1.0,
        "pictures": 1,
    }
    assert report["resolved_by_floor"]["floor_and_up"]["resolved"] == 0.0


def test_a_box_on_an_ignored_region_is_not_false():
    truth = {
        "width": 100,
        "height": 100,
        "layout": "real",
        "pictures": [],
        "text": [],
        "chrome": [],
        "ignore_regions": [[0, 0, 50, 50]],
    }

    report = evaluate({"s": truth}, {"s": [[0, 0, 50, 50], [60, 60, 20, 20]]})

    assert report["false_boxes"]["total"] == 1
