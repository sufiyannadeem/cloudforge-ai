import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/security-runtime"))

from approval_service import protected_input


def test_regular_input(tmp_path):
    root = tmp_path / "controller"
    root.mkdir(mode=0o700)
    path = root / "config.json"
    path.write_text("{}")
    path.chmod(0o600)
    assert protected_input(path, (root,)) == path


def test_projected_volume(tmp_path):
    root = tmp_path / "controller"
    root.mkdir(mode=0o700)
    generation = root / "..generation"
    generation.mkdir(mode=0o700)
    path = generation / "config.json"
    path.write_text("{}")
    path.chmod(0o600)

    (root / "..data").symlink_to(
        generation.name, target_is_directory=True
    )
    (root / "config.json").symlink_to("..data/config.json")

    assert protected_input(
        root / "config.json", (root,)
    ) == path


def test_external_symlink_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.write_text("private")
    alias = root / "config.json"
    alias.symlink_to(outside)

    with pytest.raises(ValueError):
        protected_input(alias, (root,))


def test_external_path_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir(mode=0o700)
    outside = tmp_path / "outside"
    outside.write_text("private")

    with pytest.raises(ValueError):
        protected_input(outside, (root,))


def test_parent_traversal_denied(tmp_path):
    root = tmp_path / "controller"
    root.mkdir(mode=0o700)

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


@pytest.mark.parametrize("kind", [
    "hardlink",
    "writable-file",
    "writable-root",
    "symlinked-root",
    "missing",
])
def test_unsafe_protected_input_uniform_denial(tmp_path, kind):
    import os

    root = tmp_path / "controller"
    root.mkdir(mode=0o700)

    original = root / "original.json"
    original.write_text("{}")
    original.chmod(0o600)

    target = original

    if kind == "hardlink":
        target = root / "linked.json"
        os.link(original, target)
    elif kind == "writable-file":
        original.chmod(0o666)
    elif kind == "writable-root":
        root.chmod(0o777)
    elif kind == "symlinked-root":
        alias = tmp_path / "alias"
        alias.symlink_to(root, target_is_directory=True)
        root = alias
        target = alias / original.name
    elif kind == "missing":
        target = root / "missing.json"

    with pytest.raises(ValueError) as exc:
        protected_input(target, (root,))

    assert str(exc.value) == (
        "Input outside protected filesystem boundary"
    )
    assert original.read_text() == "{}"
