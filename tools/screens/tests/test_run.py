from holy_screens.datasets import run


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
