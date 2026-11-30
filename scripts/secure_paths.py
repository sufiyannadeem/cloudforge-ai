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
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("Regular file required")
    if info.st_nlink != 1:
        raise ValueError("Hardlinked file denied")
    return path


def private_directory(value):
    path = operator_path(value, must_exist=True)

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


def operator_path(value, *, must_exist=False):
    """CLI/operator file boundary; never turn a data-file path into a new root.

    Inputs/outputs stay in this checkout, the invocation workspace, the dedicated
    evidence store, or an owner-only temporary staging tree. No wildcard home or
    filesystem root is trusted. Components are checked without following links.
    """
    import tempfile

    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or raw.startswith("-"):
        raise ValueError("Explicit operator path required")
    absolute = Path(os.path.abspath(raw))
    relative_parts(raw[1:] if raw.startswith("/") else raw)
    roots = [Path(__file__).resolve().parents[1], Path.cwd(),
             Path.home() / ".cloudforge-rotation",
             Path.home() / ".local/share/cloudforge-batch-11-9-evidence"]
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("RUNNER_TEMP"):
        roots.append(Path(os.environ["RUNNER_TEMP"]))
    temp = Path(tempfile.gettempdir()).resolve()
    if absolute.is_relative_to(temp):
        parts = absolute.relative_to(temp).parts
        if len(parts) >= 2:
            staging = temp / parts[0]
            try:
                info = staging.lstat()
            except FileNotFoundError:
                pass
            else:
                if (stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
                        and not info.st_mode & 0o077):
                    roots.append(staging)
    for root in roots:
        if root in (Path("/"), Path.home(), temp) or not root.is_absolute():
            continue
        if absolute == root:
            if root.resolve(strict=True) != root:
                raise ValueError("Symlinked operator root denied")
            return root
        if absolute.is_relative_to(root):
            result = confined_path(root, absolute.relative_to(root).as_posix(),
                                   must_exist=must_exist)
            if result.exists() and result.is_file() and result.stat().st_nlink != 1:
                raise ValueError("Hardlinked operator file denied")
            return result
    raise ValueError("Path outside approved operator workspace")


def read_operator_bytes(value, *, must_exist=True):
    """Read a CLI/operator file: validated by operator_path, then opened without following
    links and checked as a single-link regular file at the descriptor (no check/use gap)."""
    path = operator_path(value, must_exist=must_exist)
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Regular operator file required")
        return stream.read()


def write_operator_bytes(value, data):
    """Write a CLI/operator output: validated by operator_path; never follows a link and
    refuses to write through a hardlinked or non-regular existing target."""
    path = operator_path(value, must_exist=False)
    if path.is_symlink():
        raise ValueError("Symlink denied")
    flags = (os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW
             | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Regular operator output required")
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError("Unsafe operator output ownership or permissions")
        stream.truncate(0)
        stream.write(data)
    return path
