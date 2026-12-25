import json

import pytest

from nsfwbench.cache import StaleModel, load_converted, record_converted


def make(tmp_path):
    package = tmp_path / "v.mlpackage"
    package.mkdir()
    (package / "weights").write_bytes(b"1")
    record_converted(tmp_path, "v", {"revision": "r1", "status": "converted"})


def test_round_trip(tmp_path):
    make(tmp_path)
    record, package = load_converted(tmp_path, "v", "r1")
    assert record["status"] == "converted" and package.name == "v.mlpackage"


def test_refuses_other_revision(tmp_path):
    make(tmp_path)
    with pytest.raises(StaleModel, match="revision"):
        load_converted(tmp_path, "v", "r2")


def test_refuses_modified_package(tmp_path):
    make(tmp_path)
    (tmp_path / "v.mlpackage" / "weights").write_bytes(b"2")
    with pytest.raises(StaleModel, match="changed"):
        load_converted(tmp_path, "v", "r1")


def test_refuses_unconverted_variant(tmp_path):
    with pytest.raises(StaleModel, match="convert"):
        load_converted(tmp_path, "v", "r1")


def test_failed_conversion_has_no_package(tmp_path):
    record_converted(tmp_path, "v", {"revision": "r1", "status": "failed"})
    record, package = load_converted(tmp_path, "v", "r1")
    assert package is None and record["status"] == "failed"
