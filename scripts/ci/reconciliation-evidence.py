"""Portable, offline acquisition review primitives. Outputs are facts/proposals, never approval.

No network client, arbitrary command runner, acquired-code import or source installation.
Use the existing acquisition and fail-closed isolated launcher for authorized execution.
"""
import argparse
import base64
import difflib
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tarfile
import tempfile
import tomllib
import zipfile
from email.parser import BytesParser

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from secure_paths import confined_file, relative_parts, private_directory
from review_workspace import open_review_file, write_review_text

MAX_FILE = 64 * 1024 * 1024
MAX_TOTAL = 1024 * 1024 * 1024
MAX_MEMBERS = 100000
SHA = re.compile(r'[0-9a-f]{64}')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def strict_json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON key')
            result[key] = value
        return result
    return json.loads(raw, object_pairs_hook=pairs)


def check_digest(value):
    if not isinstance(value, str) or not SHA.fullmatch(value):
        raise ValueError('Exact SHA256 required')
    return value


def verified_bytes(path, expected, limit=MAX_FILE):
    check_digest(expected)
    with open_review_file(path) as stream:
        info = os.fstat(stream.fileno())
        if info.st_nlink != 1 or info.st_size > limit:
            raise ValueError('Bounded single-link file required')
        raw = stream.read(limit + 1)
    if len(raw) > limit or sha(raw) != expected:
        raise ValueError('Input integrity mismatch')
    return raw


def inventory(root, records):
    """Verify explicit retained inputs, including duplicate identity across renamed files."""
    root = private_directory(root)
    if not isinstance(records, list) or len(records) > MAX_MEMBERS:
        raise ValueError('Bounded explicit inventory required')
    seen, hashes, rows, total = set(), {}, [], 0
    for row in records:
        name = row['path']
        relative_parts(name)
        if name in seen:
            raise ValueError('Duplicate inventory path')
        seen.add(name)
        path = confined_file(root, name)
        raw = verified_bytes(path, row['sha256'])
        total += len(raw)
        if total > MAX_TOTAL or len(raw) != row['bytes']:
            raise ValueError('Input size mismatch or budget exceeded')
        rows.append({'path': name, 'sha256': sha(raw), 'bytes': len(raw),
                     'duplicate_of': hashes.get(sha(raw))})
        hashes.setdefault(sha(raw), name)
    return {'files': rows, 'bytes': total, 'unique_objects': len(hashes),
            'content_verified': True, 'publisher_authenticated': False}


def structural_schema(value):
    """Retain reproducible structural contracts without publishing instance values."""
    if value is None:
        return {'type': 'null'}
    if isinstance(value, bool):
        return {'type': 'boolean'}
    if isinstance(value, int):
        return {'type': 'integer'}
    if isinstance(value, float):
        return {'type': 'number'}
    if isinstance(value, str):
        return {'type': 'string'}
    if isinstance(value, list):
        variants = {json.dumps(structural_schema(x), sort_keys=True) for x in value}
        items = [json.loads(x) for x in sorted(variants)]
        return {'type': 'array', 'items': items[0] if len(items) == 1 else {'anyOf': items} if items else {}}
    if isinstance(value, dict):
        # Identifier-keyed maps must not turn private identifiers into public schema keys.
        dynamic = len(value) > 24 or any(re.search(r'[/@]|[0-9]{12}|[0-9a-f]{32}', k) for k in value)
        if dynamic:
            variants = {json.dumps(structural_schema(x), sort_keys=True) for x in value.values()}
            return {'type': 'object', 'additionalProperties': {'anyOf': [json.loads(x) for x in sorted(variants)]}}
        return {'type': 'object', 'properties': {k: structural_schema(v) for k, v in sorted(value.items())},
                'required': sorted(value), 'additionalProperties': False}
    raise ValueError('Unsupported JSON value')


def advisory_groups(records):
    """Transitive alias deduplication; retain every advisory and all affected ranges."""
    parent = {}
    def find(x):
        parent.setdefault(x, x)
        if parent[x] != x:
            parent[x] = find(parent[x])
        return parent[x]
    def union(a, b):
        parent[find(b)] = find(a)
    ids = set()
    for record in records:
        rid = record['id']
        if rid in ids:
            raise ValueError('Duplicate advisory ID')
        ids.add(rid)
        find(rid)
        for alias in record.get('aliases', []):
            union(rid, alias)
    groups = {}
    for record in records:
        groups.setdefault(find(record['id']), []).append(record)
    result = []
    for group in groups.values():
        aliases = sorted({x for r in group for x in [r['id'], *r.get('aliases', [])]})
        result.append({'canonical_id': aliases[0], 'aliases': aliases, 'records': group,
                       'applicability': 'REQUIRES_REVIEW', 'gate_suppressed': False})
    return sorted(result, key=lambda r: r['canonical_id'])


def git_blob(raw):
    return hashlib.sha1(b'blob ' + str(len(raw)).encode() + b'\0' + raw, usedforsecurity=False).hexdigest()


def tree_hash(entries):
    rows = []
    for name, mode, oid in entries:
        relative_parts(name)
        if '/' in name or mode not in ('100644', '100755', '120000', '40000', '160000') or not re.fullmatch('[0-9a-f]{40}', oid):
            raise ValueError('Invalid Git tree entry')
        rows.append((name + ('/' if mode == '40000' else ''), name, mode, oid))
    if len({x[1] for x in rows}) != len(rows):
        raise ValueError('Duplicate tree entry')
    body = b''.join(mode.encode() + b' ' + name.encode() + b'\0' + bytes.fromhex(oid)
                    for _, name, mode, oid in sorted(rows, key=lambda r: r[0].encode()))
    return hashlib.sha1(b'tree ' + str(len(body)).encode() + b'\0' + body, usedforsecurity=False).hexdigest()


def archive_bindings(path, expected_sha256, expected_entries, *, crlf_paths=()):
    """Stream an archive without extraction; compare exact blob/mode inventory.

    CRLF normalization is allowed only for explicitly reviewed paths, and both raw
    archive hashes and canonical Git blobs are retained. This is not a publisher
    signature or a blanket permission to normalize unknown content.
    """
    expected = {}
    for item in expected_entries:
        relative_parts(item['path'])
        if item['path'] in expected or item['mode'] not in ('100644', '100755', '120000'):
            raise ValueError('Invalid/duplicate expected archive entry')
        if not re.fullmatch('[0-9a-f]{40}', item['git_blob']):
            raise ValueError('Invalid expected Git blob')
        expected[item['path']] = item
    normalized = set(crlf_paths)
    if not normalized <= set(expected):
        raise ValueError('CRLF review paths must be inventoried')
    # Hash archive using bounded descriptors, then reopen without extracting any member.
    with open_review_file(path) as stream:
        if os.fstat(stream.fileno()).st_nlink != 1 or os.fstat(stream.fileno()).st_size > MAX_TOTAL:
            raise ValueError('Hardlinked or oversized archive denied')
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        if digest != check_digest(expected_sha256):
            raise ValueError('Archive integrity mismatch')
        stream.seek(0)
        seen, reports, total, prefix = set(), [], 0, None
        with tarfile.open(fileobj=stream, mode='r|*') as archive:
            for index, member in enumerate(archive):
                if index >= MAX_MEMBERS:
                    raise ValueError('Archive member cap exceeded')
                parts = relative_parts(member.name.rstrip('/'))
                if prefix is None:
                    prefix = parts[0]
                if parts[0] != prefix:
                    raise ValueError('Single archive root required')
                rel = '/'.join(parts[1:])
                if not rel and member.isdir():
                    continue
                if not rel or rel in seen:
                    raise ValueError('Duplicate or invalid archive member')
                seen.add(rel)
                if member.isdir():
                    continue
                if rel not in expected or not (member.isfile() or member.issym()):
                    raise ValueError('Unexpected archive member or type')
                if member.size > MAX_FILE:
                    raise ValueError('Oversized archive member')
                if member.issym():
                    # Never materialized, but reject absolute/escaping links as well.
                    if member.linkname.startswith('/') or '\\' in member.linkname:
                        raise ValueError('Unsafe archive link')
                    stack = list(PurePosixPath(rel).parent.parts)
                    for part in member.linkname.split('/'):
                        if part == '..':
                            if not stack:
                                raise ValueError('Escaping archive link')
                            stack.pop()
                        elif part not in ('', '.'):
                            stack.append(part)
                    raw, mode = member.linkname.encode(), '120000'
                else:
                    raw = archive.extractfile(member).read(MAX_FILE + 1)
                    mode = '100755' if member.mode & 0o111 else '100644'
                total += len(raw)
                if total > MAX_TOTAL or len(raw) > MAX_FILE:
                    raise ValueError('Archive expanded byte cap exceeded')
                canonical = raw.replace(b'\r\n', b'\n') if rel in normalized else raw
                actual = git_blob(canonical)
                if mode != expected[rel]['mode'] or actual != expected[rel]['git_blob']:
                    raise ValueError('Archive Git content/mode mismatch')
                reports.append({'path': rel, 'raw_sha256': sha(raw), 'git_blob': actual,
                                'mode': mode, 'crlf_view_reviewed': rel in normalized})
        if {r['path'] for r in reports} != set(expected):
            raise ValueError('Missing archive entries')
    return {'archive_sha256': digest, 'files': sorted(reports, key=lambda r: r['path']),
            'git_content_bound': True, 'publisher_signature_verified': False, 'source_execution': False}


def patch_draft(files, operations):
    """Exact preimage/count-bound backports; generate review diff, never modify inputs."""
    if set(files) != {x['path'] for x in operations} or len(operations) != len(files):
        raise ValueError('Exact patch inventory required')
    result, proof = [], []
    for item in operations:
        name = item['path']
        relative_parts(name)
        before = files[name]
        if sha(before) != check_digest(item['sha256']):
            raise ValueError('Patch preimage mismatch')
        after = before.decode('utf-8')
        for change in item['replacements']:
            old, new, count = change['before'], change['after'], change['count']
            if not old or type(count) is not int or count <= 0 or after.count(old) != count:
                raise ValueError('Ambiguous patch replacement')
            after = after.replace(old, new)
        encoded = after.encode()
        result.extend(difflib.unified_diff(before.decode().splitlines(True), after.splitlines(True),
                                         fromfile='a/' + name, tofile='b/' + name))
        proof.append({'path': name, 'before_sha256': sha(before), 'after_sha256': sha(encoded)})
    return {'patch': ''.join(result), 'files': proof, 'status': 'DRAFT_REQUIRES_REVIEW',
            'compiled': False, 'security_fixed': False}


def semver(value):
    if not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', value):
        raise ValueError('Stable three-component Cargo semver required; other syntax needs real Cargo review')
    return tuple(map(int, value.split('.')))


def satisfies(version, requirement):
    """Cargo stable-version range subset. Unsupported syntax fails, never guesses."""
    version = semver(version)
    for term in requirement.split(','):
        term = term.strip()
        if term == '*':
            continue
        match = re.fullmatch(r'(>=|<=|>|<|=|\^|~)?(0|[1-9][0-9]*)(?:\.(0|[1-9][0-9]*))?(?:\.(0|[1-9][0-9]*))?', term)
        if not match:
            raise ValueError('Unsupported Cargo requirement; real offline resolution required')
        op, *parts = match.groups()
        count = sum(x is not None for x in parts)
        low = tuple(int(x or 0) for x in parts)
        if op in ('>=', '<=', '>', '<', '=') and count != 3:
            raise ValueError('Explicit comparator requires three version components')
        if op in ('>=', '<=', '>', '<', '='):
            ok = {'>=': version >= low, '<=': version <= low, '>': version > low,
                  '<': version < low, '=': version == low}[op]
        else:
            if op == '~':
                high = (low[0] + 1, 0, 0) if count == 1 else (low[0], low[1] + 1, 0)
            else:
                pivot = next((i for i, n in enumerate(low) if n), count - 1)
                high = tuple(n + 1 if i == pivot else n if i < pivot else 0 for i, n in enumerate(low))
            ok = low <= version < high
        if not ok:
            return False
    return True


def cargo_review(raw, requirements):
    packages = tomllib.loads(raw.decode())['package']
    rows = []
    for item in requirements:
        name, requirement = item['name'], item['requirement']
        matches = [p for p in packages if p['name'] == name and satisfies(p['version'], requirement)]
        if not matches:
            raise ValueError('No compatible locked package')
        for match in matches:
            if 'sha256' in item and match.get('checksum') != check_digest(item['sha256']):
                raise ValueError('Cargo package checksum mismatch')
        rows.append({'name': name, 'requirement': requirement, 'versions': [p['version'] for p in matches]})
    return {'requirements': rows, 'packages': len(packages), 'solver_executed': False,
            'target_feature_resolution': 'REQUIRES_OFFLINE_CARGO', 'status': 'STATIC_REVIEW_ONLY'}


def cargo_draft(raw, updates):
    """Produce text-preserving exact package updates; never claim solver compatibility."""
    original = tomllib.loads(raw.decode())['package']
    keys = {(x['name'], x['from_version']): x for x in updates}
    if len(keys) != len(updates):
        raise ValueError('Duplicate Cargo update')
    seen, chunks = set(), []
    for block in re.split(r'(?=\[\[package\]\])', raw.decode()):
        if not block.startswith('[[package]]'):
            chunks.append(block)
            continue
        item = tomllib.loads(block)['package'][0]
        key = item['name'], item['version']
        if key in keys:
            update = keys[key]
            semver(update['to_version'])
            if item.get('checksum') != check_digest(update['from_sha256']):
                raise ValueError('Cargo original checksum mismatch')
            block, n = re.subn(r'^version = "[^"]+"$', 'version = "' + update['to_version'] + '"', block, count=1, flags=re.M)
            block, c = re.subn(r'^checksum = "[^"]+"$', 'checksum = "' + check_digest(update['to_sha256']) + '"', block, count=1, flags=re.M)
            if n != 1 or c != 1:
                raise ValueError('Unsupported Cargo lock formatting')
            seen.add(key)
        chunks.append(block)
    if seen != set(keys):
        raise ValueError('Cargo update target missing')
    text = ''.join(chunks)
    # Exact version-qualified edges only. No inferred feature, provider or dependency changes.
    for (name, old), update in keys.items():
        text = text.replace('"' + name + ' ' + old + '"', '"' + name + ' ' + update['to_version'] + '"')
    if len(tomllib.loads(text)['package']) != len(original):
        raise ValueError('Cargo package inventory changed')
    return {'lock_draft': text, 'original_sha256': sha(raw), 'draft_sha256': sha(text.encode()),
            'status': 'PROPOSED_NOT_SOLVER_VERIFIED', 'feature_changes_authorized': False}


def wheel_inventory(path, expected):
    """Inspect every wheel RECORD digest, metadata/license/vendor inventory without imports."""
    raw = verified_bytes(path, expected)
    import io, csv
    rows, total, names = [], 0, set()
    with zipfile.ZipFile(io.BytesIO(raw)) as wheel:
        for info in wheel.infolist():
            relative_parts(info.filename.rstrip('/'))
            if info.filename in names or info.file_size > MAX_FILE or stat.S_ISLNK(info.external_attr >> 16):
                raise ValueError('Unsafe wheel member')
            names.add(info.filename)
            total += info.file_size
            if len(names) > MAX_MEMBERS or total > MAX_TOTAL:
                raise ValueError('Wheel expansion cap exceeded')
        records = [n for n in names if n.endswith('.dist-info/RECORD')]
        metadata = [n for n in names if n.endswith('.dist-info/METADATA') and '/_vendor/' not in n]
        if len(records) != 1 or len(metadata) != 1:
            raise ValueError('Exact wheel metadata/RECORD required')
        listed = set()
        for name, digest, size in csv.reader(wheel.read(records[0]).decode().splitlines()):
            if name not in names or name in listed:
                raise ValueError('Wheel RECORD inventory mismatch')
            listed.add(name)
            if name == records[0]:
                if digest or size:
                    raise ValueError('RECORD self-entry must be unhashed')
                continue
            if not digest.startswith('sha256=') or not size.isdecimal():
                raise ValueError('Hashed wheel member required')
            content = wheel.read(name)
            actual = base64.urlsafe_b64encode(hashlib.sha256(content).digest()).decode().rstrip('=')
            if actual != digest.removeprefix('sha256=') or len(content) != int(size):
                raise ValueError('Wheel RECORD integrity mismatch')
        if listed != {i.filename for i in wheel.infolist() if not i.is_dir()}:
            raise ValueError('Unrecorded wheel payload')
        meta = BytesParser().parsebytes(wheel.read(metadata[0]))
        for name in sorted(names):
            if any(x in name.lower() for x in ('license', 'notice', 'copying', '_vendor/', '/vendor.txt')):
                content = wheel.read(name)
                rows.append({'path': name, 'sha256': sha(content), 'bytes': len(content)})
    return {'name': meta['Name'], 'version': meta['Version'], 'requires_python': meta['Requires-Python'],
            'requires_dist': meta.get_all('Requires-Dist', []), 'license_expression': meta['License-Expression'],
            'notice_vendor_files': rows, 'members': sorted(names), 'record_verified': True,
            'license_acceptance': 'REQUIRES_REVIEW', 'imported': False}


def verify_signature(payload, signature, key, fingerprint):
    """Offline enrolled-key signature proof. A downloaded key is never auto-enrolled."""
    if not re.fullmatch('[0-9A-F]{40}', fingerprint):
        raise ValueError('Explicit enrolled publisher fingerprint required')
    with tempfile.TemporaryDirectory(prefix='cf-publisher-') as directory:
        os.chmod(directory, 0o700)
        root = Path(directory)
        for name, data in [('payload', payload), ('signature', signature), ('key', key)]:
            (root/name).write_bytes(data)
            (root/name).chmod(0o600)
        command = ['gpg', '--batch', '--no-options', '--no-auto-key-retrieve', '--homedir', directory]
        subprocess.run(command + ['--import', str(root/'key')], check=True, capture_output=True, timeout=15)
        result = subprocess.run(command + ['--status-fd', '1', '--verify', str(root/'signature'), str(root/'payload')],
                                check=True, capture_output=True, text=True, timeout=15)
        valid = [line.split() for line in result.stdout.splitlines() if line.startswith('[GNUPG:] VALIDSIG ')]
        if not any(fingerprint in (row[2], row[-1]) for row in valid):
            raise ValueError('Signature does not match enrolled publisher')
    return {'payload_sha256': sha(payload), 'signature_sha256': sha(signature),
            'enrolled_fingerprint': fingerprint, 'signature_verified': True, 'release_approved': False}


def python_selection(metadata, selected, target):
    from packaging.markers import default_environment
    from packaging.requirements import Requirement
    from packaging.utils import canonicalize_name
    from packaging.version import Version
    from packaging.specifiers import SpecifierSet
    if not isinstance(target, dict) or not {'python_version', 'python_full_version', 'sys_platform', 'platform_machine'} <= set(target):
        raise ValueError('Explicit target Python environment required')
    environment = default_environment()
    environment.update(target)
    environment['extra'] = ''
    chosen = {canonicalize_name(x['name']): x for x in selected}
    if len(chosen) != len(selected) or len(metadata) != len(chosen):
        raise ValueError('Exact selected Python metadata inventory required')
    packages, edges, lines = [], [], []
    for document in metadata:
        info = document['info']
        name = canonicalize_name(info['name'])
        if name not in chosen or info['version'] != chosen[name]['version']:
            raise ValueError('Python selected identity mismatch')
        selection = chosen[name]
        if Version(target['python_full_version']) not in SpecifierSet(info.get('requires_python') or ''):
            raise ValueError('Python runtime requirement mismatch')
        requirements = []
        for raw in info.get('requires_dist') or []:
            req = Requirement(raw)
            active = req.marker is None or req.marker.evaluate(environment)
            if req.url or req.extras:
                if active:
                    raise ValueError('Direct URL or unreviewed extras require separate closure')
            if active:
                peer = chosen.get(canonicalize_name(req.name))
                if peer is None or Version(peer['version']) not in req.specifier:
                    raise ValueError('Python dependency closure mismatch')
                edges.append({'from': name, 'to': canonicalize_name(req.name), 'requirement': str(req.specifier)})
            requirements.append({'requirement': raw, 'active': active})
        distribution = next((x for x in document['urls'] if x['filename'] == selection['filename']), None)
        if distribution is None or distribution.get('yanked') or not distribution['url'].startswith('https://files.pythonhosted.org/'):
            raise ValueError('Unreviewed Python distribution origin/identity')
        digest = check_digest(distribution['digests']['sha256'])
        if digest != check_digest(selection['sha256']):
            raise ValueError('Python distribution pin mismatch')
        lines.append(name + '==' + info['version'] + ' --hash=sha256:' + digest)
        packages.append({'name': name, 'version': info['version'], 'filename': selection['filename'],
                         'sha256': digest, 'requires_dist': requirements, 'license_acceptance': 'REQUIRES_NOTICE_REVIEW'})
    return {'packages': packages, 'edges': edges, 'target': target,
            'lock_draft': '\n'.join(sorted(lines)) + '\n', 'status': 'PROPOSED_METADATA_CLOSURE_ONLY',
            'installed': False, 'platform_abi_verified': False, 'publisher_authenticated': False}


def git_metadata_binding(commit, tree, expected_commit):
    if not re.fullmatch('[0-9a-f]{40}', expected_commit) or commit.get('sha') != expected_commit:
        raise ValueError('Exact Git commit metadata required')
    expected_root = commit['tree']['sha']
    if tree.get('truncated') or tree.get('sha') != expected_root:
        raise ValueError('Complete exact Git tree metadata required')
    entries = tree['tree']
    paths = set()
    directories = {'': expected_root}
    for entry in entries:
        relative_parts(entry['path'])
        if entry['path'] in paths:
            raise ValueError('Duplicate metadata path')
        paths.add(entry['path'])
        if entry['type'] == 'tree':
            directories[entry['path']] = entry['sha']
    for directory, expected in directories.items():
        children = [e for e in entries if str(PurePosixPath(e['path']).parent) == (directory or '.')]
        actual = tree_hash([(PurePosixPath(e['path']).name, e['mode'].lstrip('0'), e['sha']) for e in children])
        if actual != expected:
            raise ValueError('Git tree serialization mismatch')
    for entry in entries:
        parent = str(PurePosixPath(entry['path']).parent)
        if parent != '.' and parent not in directories:
            raise ValueError('Missing metadata ancestor')
    return {'commit': expected_commit, 'tree': expected_root, 'directories_verified': len(directories),
            'archive_entries': [{'path': e['path'], 'mode': e['mode'], 'git_blob': e['sha']} for e in entries if e['type']=='blob'],
            'gitlinks': [{'path': e['path'], 'commit': e['sha']} for e in entries if e['type']=='commit'],
            'metadata_tree_binding_verified': True, 'local_publisher_key_verification': False}


def component_absence(wheel, paths):
    for name in paths:
        relative_parts(name)
    return {'absent_modules': [p for p in paths if not any(n == p or n.endswith('/'+p) for n in wheel['members'])],
            'present_modules': [p for p in paths if any(n == p or n.endswith('/'+p) for n in wheel['members'])],
            'scope': 'EXACT_REVIEWED_WHEEL_ONLY', 'formal_gate_acceptance': False, 'vulnerability_suppressed': False}


def review_receipt(inputs, results):
    """Manifest all measured outputs. Missing evidence remains explicitly unverified."""
    if not isinstance(results, dict):
        raise ValueError('Named measured results required')
    return {'schema_version': 1, 'status': 'REVIEW_ONLY_NOT_RELEASE_AUTHORIZATION',
            'input_manifest_sha256': sha(json.dumps(inputs, sort_keys=True, separators=(',', ':')).encode()),
            'results': results, 'approval_granted': False, 'provenance_claim': 'LOCAL_DERIVATION_ONLY'}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=['inventory', 'schema', 'advisories', 'archive-bindings',
                        'patch-draft', 'cargo-review', 'cargo-draft', 'wheel-inventory', 'publisher-signature', 'python-selection', 'git-metadata', 'component-absence', 'receipt'])
    parser.add_argument('--request', required=True, type=Path)
    parser.add_argument('--request-sha256', required=True)
    parser.add_argument('--root', required=True, type=Path, help='Existing private input directory; never extracted or executed')
    parser.add_argument('--output', required=True, type=Path, help='New review JSON file; overwrite denied')
    args = parser.parse_args(argv)
    request = strict_json(verified_bytes(args.request, args.request_sha256))
    root = private_directory(args.root)
    def read(item):
        return verified_bytes(confined_file(root, item['path']), item['sha256'])
    def path(item):
        candidate = confined_file(root, item['path'])
        with open_review_file(candidate) as stream:
            if os.fstat(stream.fileno()).st_size > MAX_TOTAL or hashlib.file_digest(stream, 'sha256').hexdigest() != check_digest(item['sha256']):
                raise ValueError('Input integrity/size mismatch')
        return candidate
    op = args.operation
    if op == 'inventory':
        result = inventory(root, request['files'])
    elif op == 'schema':
        result = {'$schema': 'https://json-schema.org/draft/2020-12/schema', **structural_schema(strict_json(read(request['input'])))}
    elif op == 'advisories':
        result = advisory_groups(strict_json(read(request['input'])))
    elif op == 'archive-bindings':
        result = archive_bindings(path(request['input']), request['input']['sha256'], request['entries'], crlf_paths=request.get('crlf_paths', []))
    elif op == 'patch-draft':
        result = patch_draft({x['path']: read(x) for x in request['files']}, request['operations'])
    elif op == 'cargo-review':
        result = cargo_review(read(request['input']), request['requirements'])
    elif op == 'cargo-draft':
        result = cargo_draft(read(request['input']), request['updates'])
    elif op == 'wheel-inventory':
        result = wheel_inventory(path(request['input']), request['input']['sha256'])
    elif op == 'git-metadata':
        result = git_metadata_binding(strict_json(read(request['commit'])), strict_json(read(request['tree'])), request['expected_commit'])
    elif op == 'component-absence':
        result = component_absence(wheel_inventory(path(request['input']), request['input']['sha256']), request['module_paths'])
    elif op == 'python-selection':
        result = python_selection([strict_json(read(x)) for x in request['metadata']], request['selected'], request['target'])
    elif op == 'publisher-signature':
        result = verify_signature(read(request['payload']), read(request['signature']), read(request['key']), request['enrolled_fingerprint'])
    else:
        result = review_receipt(request['inputs'], request['results'])
    write_review_text(args.output, json.dumps({'operation': op, 'request_sha256': args.request_sha256,
                      'result': result, 'release_authorization': False}, sort_keys=True, indent=2) + '\n')
    print('Review output written; no release authorization granted.')


if __name__ == '__main__':
    main()
