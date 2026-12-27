import pytest

from holy_screens.datasets import download


@pytest.fixture(autouse=True)
def no_backup_tool(monkeypatch):
    monkeypatch.setattr(download.sys, "platform", "linux")


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "repo" / ".git").mkdir(parents=True)
    (tmp_path / "repo" / "sub").mkdir()
    return tmp_path / "repo"


def test_a_relative_path_into_a_repository_is_refused(repo, monkeypatch):
    monkeypatch.chdir(repo / "sub")

    with pytest.raises(ValueError, match="inside a repository"):
        download.private_dir(download.Path("out"))

    assert not (repo / "sub" / "out").exists()


def test_a_symlink_into_a_repository_is_refused(repo, tmp_path):
    (tmp_path / "link").symlink_to(repo / "sub")

    with pytest.raises(ValueError, match="inside a repository"):
        download.private_dir(tmp_path / "link" / "out")

    assert not (repo / "sub" / "out").exists()
