import hashlib

import pytest

from nsfwbench.hashing import HashMismatch, sha256_file, sha256_tree, verify_files


def test_verify_accepts_matching_files(tmp_path):
    (tmp_path / "a").write_bytes(b"weights")
    digest = hashlib.sha256(b"weights").hexdigest()
    assert verify_files(tmp_path, {"a": digest}) == {"a": digest}


def test_verify_rejects_changed_file(tmp_path):
    (tmp_path / "a").write_bytes(b"tampered")
    with pytest.raises(HashMismatch, match="a"):
        verify_files(tmp_path, {"a": hashlib.sha256(b"weights").hexdigest()})


def test_verify_rejects_missing_file(tmp_path):
    with pytest.raises(HashMismatch, match="missing"):
        verify_files(tmp_path, {"a": "0" * 64})


def test_verify_rejects_empty_pin_set(tmp_path):
    with pytest.raises(ValueError):
        verify_files(tmp_path, {})


def test_tree_hash_depends_on_names_and_bytes(tmp_path):
    (tmp_path / "x").write_bytes(b"1")
    first = sha256_tree(tmp_path)
    (tmp_path / "x").rename(tmp_path / "y")
    renamed = sha256_tree(tmp_path)
    (tmp_path / "y").write_bytes(b"2")
    assert len({first, renamed, sha256_tree(tmp_path)}) == 3
    assert sha256_file(tmp_path / "y") == hashlib.sha256(b"2").hexdigest()
