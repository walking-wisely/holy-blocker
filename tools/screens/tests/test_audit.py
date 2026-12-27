import pytest

from holy_screens.datasets import audit


def test_crops_answered_as_pictures_lower_the_false_discovery_share():
    rows = [{"kind": "crop", "answer": a} for a in ["picture", "not", "not", "not", "unsure", ""]]

    corrected = audit.correct({"fdr": 0.4, "false_per_screen": 2.0}, rows, {})

    assert corrected["crops_answered"] == 4
    assert corrected["fdr"] == pytest.approx(0.3)
    assert corrected["false_per_screen"] == pytest.approx(1.5)


def test_screens_answered_correct_the_miss_rate_on_the_audited_sample():
    screens = {"s1": [True, False, False], "s2": [True]}
    rows = [
        {
            "kind": "screen",
            "screen": "s1",
            "not_picture": "0",
            "missed_unlabelled": "2",
            "found_unlabelled": "1",
            "answer": "done",
        },
        {"kind": "screen", "screen": "s2", "answer": ""},
    ]

    corrected = audit.correct({"fdr": None, "false_per_screen": 0.0}, rows, screens)

    assert corrected["screens_answered"] == 1
    assert corrected["sample_fnr_labelled"] == pytest.approx(1 / 3)
    assert corrected["sample_fnr_corrected"] == pytest.approx(2 / 5)
