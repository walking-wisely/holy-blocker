import argparse

import pytest

from holy_screens.datasets import cli, download, prepare


@pytest.mark.parametrize("name", ["..", "../keep", "raw", "/tmp", "synthetic-photo", ""])
def test_a_name_that_is_no_dataset_removes_nothing(tmp_path, monkeypatch, name):
    monkeypatch.setattr(download.sys, "platform", "linux")
    removed = []
    monkeypatch.setattr(prepare.shutil, "rmtree", lambda path, **_: removed.append(path))

    with pytest.raises(ValueError, match="unknown dataset"):
        prepare.prepare(name, tmp_path / "root")

    assert removed == []


def parser():
    top = argparse.ArgumentParser()
    cli.register(top.add_subparsers(required=True))
    return top


@pytest.mark.parametrize("step", ["download", "prepare"])
def test_the_command_line_takes_known_names_or_none(step):
    assert parser().parse_args(["datasets", step]).datasets == ["rico", "screen2ax", "webui"]
    assert parser().parse_args(["datasets", step, "webui"]).datasets == ["webui"]
    with pytest.raises(SystemExit):
        parser().parse_args(["datasets", step, "webui", ".."])


def test_a_staging_symlink_into_a_repository_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(download.sys, "platform", "linux")
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    raw = tmp_path / "root" / "raw" / "rico"
    raw.mkdir(parents=True)
    (raw / "ui_details.csv").write_text("UI Number,App Package Name\n")
    (raw / "clay_labels.csv").write_text("screen_id,node_id,label\n")
    (tmp_path / "root" / "rico-stage").symlink_to(tmp_path / "repo")

    with pytest.raises(ValueError, match="inside a repository"):
        prepare.prepare("rico", tmp_path / "root")
