#!/usr/bin/env python3
"""Bind the two successful vulnerability scans to this run's exact fresh DB metadata."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parent))
from vuln_intel_gate import ts, violations
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from secure_paths import operator_path

SCANS = ('valkey-core-scan.json', 'argocd-image-scan.json')


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(operator_path(path, must_exist=True).read_bytes())


def snapshot(meta, dest):
    source = operator_path(meta, must_exist=True)
    metadata = read(source)
    errors = violations(metadata, datetime.now(timezone.utc))
    if errors:
        raise ValueError('; '.join(errors))
    with operator_path(dest).open('xb') as output:
        output.write(source.read_bytes())


def collect(cache_meta, started, root, out_meta, out_receipt, now=None):
    now = now or datetime.now(timezone.utc)
    root = operator_path(root, must_exist=True)
    start = ts(operator_path(started, must_exist=True).read_text().strip())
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
    with operator_path(out_meta).open('xb') as output:
        output.write(source.read_bytes())
    with operator_path(out_receipt).open('x') as output:
        json.dump(receipt, output, sort_keys=True)
    return receipt


def verify(raw):
    raw = Path(raw)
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
            with source.open('rb') as stream:
                data = stream.read(8193)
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
    with operator_path(out).open('x') as stream:
        json.dump(result, stream, sort_keys=True)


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
