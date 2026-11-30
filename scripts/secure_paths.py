"""Filesystem boundary validation for trusted, non-concurrent workspaces."""

import os
import stat
from pathlib import Path


def relative_parts(value):
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw:
        raise ValueError("Nonempty relative path required")

    if "\\" in raw or any(ord(c) < 32 for c in raw):
        raise ValueError("Unsafe path characters")

    parts = raw.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Unsafe relative path")

    if any(":" in part for part in parts):
        raise ValueError("Unsafe path component")

    return tuple(parts)


def confined_path(root, value, *, must_exist=True):
    parts = relative_parts(value)
    base = Path(root).absolute()

    if base.resolve(strict=True) != base:
        raise ValueError("Symlinked root denied")

    if not base.is_dir():
        raise ValueError("Directory root required")

    current = base

    for index, part in enumerate(parts):
        current = current / part

        try:
            mode = current.lstat().st_mode
        except FileNotFoundError:
            if must_exist or index != len(parts) - 1:
                raise
            continue

        if stat.S_ISLNK(mode):
            raise ValueError("Symlink denied")

        if index < len(parts) - 1:
            if not stat.S_ISDIR(mode):
                raise ValueError("Directory component required")
        elif not (
            stat.S_ISREG(mode) or stat.S_ISDIR(mode)
        ):
            raise ValueError("Special filesystem object denied")

    if not current.resolve().is_relative_to(base):
        raise ValueError("Path escapes trusted root")

    return current


def confined_file(root, value):
    path = confined_path(root, value)
    if not path.is_file():
        raise ValueError("Regular file required")
    return path


def private_directory(value):
    path = Path(value)

    if not path.is_absolute():
        raise ValueError("Absolute private directory required")

    if path.resolve(strict=True) != path:
        raise ValueError("Symlinked directory denied")

    info = path.stat()

    if not stat.S_ISDIR(info.st_mode):
        raise ValueError("Directory required")

    if info.st_uid != os.getuid():
        raise ValueError("Unexpected directory owner")

    if info.st_mode & 0o077:
        raise ValueError("Private directory permissions required")

    return path


def confined_absolute(value, roots, *, must_exist=True):
    """Validate a path against independently trusted directory roots."""
    raw = os.fspath(value)

    if not isinstance(raw, str) or not raw.startswith("/"):
        raise ValueError("Absolute path required")

    relative_parts(raw[1:])
    path = Path(raw)

    for root in roots:
        base = Path(root)

        if not base.is_absolute() or base == Path("/"):
            raise ValueError("Explicit trusted directory required")

        if path == base or not path.is_relative_to(base):
            continue

        relative = path.relative_to(base).as_posix()

        return confined_path(
            base, relative, must_exist=must_exist
        )

    raise ValueError("Path outside trusted directories")
