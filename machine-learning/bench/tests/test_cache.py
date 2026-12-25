import pytest

from nsfwbench.cache import StaleModel, load_converted, record_converted


ENV = {"source_sha256": "s1", "packages": {"numpy": "2.3.5"}, "python": "3.13.15", "macos_build": "B1", "seed": 0}
CHANGED = [
    ("source_sha256", "s2"),
    ("packages", {"numpy": "2.5.5"}),
    ("python", "3.13.0"),
    ("macos_build", "B2"),
    ("seed", 7),
]


def make(tmp_path, status="converted"):
    package = tmp_path / "v.mlpackage"
    package.mkdir()
    (package / "weights").write_bytes(b"1")
    record_converted(tmp_path, "v", {"revision": "r1", "status": status, "environment": ENV})


def test_round_trip(tmp_path):
    make(tmp_path)
    record, package = load_converted(tmp_path, "v", "r1", ENV)
    assert record["status"] == "converted" and package.name == "v.mlpackage"


def test_refuses_other_revision(tmp_path):
    make(tmp_path)
    with pytest.raises(StaleModel, match="revision"):
        load_converted(tmp_path, "v", "r2", ENV)


def test_refuses_modified_package(tmp_path):
    make(tmp_path)
    (tmp_path / "v.mlpackage" / "weights").write_bytes(b"2")
    with pytest.raises(StaleModel, match="changed"):
        load_converted(tmp_path, "v", "r1", ENV)


def test_refuses_unconverted_variant(tmp_path):
    with pytest.raises(StaleModel, match="convert"):
        load_converted(tmp_path, "v", "r1", ENV)


def test_failed_conversion_has_no_package(tmp_path):
    record_converted(tmp_path, "v", {"revision": "r1", "status": "failed", "environment": ENV})
    record, package = load_converted(tmp_path, "v", "r1", ENV)
    assert package is None and record["status"] == "failed"


@pytest.mark.parametrize("status", ["converted", "failed"])
@pytest.mark.parametrize("key, value", CHANGED)
def test_refuses_record_from_another_environment(tmp_path, status, key, value):
    make(tmp_path, status)
    with pytest.raises(StaleModel, match=key):
        load_converted(tmp_path, "v", "r1", {**ENV, key: value})


def test_refuses_record_without_environment(tmp_path):
    record_converted(tmp_path, "v", {"revision": "r1", "status": "failed"})
    with pytest.raises(StaleModel, match="environment"):
        load_converted(tmp_path, "v", "r1", ENV)
