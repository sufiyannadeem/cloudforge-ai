import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "services/security-runtime"))

from witness_service import Store, protected_database


def test_private_bootstrap(tmp_path):
    path = tmp_path / "witness.db"
    Store.bootstrap(path)
    assert path.stat().st_mode & 0o777 == 0o600
    assert Store(path, {"controller.test"}).read() == (0, "0" * 64)


def test_bootstrap_never_overwrites(tmp_path):
    path = tmp_path / "witness.db"
    Store.bootstrap(path)
    with pytest.raises(FileExistsError):
        Store.bootstrap(path)


def test_symlink_denied(tmp_path):
    target = tmp_path / "target"
    target.write_text("preserve")
    alias = tmp_path / "alias"
    alias.symlink_to(target)

    with pytest.raises(ValueError):
        protected_database(alias)

    with pytest.raises(FileExistsError):
        Store.bootstrap(alias)

    assert target.read_text() == "preserve"


def test_unsafe_permissions(tmp_path):
    path = tmp_path / "witness.db"
    Store.bootstrap(path)
    path.chmod(0o644)

    with pytest.raises(ValueError):
        Store(path, {"controller.test"})


def test_unsafe_parent(tmp_path):
    tmp_path.chmod(0o777)

    with pytest.raises(ValueError):
        Store.bootstrap(tmp_path / "witness.db")


def test_hardlink_denied(tmp_path):
    path = tmp_path / "witness.db"
    Store.bootstrap(path)
    (tmp_path / "alias").hardlink_to(path)

    with pytest.raises(ValueError):
        protected_database(path)


@pytest.mark.parametrize("suffix", [
    "-wal", "-shm", "-journal"
])
def test_symlink_sidecar_denied(tmp_path, suffix):
    path = tmp_path / "witness.db"
    path.touch(mode=0o600)
    target = tmp_path / "target"
    target.write_text("preserve")
    Path(str(path) + suffix).symlink_to(target)

    with pytest.raises(ValueError, match="Unsafe database sidecar"):
        Store(path, {"controller.test"})

    assert target.read_text() == "preserve"


def test_relative_path_denied():
    with pytest.raises(ValueError):
        protected_database("witness.db")


def test_monotonic_cas_preserved(tmp_path):
    path = tmp_path / "witness.db"
    Store.bootstrap(path)
    store = Store(path, {"controller.test"})

    assert store.compare_and_swap(
        (0, "0" * 64), (1, "a" * 64)
    ) == (1, "a" * 64)

    with pytest.raises(ValueError):
        store.compare_and_swap(
            (0, "0" * 64), (1, "b" * 64)
        )
