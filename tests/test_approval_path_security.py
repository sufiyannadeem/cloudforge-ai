import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/security-runtime"))

from approval_service import protected_input


def test_regular_input(tmp_path):
    root = tmp_path / "controller"
    root.mkdir()
    path = root / "config.json"
    path.write_text("{}")
    assert protected_input(path, (root,)) == path


def test_projected_volume(tmp_path):
    root = tmp_path / "controller"
    root.mkdir()
    generation = root / "..generation"
    generation.mkdir()
    path = generation / "config.json"
    path.write_text("{}")

    (root / "..data").symlink_to(
        generation.name, target_is_directory=True
    )
    (root / "config.json").symlink_to("..data/config.json")

    assert protected_input(
        root / "config.json", (root,)
    ) == path


def test_external_symlink_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("private")
    alias = root / "config.json"
    alias.symlink_to(outside)

    with pytest.raises(ValueError):
        protected_input(alias, (root,))


def test_external_path_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir()
    outside = tmp_path / "outside"
    outside.write_text("private")

    with pytest.raises(ValueError):
        protected_input(outside, (root,))


def test_parent_traversal_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir()

    with pytest.raises(ValueError):
        protected_input(root / "../outside", (root,))


def test_relative_path_denied(tmp_path):
    with pytest.raises(ValueError):
        protected_input("config.json", (tmp_path,))


def test_directory_not_accepted_as_file(tmp_path):
    with pytest.raises(ValueError):
        protected_input(tmp_path, (tmp_path,))


def test_authorized_directory(tmp_path):
    assert protected_input(
        tmp_path, (tmp_path,), directory=True
    ) == tmp_path
