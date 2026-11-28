#!/usr/bin/env python3
"""Check every saved layer and its image config without printing path or value matches."""
import argparse
import json
from pathlib import Path, PurePosixPath
import re
import runpy
import tarfile

open_review_file = runpy.run_path(str(Path(__file__).with_name('review_workspace.py')))['open_review_file']

CREDENTIAL = re.compile(
    rb'(?m)^-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----\r?$'
    rb'|\bCLOUDFORGE_[A-Z0-9_]+_(?:KEY|SECRET)\s*[:=]\s*["\x27]?[a-fA-F0-9]{64}\b'
    rb'|\bAWS_SECRET_ACCESS_KEY\s*[:=]\s*["\x27]?[A-Za-z0-9/+]{40}\b'
)


def read_member(archive, name, limit):
    member = archive.getmember(name)
    if not member.isfile() or member.size > limit:
        raise ValueError('Invalid image metadata member')
    with archive.extractfile(member) as data:
        return data.read()


def scan(path, validate_config):
    findings = 0
    layers = 0
    with open_review_file(path) as image_file, tarfile.open(fileobj=image_file, mode='r:') as archive:
        manifest = json.loads(read_member(archive, 'manifest.json', 1024 * 1024))
        if not isinstance(manifest, list) or len(manifest) != 1:
            raise ValueError('Expected exactly one saved image')
        image = manifest[0]
        raw = read_member(archive, image['Config'], 8 * 1024 * 1024)
        validate_config(json.loads(raw)['config'])
        findings += bool(CREDENTIAL.search(raw))
        for name in image['Layers']:
            layer = archive.getmember(name)
            if not layer.isfile():
                raise ValueError('Image layer must be a regular archive')
            layers += 1
            with archive.extractfile(layer) as raw_layer, tarfile.open(fileobj=raw_layer, mode='r|*') as members:
                for member in members:
                    if not member.isfile():
                        continue
                    parts = PurePosixPath(member.name).parts
                    if not parts:
                        continue
                    basename = parts[-1]
                    if parts[-2:] == ('.aws', 'credentials') or parts[:2] == ('run', 'secrets') or basename == '.env':
                        findings += 1
                        continue
                    with members.extractfile(member) as stream:
                        overlap = b'\n'
                        while chunk := stream.read(1024 * 1024):
                            payload = overlap + chunk
                            if CREDENTIAL.search(payload):
                                findings += 1
                                break
                            overlap = payload[-512:]
    if layers == 0:
        raise ValueError('Image archive had no layers to scan')
    return {'layers_checked': layers, 'credential_findings': findings}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    verify_config = runpy.run_path(str(Path(__file__).with_name('release-images.py')))['image_config_sha256']
    try:
        result = scan(args.archive, verify_config)
    except (OSError, ValueError, KeyError, TypeError, tarfile.TarError):
        parser.exit(1, 'Credential layer inspection failed.\n')
    print(json.dumps(result))
    raise SystemExit(bool(result['credential_findings']))
