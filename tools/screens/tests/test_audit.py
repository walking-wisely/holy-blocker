import pytest

from holy_screens.datasets import audit, download, run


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


BLANK = ",".join(audit.COLUMNS) + "\ncrop,crop-000.png,1,,,,\n"


def answers(target, text):
    (target / "webui").mkdir(parents=True)
    path = target / "webui" / "answers.csv"
    path.write_text(text)
    return path


@pytest.fixture
def empty_run(tmp_path, monkeypatch):
    monkeypatch.setattr(download.sys, "platform", "linux")
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "current").write_text("store")
    return tmp_path / "out"


@pytest.mark.parametrize(
    "text",
    [BLANK.replace("1,,,,", "1,not,,,"), BLANK.replace("1,,,,", "1,,,0,"), "kind;answer\n"],
)
def test_a_filled_answers_file_is_not_sampled_over(tmp_path, empty_run, text):
    path = answers(tmp_path / "audit", text)

    with pytest.raises(ValueError, match="answers"):
        run.audit_sample(empty_run, tmp_path / "audit", tmp_path)

    assert path.read_text() == text
    run.audit_sample(empty_run, tmp_path / "audit", tmp_path, overwrite_answers=True)


def test_an_answers_file_nobody_has_filled_is_sampled_over(tmp_path, empty_run):
    answers(tmp_path / "audit", BLANK)

    run.audit_sample(empty_run, tmp_path / "audit", tmp_path)
