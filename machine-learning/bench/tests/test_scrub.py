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
