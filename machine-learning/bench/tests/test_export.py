import json

import pytest

from nsfwbench.config import FILES, REVISION
from nsfwbench.export import TOLERANCE, ExportFailed, check_parity, write_artifact

CONVERTED = {"status": "converted", "parity": {"max_abs_prob_diff": TOLERANCE / 2}}


def test_a_conversion_within_tolerance_passes():
    check_parity(CONVERTED)


@pytest.mark.parametrize(
    "record",
    [
        {"status": "failed", "error": "boom"},
        {"status": "converted", "parity": {"max_abs_prob_diff": TOLERANCE * 2}},
        {"status": "converted", "parity": {"max_abs_prob_diff": float("nan")}},
    ],
)
def test_a_bad_conversion_is_refused(record):
    with pytest.raises(ExportFailed):
        check_parity(record)


def package(root):
    (root / "Data").mkdir(parents=True)
    (root / "Data" / "weights.bin").write_bytes(b"w")
    return root


def test_the_artifact_holds_the_model_its_provenance_and_both_notices(tmp_path):
    out = tmp_path / "out"

    write_artifact(out, package(tmp_path / "converted.mlpackage"), CONVERTED)

    assert (out / "model.mlpackage" / "Data" / "weights.bin").read_bytes() == b"w"
    described = json.loads((out / "model.json").read_text())
    assert described["revision"] == REVISION
    assert described["input"] == "image"
    assert described["files"] == FILES
    assert "Freepik Company S.L." in (out / "LICENSE-Freepik.txt").read_text()
    assert "BAAI-Vision" in (out / "LICENSE-EVA.txt").read_text()


def test_an_older_artifact_is_replaced(tmp_path):
    out = tmp_path / "out"
    (out / "model.mlpackage").mkdir(parents=True)
    (out / "model.mlpackage" / "stale").write_text("old")

    write_artifact(out, package(tmp_path / "converted.mlpackage"), CONVERTED)

    assert not (out / "model.mlpackage" / "stale").exists()


def test_a_refused_conversion_leaves_the_artifact_alone(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    (out / "model.json").write_text("kept")

    with pytest.raises(ExportFailed):
        write_artifact(out, package(tmp_path / "converted.mlpackage"), {"status": "failed", "error": "x"})

    assert (out / "model.json").read_text() == "kept"
