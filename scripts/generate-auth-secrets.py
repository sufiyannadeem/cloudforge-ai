#!/usr/bin/env python3
"""Generate offline HMAC credentials; never install or print secret material."""
import argparse
import json
import os
from pathlib import Path
import secrets
import stat

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path


PAIRS = ('project', 'infrastructure', 'deployment', 'aiops', 'finops')

def generate(output):
    # A pre-existing private parent is required; reject symlinks in every component.
    target = Path(os.path.abspath(output))
    for part in (target, *target.parents):
        if part.is_symlink():
            raise ValueError('Symlink paths forbidden')
    parent = target.parent
    mode = parent.stat()
    if mode.st_uid != os.getuid() or stat.S_IMODE(mode.st_mode) & 0o077:
        raise ValueError('Parent must be owner-only and owned by this user')
    # Never generate in a Git worktree, including ignored directories.
    def git_marker(part):
        marker = part / '.git'
        # Empty sandbox guard directories are not Git repositories.
        return marker.is_symlink() or marker.is_file() or (marker.is_dir() and any(marker.iterdir()))
    if any(git_marker(part) for part in (parent, *parent.parents)):
        raise ValueError('Output must be outside every Git worktree')
    os.mkdir(target, 0o700)  # exclusive; never overwrite a prior rotation
    fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        used = set()
        def fresh():
            while True:
                value = secrets.token_hex(32)
                if value not in used:
                    used.add(value)
                    return value
        items = []
        for peer in PAIRS:
            items.append((f'cloudforge-frontend-{peer}', f'CLOUDFORGE_FRONTEND_{peer.upper()}_KEY'))
        items += [('cloudforge-aiops-deployment', 'CLOUDFORGE_AIOPS_DEPLOYMENT_KEY'),
                  ('cloudforge-frontend-credentials', 'CLOUDFORGE_SESSION_SECRET')]
        documents = [{'apiVersion': 'v1', 'kind': 'Secret', 'metadata': {'name': name, 'namespace': 'cloudforge'},
                      'type': 'Opaque', 'stringData': {field: fresh()}} for name, field in items]
        data = json.dumps({'apiVersion': 'v1', 'kind': 'List', 'items': documents}, indent=2).encode() + b'\n'
        secret_fd = os.open('credentials.json', os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
        with os.fdopen(secret_fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.fsync(fd)
    finally:
        os.close(fd)
    return target

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=operator_path)
    args = parser.parse_args()
    try:
        generate(args.output)
    except (ValueError, OSError):
        parser.exit(1, 'Credential generation denied or incomplete; inspect private output permissions.\n')
    print('Generated private offline credentials; not installed or authorized.')
