import pytest

from holy_screens.datasets import download, run


def test_only_shards_with_an_unfinished_screen_are_run_and_every_dataset_advances():
    ids = {"a": [f"{n:04}" for n in range(1200)], "b": ["x", "y"]}
    done = {"a": set(ids["a"][0::3]), "b": set()}

    tasks = run.pending(ids, done, chunk=500)

    assert tasks == [("b", 0, 1), ("a", 1, 3), ("a", 2, 3)]


def test_saved_chunks_are_read_back_as_one_and_a_half_written_one_is_not(tmp_path):
    run.save(tmp_path / "0.json", {"s1": 1})
    run.save(tmp_path / "1.json", {"s2": 2})
    (tmp_path / "2.json.part").write_text('{"s3":')

    assert run.saved(tmp_path) == {"s1": 1, "s2": 2}


def test_a_record_directory_that_links_into_a_repository_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(download.sys, "platform", "linux")
    binary = tmp_path / "finder"
    binary.write_bytes(b"x")
    monkeypatch.setattr(run, "build_finder", lambda: binary)
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "root" / "webui").mkdir(parents=True)
    (tmp_path / "root" / "webui" / "manifest.json").write_text('{"screens": []}')
    (tmp_path / "out").mkdir()
    (run.store_of(tmp_path / "out", binary) / "webui").symlink_to(tmp_path / "repo")

    with pytest.raises(ValueError, match="inside a repository"):
        run.run(tmp_path / "out", jobs=1, root=tmp_path / "root")
