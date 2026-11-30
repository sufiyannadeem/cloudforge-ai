"""Batch 94.49 security regression tests."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(
    0, str(Path(__file__).resolve().parents[1] / "scripts")
)
import secure_paths as sp


def test_private_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "output.json"
    sp.write_operator_bytes(target, b"safe")
    assert target.read_bytes() == b"safe"
    assert target.stat().st_mode & 0o077 == 0


def test_hardlink_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    original = tmp_path / "original"
    original.write_bytes(b"protected")
    target = tmp_path / "output"
    os.link(original, target)

    with pytest.raises((ValueError, OSError)):
        sp.write_operator_bytes(target, b"overwrite")

    assert original.read_bytes() == b"protected"


def test_symlink_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    original = tmp_path / "original"
    original.write_bytes(b"protected")
    target = tmp_path / "output"
    target.symlink_to(original)

    with pytest.raises((ValueError, OSError)):
        sp.write_operator_bytes(target, b"overwrite")

    assert original.read_bytes() == b"protected"


def test_hardlink_swap_before_open(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    original = tmp_path / "original"
    original.write_bytes(b"protected")
    target = tmp_path / "output"
    target.write_bytes(b"initial")
    real_open = os.open

    def swapped_open(path, flags, *args, **kwargs):
        if Path(path) == target:
            target.unlink()
            os.link(original, target)
        return real_open(path, flags, *args, **kwargs)

    monkeypatch.setattr(sp.os, "open", swapped_open)

    with pytest.raises(ValueError):
        sp.write_operator_bytes(target, b"overwrite")

    assert original.read_bytes() == b"protected"


def test_writable_output_rejected(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / "output"
    target.write_bytes(b"protected")
    target.chmod(0o666)

    with pytest.raises(ValueError):
        sp.write_operator_bytes(target, b"overwrite")

    assert target.read_bytes() == b"protected"


@pytest.fixture
def runtime_loader():
    import runpy
    path = (
        Path(__file__).resolve().parents[1]
        / "services/security-runtime/connect_proxy.py"
    )
    return runpy.run_path(str(path))["load_config"]


def test_runtime_projected_secret(tmp_path, runtime_loader):
    root = tmp_path / "runtime"
    root.mkdir()
    generation = root / "..generation"
    generation.mkdir()
    config = generation / "config.json"
    config.write_text('{"enabled": true}')
    config.chmod(0o644)
    generation.chmod(0o755)
    root.chmod(0o755)
    (root / "..data").symlink_to(
        generation.name, target_is_directory=True
    )
    alias = root / "config.json"
    alias.symlink_to("..data/config.json")
    assert runtime_loader(alias, root=root) == {"enabled": True}


def test_runtime_external_symlink(tmp_path, runtime_loader):
    root = tmp_path / "runtime"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    alias = root / "config.json"
    alias.symlink_to(outside)
    with pytest.raises(ValueError):
        runtime_loader(alias, root=root)


def test_runtime_external_path(tmp_path, runtime_loader):
    root = tmp_path / "runtime"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    with pytest.raises(ValueError):
        runtime_loader(outside, root=root)


def test_runtime_writable_config(tmp_path, runtime_loader):
    config = tmp_path / "config.json"
    config.write_text("{}")
    config.chmod(0o666)
    with pytest.raises(ValueError):
        runtime_loader(config, root=tmp_path)


@pytest.fixture
def witness_boundary(monkeypatch):
    import runpy
    runtime = (
        Path(__file__).resolve().parents[1]
        / "services/security-runtime"
    )
    monkeypatch.syspath_prepend(str(runtime))
    return runpy.run_path(
        str(runtime / "witness_service.py")
    )["confined_database"]


def test_witness_authorized_storage(tmp_path, witness_boundary):
    tmp_path.chmod(0o700)
    path = tmp_path / "witness.db"
    assert witness_boundary(path, tmp_path) == path


def test_witness_external_storage(tmp_path, witness_boundary):
    root = tmp_path / "storage"
    root.mkdir(mode=0o700)
    with pytest.raises(ValueError):
        witness_boundary(tmp_path / "outside.db", root)


def test_witness_symlinked_root(tmp_path, witness_boundary):
    root = tmp_path / "storage"
    root.mkdir(mode=0o700)
    alias = tmp_path / "alias"
    alias.symlink_to(root, target_is_directory=True)
    with pytest.raises(ValueError):
        witness_boundary(alias / "witness.db", alias)


def test_witness_writable_storage(tmp_path, witness_boundary):
    tmp_path.chmod(0o777)
    with pytest.raises(ValueError):
        witness_boundary(tmp_path / "witness.db", tmp_path)


def test_offline_ca_material_permissions(tmp_path, monkeypatch):
    import runpy
    import stat
    from pathlib import Path

    script = Path("scripts/generate-offline-ca.py").resolve()
    monkeypatch.chdir(tmp_path)
    write = runpy.run_path(str(script))["write_new_material"]

    target = tmp_path / "private.key"
    write(target, b"synthetic-test-material", 0o400)

    assert target.read_bytes() == b"synthetic-test-material"
    assert stat.S_IMODE(target.stat().st_mode) == 0o400


def test_offline_ca_material_cannot_overwrite(tmp_path, monkeypatch):
    import runpy
    import pytest
    from pathlib import Path

    script = Path("scripts/generate-offline-ca.py").resolve()
    monkeypatch.chdir(tmp_path)
    write = runpy.run_path(str(script))["write_new_material"]

    target = tmp_path / "existing.key"
    target.write_bytes(b"original")

    with pytest.raises((ValueError, OSError)):
        write(target, b"replacement", 0o400)

    assert target.read_bytes() == b"original"


def test_offline_ca_material_rejects_links(tmp_path, monkeypatch):
    import os
    import runpy
    import pytest
    from pathlib import Path

    script = Path("scripts/generate-offline-ca.py").resolve()
    monkeypatch.chdir(tmp_path)
    write = runpy.run_path(str(script))["write_new_material"]

    original = tmp_path / "original.key"
    original.write_bytes(b"original")

    symlink = tmp_path / "symlink.key"
    symlink.symlink_to(original)

    hardlink = tmp_path / "hardlink.key"
    os.link(original, hardlink)

    for target in (symlink, hardlink):
        with pytest.raises((ValueError, OSError)):
            write(target, b"replacement", 0o400)

    assert original.read_bytes() == b"original"


@pytest.fixture
def staging_writer(tmp_path, monkeypatch):
    import runpy

    script = Path(
        "scripts/ci/prepare-input-staging.py"
    ).resolve()
    monkeypatch.chdir(tmp_path)
    return runpy.run_path(str(script))["write"]


def test_staging_private_output(tmp_path, staging_writer):
    import hashlib

    target = tmp_path / "receipt.json"
    digest = staging_writer(target, {"fixture": True})

    assert target.stat().st_mode & 0o777 == 0o600
    assert digest == hashlib.sha256(
        target.read_bytes()
    ).hexdigest()


@pytest.mark.parametrize("kind", [
    "existing", "symlink", "hardlink", "traversal"
])
def test_staging_overwrite_denied(
    tmp_path, staging_writer, kind
):
    original = tmp_path / "original.json"
    original.write_bytes(b"protected")

    target = tmp_path / "receipt.json"

    if kind == "existing":
        target = original
    elif kind == "symlink":
        target.symlink_to(original)
    elif kind == "hardlink":
        os.link(original, target)
    else:
        target = tmp_path / ".." / "receipt.json"

    with pytest.raises((ValueError, OSError)):
        staging_writer(target, {"fixture": True})

    assert original.read_bytes() == b"protected"
