#!/usr/bin/env python3
"""Fail closed unless Trivy v2 metadata was downloaded within 2h, with data <=48h old."""
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'scripts'))
from secure_paths import operator_path


def ts(value):
    if not isinstance(value, str):
        raise ValueError('Timestamp must be text')
    result = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('Timezone required')
    return result.astimezone(timezone.utc)


def violations(metadata, now, started_at=None):
    if not isinstance(metadata, dict) or (type(metadata.get('Version')) is not int or metadata.get('Version') != 2):
        return ['vulnerability DB metadata schema unreadable']
    try:
        downloaded, updated = ts(metadata['DownloadedAt']), ts(metadata['UpdatedAt'])
        next_update = ts(metadata['NextUpdate'])
        result = []
        if downloaded > now or updated > downloaded or next_update <= updated:
            result.append('vulnerability DB timestamps are inconsistent')
        if now - downloaded > timedelta(hours=2):
            result.append('vulnerability DB not downloaded for this run')
        if downloaded - updated > timedelta(hours=48):
            result.append('vulnerability DB data older than 48h')
        if started_at is not None and (downloaded < started_at or started_at > now):
            result.append('vulnerability DB predates this run')
        return result
    except (KeyError, ValueError, TypeError):
        return ['vulnerability DB metadata unreadable']


def main(meta, out, now=None):
    out = operator_path(out)
    now = now or datetime.now(timezone.utc)
    try:
        metadata = json.loads(operator_path(meta, must_exist=True).read_bytes())
        errors = violations(metadata, now)
    except (OSError, ValueError, TypeError):
        metadata, errors = None, ['vulnerability DB metadata unreadable']
    out.write_text(json.dumps({'violations': errors, 'checked_at': now.isoformat(), 'metadata': metadata}))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(*sys.argv[1:3]))
