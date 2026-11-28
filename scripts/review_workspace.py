"""Read review inputs through bounded, no-follow descriptors in a private workspace."""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import tempfile

MAX_JSON_BYTES = 8 * 1024 * 1024


def checked_path(value, *, extra_roots=()):
    """Confine review I/O to the workspace or a caller-owned private staging tree."""
    path = Path(os.path.abspath(value))
    resolved = path.resolve()
    if path != resolved or '..' in Path(value).parts:
        raise ValueError('Review paths must not traverse parent directories or symbolic links')
    roots = (Path.cwd().resolve(), Path.home()/'.cloudforge-rotation', *extra_roots)
    if os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ.get('RUNNER_TEMP'):
        roots += (Path(os.environ['RUNNER_TEMP']).resolve(),)
    for root in roots:
        if resolved != root and str(resolved).startswith(str(root) + os.sep):
            return resolved
    temp_root = Path(tempfile.gettempdir()).resolve()
    if str(resolved).startswith(str(temp_root) + os.sep):
        relative = resolved.relative_to(temp_root)
        if len(relative.parts) > 1:
            info = (temp_root / relative.parts[0]).stat()
            if stat.S_ISDIR(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077:
                return resolved
    raise ValueError('Review path is outside an approved workspace')


def open_review_descriptor(value, flags, *, extra_roots=()):
    path = checked_path(value, extra_roots=extra_roots)
    directory = os.open(path.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in path.parts[1:-1]:
            next_directory = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = next_directory
        return os.open(path.name, flags | os.O_NOFOLLOW, 0o600, dir_fd=directory)
    finally:
        os.close(directory)


def open_review_file(value, *, extra_roots=()):
    fd = open_review_descriptor(value, os.O_RDONLY | os.O_NONBLOCK, extra_roots=extra_roots)
    if not stat.S_ISREG(os.fstat(fd).st_mode):
        os.close(fd)
        raise ValueError('Review input must be a regular file')
    return os.fdopen(fd, 'rb')


def read_review_bytes(value, *, max_bytes=MAX_JSON_BYTES):
    with open_review_file(value) as stream:
        data = stream.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError('Review input exceeds its size limit')
    return data


def write_review_text(value, content):
    fd = open_review_descriptor(value, os.O_WRONLY | os.O_EXCL | os.O_CREAT)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(content)


def read_review_json(value):
    """Never follow a path supplied by a caller outside the current workspace."""
    root = Path.cwd().resolve()
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.relative_to(root)
        except ValueError as exc:
            raise argparse.ArgumentTypeError('Input is outside the review workspace') from exc
    if not path.parts or any(part in {'.', '..'} for part in path.parts):
        raise argparse.ArgumentTypeError('Invalid review input path')
    descriptors = []
    try:
        current = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        descriptors.append(current)
        for part in path.parts[:-1]:
            current = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            descriptors.append(current)
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
        descriptors.append(fd)
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_JSON_BYTES:
            raise ValueError('Review input must be bounded regular JSON')
        with os.fdopen(os.dup(fd), 'rb') as stream:
            data = stream.read(MAX_JSON_BYTES + 1)
        if len(data) > MAX_JSON_BYTES:
            raise ValueError('Review JSON exceeds size limit')
        result = json.loads(data)
        if not isinstance(result, dict):
            raise ValueError('Review input must be a JSON object')
        return result
    except (OSError, ValueError) as exc:
        raise argparse.ArgumentTypeError('Invalid review JSON file or unsafe path') from exc
    finally:
        for descriptor in reversed(descriptors):
            os.close(descriptor)


def output_directory(value):
    """A new private output directory must be a single child of the workspace."""
    path = Path(value)
    if path.is_absolute():
        try:
            path = path.relative_to(Path.cwd().resolve())
        except ValueError as exc:
            raise argparse.ArgumentTypeError('Output is outside the review workspace') from exc
    match = re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', str(path))
    if not match:
        raise argparse.ArgumentTypeError('Output must be a new directory name in the review workspace')
    return Path.cwd() / match.group(0)


def write_review_directory(value, files):
    """Create new review artifacts without following replaced directory/file paths."""
    directory = output_directory(value)
    if any(not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,127}', name)
           or not isinstance(content, str) for name, content in files.items()):
        raise ValueError('Invalid review artifact name or content')
    root_fd = os.open('.', os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    directory_fd = None
    try:
        workspace = os.fstat(root_fd)
        if workspace.st_uid != os.geteuid() or workspace.st_mode & 0o022:
            raise ValueError('Review workspace must be caller-owned and not group/world writable')
        os.mkdir(directory.name, mode=0o700, dir_fd=root_fd)
        directory_fd = os.open(directory.name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
        created = os.fstat(directory_fd)
        if created.st_uid != os.geteuid() or created.st_mode & 0o077:
            raise ValueError('Review output directory must remain private')

        def check_directory():
            current = os.stat(directory.name, dir_fd=root_fd, follow_symlinks=False)
            if not stat.S_ISDIR(current.st_mode) or (current.st_dev, current.st_ino) != (created.st_dev, created.st_ino):
                raise OSError('Review output directory was replaced')

        for name, content in files.items():
            check_directory()
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                         0o600, dir_fd=directory_fd)
            with os.fdopen(fd, 'w', encoding='utf-8') as stream:
                stream.write(content)
        check_directory()
    finally:
        if directory_fd is not None:
            os.close(directory_fd)
        os.close(root_fd)
