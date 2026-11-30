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


def test_confined_absolute_valid(tmp_path):
    from scripts.secure_paths import confined_absolute

    root = tmp_path / "trusted"
    root.mkdir()
    target = root / "input.json"
    target.write_text("{}")

    assert confined_absolute(target, [root]) == target

    output = root / "output.json"

    assert confined_absolute(
        output, [root], must_exist=False
    ) == output


@pytest.mark.parametrize("case", [
    "outside",
    "traversal",
    "symlink",
    "relative",
    "root",
    "missing_parent",
])
def test_confined_absolute_rejects_unsafe_paths(tmp_path, case):
    from scripts.secure_paths import confined_absolute

    root = tmp_path / "trusted"
    root.mkdir()

    outside = tmp_path / "outside.json"
    outside.write_text("{}")

    (root / "link").symlink_to(outside)

    values = {
        "outside": outside,
        "traversal": str(root) + "/../outside.json",
        "symlink": root / "link",
        "relative": "input.json",
        "root": root,
        "missing_parent": root / "missing" / "output.json"
    }

    with pytest.raises((ValueError, FileNotFoundError)):
        confined_absolute(
            values[case], [root], must_exist=False
        )


@pytest.mark.parametrize("name,allowed", [
    ("tools/kind", True),
    ("../escape", False),
    ("/etc/passwd", False),
    ("tools/../../escape", False),
    ("tools//kind", False),
    ("tools\\kind", False),
    ("tools/./kind", False),
])
def test_argocd_packet_path_validation(name, allowed):
    import runpy

    module = runpy.run_path(
        "deploy/release/argocd/review_inputs.py"
    )

    files = {
        name: {"bytes": 1, "sha256": "a" * 64}
    }

    if allowed:
        module["validate_file_pins"](files)
    else:
        with pytest.raises(ValueError):
            module["validate_file_pins"](files)


@pytest.mark.parametrize("case", [
    "valid",
    "traversal",
    "absolute",
    "external_symlink",
    "internal_symlink",
    "overwrite",
])
def test_valkey_evidence_write(tmp_path, case):
    import runpy

    put = runpy.run_path(
        "deploy/release/valkey-core/fetch_inputs.py"
    )["put"]

    root = tmp_path / "evidence"
    root.mkdir(mode=0o700)

    outside = tmp_path / "outside"
    outside.mkdir()

    put(root, "packages/test.apk", b"verified")

    (root / "escape").symlink_to(outside)
    (root / "alias").symlink_to(root / "packages")

    if case == "valid":
        put(root, "packages/new.apk", b"valid")
        assert (root / "packages/new.apk").read_bytes() == b"valid"
    else:
        names = {
            "traversal": "../outside/file",
            "absolute": str(outside / "file"),
            "external_symlink": "escape/file",
            "internal_symlink": "alias/file",
            "overwrite": "packages/test.apk",
        }

        with pytest.raises((ValueError, OSError, SystemExit)):
            put(root, names[case], b"unsafe")

    assert not list(outside.iterdir())
    assert (root / "packages/test.apk").read_bytes() == b"verified"


def test_evidence_root_symlink_ancestor(tmp_path):
    import runpy

    put = runpy.run_path(
        "deploy/release/valkey-core/fetch_inputs.py"
    )["put"]

    outside = tmp_path / "outside"
    outside.mkdir()

    alias = tmp_path / "alias"
    alias.symlink_to(outside)

    with pytest.raises((ValueError, OSError, SystemExit)):
        put(alias / "new-root", "test.apk", b"unsafe")

    assert not list(outside.iterdir())


@pytest.mark.parametrize("suffix", [
    "-wal", "-shm", "-journal"
])
def test_witness_bootstrap_unsafe_sidecar(tmp_path, suffix):
    import runpy
    import sys

    runtime = Path("services/security-runtime").resolve()
    sys.path.insert(0, str(runtime))

    try:
        module = runpy.run_path(
            str(runtime / "witness_service.py")
        )
    finally:
        sys.path.remove(str(runtime))

    database = tmp_path / "witness.db"
    outside = tmp_path / "protected"
    outside.write_bytes(b"unchanged")

    sidecar = Path(str(database) + suffix)
    sidecar.symlink_to(outside)

    with pytest.raises(ValueError, match="Unsafe database sidecar"):
        module["Store"].bootstrap(database)

    assert not database.exists()
    assert sidecar.is_symlink()
    assert outside.read_bytes() == b"unchanged"
