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


def archive_tree_member(name, kind, link=""):
    import tarfile
    item = tarfile.TarInfo(name)
    item.type = kind
    item.linkname = link
    return item, b""


def test_archive_tree_valid():
    import runpy
    import tarfile

    validate = runpy.run_path(
        "deploy/release/valkey-core/build_image.py"
    )["validate_archive_tree"]

    validate({
        "usr": archive_tree_member("usr", tarfile.DIRTYPE),
        "usr/bin": archive_tree_member("usr/bin", tarfile.DIRTYPE),
        "usr/bin/valkey": archive_tree_member(
            "usr/bin/valkey", tarfile.REGTYPE
        )
    })


@pytest.mark.parametrize("case", [
    "symlink_ancestor",
    "regular_ancestor",
    "missing_hardlink",
    "symlink_hardlink",
])
def test_archive_tree_rejects_unsafe_entries(case):
    import runpy
    import tarfile

    validate = runpy.run_path(
        "deploy/release/valkey-core/build_image.py"
    )["validate_archive_tree"]

    member = archive_tree_member

    cases = {
        "symlink_ancestor": {
            "usr": member("usr", tarfile.SYMTYPE, "other"),
            "usr/file": member("usr/file", tarfile.REGTYPE)
        },
        "regular_ancestor": {
            "usr": member("usr", tarfile.REGTYPE),
            "usr/file": member("usr/file", tarfile.REGTYPE)
        },
        "missing_hardlink": {
            "file": member("file", tarfile.LNKTYPE, "missing")
        },
        "symlink_hardlink": {
            "file": member("file", tarfile.LNKTYPE, "target"),
            "target": member("target", tarfile.SYMTYPE, "other")
        }
    }

    with pytest.raises(SystemExit):
        validate(cases[case])
