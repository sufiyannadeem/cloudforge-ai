import os
import runpy
from pathlib import Path

import pytest

SECURE = runpy.run_path(
    str(Path(__file__).resolve().parents[1]
        / "scripts/secure_paths.py")
)

confined_path = SECURE["confined_path"]
confined_file = SECURE["confined_file"]
private_directory = SECURE["private_directory"]


@pytest.mark.parametrize("value", [
    "", ".", "..", "../outside", "/etc/passwd",
    "a/../../outside", "a//b", "a/./b",
    "a\\b", "C:/outside", "a\x00b",
    "a\nb",
])
def test_unsafe_relative_paths(tmp_path, value):
    with pytest.raises(ValueError):
        confined_path(tmp_path, value)


def test_regular_file(tmp_path):
    target = tmp_path / "file"
    target.write_text("verified")
    assert confined_file(tmp_path, "file") == target


def test_nested_file(tmp_path):
    (tmp_path / "nested").mkdir()
    target = tmp_path / "nested/file"
    target.write_text("verified")
    assert confined_file(tmp_path, "nested/file") == target


@pytest.mark.parametrize("internal", [True, False])
def test_symlink_denied(tmp_path, internal):
    root = tmp_path / "root"
    root.mkdir()
    target = root / "target" if internal else tmp_path / "target"
    target.write_text("data")
    (root / "link").symlink_to(target)

    with pytest.raises(ValueError):
        confined_file(root, "link")


def test_symlink_parent_denied(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "real")

    with pytest.raises(ValueError):
        confined_path(
            tmp_path, "alias/new", must_exist=False
        )


def test_symlink_root_denied(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "alias").symlink_to(tmp_path / "real")

    with pytest.raises(ValueError):
        confined_path(
            tmp_path / "alias", "new", must_exist=False
        )


def test_missing_input(tmp_path):
    with pytest.raises(FileNotFoundError):
        confined_file(tmp_path, "missing")


def test_new_output(tmp_path):
    assert confined_path(
        tmp_path, "new", must_exist=False
    ) == tmp_path / "new"


def test_special_file_denied(tmp_path):
    os.mkfifo(tmp_path / "fifo")

    with pytest.raises(ValueError):
        confined_path(tmp_path, "fifo")


def test_private_directory(tmp_path):
    tmp_path.chmod(0o700)
    assert private_directory(tmp_path) == tmp_path

    tmp_path.chmod(0o755)
    with pytest.raises(ValueError):
        private_directory(tmp_path)
