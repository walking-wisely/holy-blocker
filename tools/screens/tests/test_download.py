import hashlib
import io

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


class Response(io.BytesIO):
    def __init__(self, body, url="https://example.test/file", status=200):
        super().__init__(body)
        self.url, self.status = url, status

    def close(self):
        """Stays open, so that a test can see how much was read."""


def pinned(body):
    digest = hashlib.sha256(body).hexdigest()
    return download.File("set", "file", "https://example.test/file", len(body), digest)


def served(monkeypatch, *responses):
    waiting = iter(responses)
    monkeypatch.setattr(download.urllib.request, "urlopen", lambda *_, **__: next(waiting))


def test_a_download_is_kept_and_resumed_when_it_matches_the_pin(tmp_path, monkeypatch):
    served(monkeypatch, Response(b"abc"), Response(b"def", status=206))

    path = download.fetch(pinned(b"abcdef"), tmp_path)

    assert path.read_bytes() == b"abcdef"


def test_a_body_past_the_pinned_size_is_cut_off_and_dropped(tmp_path, monkeypatch):
    body = Response(b"x" * (5 << 20))
    served(monkeypatch, body)

    with pytest.raises(ValueError, match="more than"):
        download.fetch(pinned(b"abcdef"), tmp_path)

    assert body.tell() <= 1 << 20
    assert list((tmp_path / "raw" / "set").iterdir()) == []


def test_a_download_redirected_off_https_is_not_written(tmp_path, monkeypatch):
    served(monkeypatch, Response(b"abcdef", url="http://example.test/file"))

    with pytest.raises(ValueError, match="https"):
        download.fetch(pinned(b"abcdef"), tmp_path)

    assert list((tmp_path / "raw" / "set").iterdir()) == []


def test_a_symlink_below_the_root_into_a_repository_is_refused(repo, tmp_path):
    (tmp_path / "root").mkdir()
    (tmp_path / "root" / "raw").symlink_to(repo / "sub")
    file = download.File("webui", "a.bin", "https://invalid.invalid/a", 1, "0" * 64)

    with pytest.raises(ValueError, match="inside a repository"):
        download.fetch(file, tmp_path / "root")

    assert list((repo / "sub").iterdir()) == []
