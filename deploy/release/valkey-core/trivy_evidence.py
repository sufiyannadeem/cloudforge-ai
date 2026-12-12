#!/usr/bin/env python3
"""Bind the two successful vulnerability scans to this run's exact fresh DB metadata."""
import argparse
import hashlib
import json
import os
import stat
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from vuln_intel_gate import ts, violations
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from secure_paths import operator_path

SCANS = ('valkey-core-scan.json', 'argocd-image-scan.json')


@contextmanager
def evidence_stream(value, *, writing=False):
    # Authorize against independently trusted operator roots, never a CLI-supplied root.
    path = operator_path(value, must_exist=not writing)
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    directory = os.open(path.anchor, directory_flags)
    try:
        # Walk through descriptors so a parent swapped for a symlink cannot escape.
        for part in path.parts[1:-1]:
            child = os.open(part, directory_flags, dir_fd=directory)
            os.close(directory)
            directory = child
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL if writing else os.O_RDONLY
        descriptor = os.open(path.name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                             0o600, dir_fd=directory)
    finally:
        os.close(directory)
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Single-link regular evidence file required')
        stream = os.fdopen(descriptor, 'wb' if writing else 'rb')
        descriptor = None
        with stream:
            yield stream
    finally:
        if descriptor is not None:
            os.close(descriptor)


def evidence_bytes(value, limit=None):
    with evidence_stream(value) as stream:
        return stream.read() if limit is None else stream.read(limit + 1)


def sha(path):
    with evidence_stream(path) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read(path):
    return json.loads(evidence_bytes(path))


def snapshot(meta, dest):
    source = operator_path(meta, must_exist=True)
    metadata = read(source)
    errors = violations(metadata, datetime.now(timezone.utc))
    if errors:
        raise ValueError('; '.join(errors))
    with evidence_stream(dest, writing=True) as output:
        output.write(evidence_bytes(source))


def collect(cache_meta, started, root, out_meta, out_receipt, now=None):
    now = now or datetime.now(timezone.utc)
    root = operator_path(root, must_exist=True)
    start = ts(evidence_bytes(started).decode('utf-8').strip())
    metadata = read(cache_meta)
    errors = violations(metadata, now, start)
    if errors:
        raise ValueError('; '.join(errors))
    source = operator_path(cache_meta, must_exist=True)
    checksum = sha(source)
    scans = {}
    for name in SCANS:
        scan = operator_path(root / name, must_exist=True)
        snap = operator_path(root / (name + '.db-metadata.json'), must_exist=True)
        if read(snap) != metadata or sha(snap) != checksum:
            raise ValueError('Scan DB metadata mismatch: ' + name)
        report = read(scan)
        image_id = report.get('Metadata', {}).get('ImageID')
        if not image_id or not report.get('Results'):
            raise ValueError('Missing scan image binding: ' + name)
        scans[name] = {'sha256': sha(scan), 'image_id': image_id, 'db_metadata_sha256': checksum}
    receipt = {'violations': [], 'checked_at': now.isoformat(), 'metadata': metadata,
               'metadata_sha256': checksum, 'run_started_at': start.isoformat(), 'scans': scans}
    with evidence_stream(out_meta, writing=True) as output:
        output.write(evidence_bytes(source))
    with evidence_stream(out_receipt, writing=True) as output:
        output.write(json.dumps(receipt, sort_keys=True).encode('utf-8'))
    return receipt


def verify(raw):
    raw = operator_path(raw, must_exist=True)
    receipt = read(raw / 'vulnerability-intelligence.json')
    metadata = read(raw / 'trivy-db-metadata.json')
    if receipt.get('violations') != [] or receipt.get('metadata') != metadata:
        raise ValueError('Vulnerability intelligence metadata mismatch')
    errors = violations(metadata, ts(receipt['checked_at']), ts(receipt['run_started_at']))
    if errors:
        raise ValueError('; '.join(errors))
    checksum = sha(raw / 'trivy-db-metadata.json')
    if receipt.get('metadata_sha256') != checksum or set(receipt.get('scans', {})) != set(SCANS):
        raise ValueError('Vulnerability intelligence metadata binding mismatch')
    for name in SCANS:
        scan = read(raw / name)
        expected = {'sha256': sha(raw / name), 'image_id': scan.get('Metadata', {}).get('ImageID'),
                    'db_metadata_sha256': checksum}
        if receipt['scans'][name] != expected:
            raise ValueError('Vulnerability intelligence scan binding mismatch: ' + name)


def diagnostics(root, out):
    """Retain only DB schema/timestamps/digests, never arbitrary JSON or scanner data."""
    root = operator_path(root, must_exist=True)
    result = {}
    for name in ('trivy-cache/db/metadata.json', *(n+'.db-metadata.json' for n in SCANS)):
        try:
            source = operator_path(root / name, must_exist=True)
            data = evidence_bytes(source, limit=8192)
            if len(data) > 8192:
                raise ValueError('Oversized metadata')
            item = json.loads(data)
            if type(item.get('Version')) is not int:
                raise ValueError('Bad schema')
            result[name] = {'Version': item['Version'], **{key: ts(item[key]).isoformat()
                            for key in ('DownloadedAt', 'UpdatedAt', 'NextUpdate')},
                            'sha256': hashlib.sha256(data).hexdigest()}
        except FileNotFoundError:
            result[name] = {'status': 'missing'}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            result[name] = {'status': 'invalid'}
    with evidence_stream(out, writing=True) as stream:
        stream.write(json.dumps(result, sort_keys=True).encode('utf-8'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('mode', choices=['snapshot', 'collect', 'verify', 'diagnostics'])
    parser.add_argument('paths', nargs='+')
    args = parser.parse_args()
    if args.mode == 'snapshot':
        snapshot(*args.paths)
    elif args.mode == 'collect':
        collect(*args.paths)
    elif args.mode == 'verify':
        verify(*args.paths)
    else:
        diagnostics(*args.paths)
