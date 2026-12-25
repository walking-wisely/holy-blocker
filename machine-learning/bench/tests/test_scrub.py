import json

from nsfwbench.scrub import Scrubber


def make():
    return Scrubber(
        paths={"/Users/jdoe/code/repo": "<repo>", "/Users/jdoe": "~"},
        names={"jdoe": "<user>", "Jdoes-MacBook": "<host>"},
    )


def test_longest_path_wins():
    assert make()("/Users/jdoe/code/repo/x.py") == "<repo>/x.py"
    assert make()("/Users/jdoe/other") == "~/other"


def test_other_users_home_and_temp_dirs_are_removed():
    s = make()
    assert s("/Users/someone/lib/a.py") == "~/lib/a.py"
    assert s("at /private/var/folders/ab/cd12/T/model.mlmodelc") == "at <tmp>/model.mlmodelc"
    assert s("/var/folders/ab/cd12/T/x") == "<tmp>/x"


def test_user_and_host_names_in_free_text():
    assert make()("run by jdoe on Jdoes-MacBook.local") == "run by <user> on <host>.local"
    assert make()("jdoes") == "jdoes"


def test_scrubs_nested_structures_and_keys():
    out = make()({"/Users/jdoe/a": ["jdoe", 1, None, {"p": "/Users/jdoe/code/repo"}]})
    assert "jdoe" not in json.dumps(out)
    assert out["~/a"][3]["p"] == "<repo>"


def test_volume_names_and_private_tmp_paths_are_removed():
    s = make()
    assert s("/Volumes/Jane Backup/cache/x.bin") == "<volume>/cache/x.bin"
    assert s("/Volumes/Jane Backup") == "<volume>"
    assert s('open "/private/tmp/claude-501/s/1/run"') == 'open "<tmp>"'
    assert s("--results-dir=/tmp/jane/out") == "--results-dir=<tmp>"
    assert s("machine-learning/tmp/x") == "machine-learning/tmp/x"


def test_home_names_with_spaces():
    s = make()
    assert s('File "/Users/Jane Q Doe/lib/a.py"') == 'File "~/lib/a.py"'
    assert s("/Users/Jane Q Doe") == "~"
    assert s(["--cache-dir", "/Users/Jane Doe"]) == ["--cache-dir", "~"]
