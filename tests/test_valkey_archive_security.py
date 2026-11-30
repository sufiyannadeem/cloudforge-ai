import runpy
import tarfile
from pathlib import Path

import pytest

MODULE = runpy.run_path(str(
    Path(__file__).resolve().parents[1]
    / "deploy/release/valkey-core/build_image.py"
))

validate = MODULE["validate_archive_member"]


@pytest.mark.parametrize("name", [
    "../outside",
    "/etc/passwd",
    "usr/../../outside",
    "usr//bin",
    "usr/./bin",
    "usr\\bin",
    "usr/\x00file",
])
def test_unsafe_archive_path(name):
    with pytest.raises(SystemExit):
        validate(tarfile.TarInfo(name))


@pytest.mark.parametrize("kind", [
    tarfile.SYMTYPE,
    tarfile.LNKTYPE,
])
@pytest.mark.parametrize("target", [
    "/etc/passwd",
    "../../../outside",
    "a\\b",
    "",
])
def test_unsafe_link(kind, target):
    member = tarfile.TarInfo("usr/bin/example")
    member.type = kind
    member.linkname = target

    with pytest.raises(SystemExit):
        validate(member)


@pytest.mark.parametrize("kind", [
    tarfile.CHRTYPE,
    tarfile.BLKTYPE,
    tarfile.FIFOTYPE,
])
def test_special_member_denied(kind):
    member = tarfile.TarInfo("unsafe")
    member.type = kind

    with pytest.raises(SystemExit):
        validate(member)


def test_regular_member():
    assert validate(
        tarfile.TarInfo("usr/bin/valkey-server")
    ) == "usr/bin/valkey-server"


def test_relative_internal_symlink():
    member = tarfile.TarInfo("usr/bin/valkey")
    member.type = tarfile.SYMTYPE
    member.linkname = "../lib/valkey"

    assert validate(member) == "usr/bin/valkey"


def test_internal_hardlink():
    member = tarfile.TarInfo("usr/bin/valkey")
    member.type = tarfile.LNKTYPE
    member.linkname = "usr/bin/valkey-server"

    assert validate(member) == "usr/bin/valkey"
