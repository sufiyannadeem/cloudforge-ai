"""Validate a staged, reviewed Argo CD build packet before offline execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import zipfile
import sys

sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / 'scripts')
)
from secure_paths import relative_parts, confined_file

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path
from secure_paths import read_operator_bytes

HERE = Path(__file__).resolve().parent
LOCK = HERE / 'image-inputs.lock.json'
EXECUTION_LOCK = HERE / 'hosted-execution.lock.json'
NODE_LOCK = HERE / 'kind-node.lock.json'
INVENTORY = HERE / 'hosted-acquisition-inventory.json'
RUNNER_MINUTES = {'controllers': 125, 'full': 530, 'publish': 575}
BASE = 'docker.io/library/alpine@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
BASE_ID = 'sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'
GO = 'go1.27.5.linux-amd64.tar.gz'
GO_BYTES = 70771336
GO_SHA = '174b28eaedab04ef98bf14ee72d24122d14f66fcde618c76028b61d9f88fff91'
INDEX = 'sha256:f2e45010dbd6aeff01b845d212b436b2d8e7f44d90d437274906c2ab21e59e0d'
TOOLS = {
    'tools/kind': (10_530_942, 'aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d'),
    'tools/kubectl': (59_130_018, 'eeddea383a302f9a633a292af1d886054c7cf152fb407f827f12bfe286dc46d6'),
}
REQUIRED = TOOLS.keys() | {GO, 'wheels/requirements.txt', 'alpine-base.tar', 'argocd.tar', 'helm.tar', 'kustomize.tar', 'git-lfs.tar', 'connect-proxy.tar', 'corresponding-source.tar', 'NOTICE.txt'}
APK = re.compile(r'(?:build-)?apks/[a-z0-9][a-z0-9.+_-]*\.apk')
VALKEY_APK = re.compile(r'valkey-apks/[a-z0-9][a-z0-9.+_-]*\.apk')
WHEEL = re.compile(r'wheels/[A-Za-z0-9_.+-]+\.whl')
SHA = re.compile('[0-9a-f]{64}')
SOURCE_COMMITS = {
    'argocd': 'b4accc482028fd529b3e4508ef9f28977b552b50',
    'helm': '8346aaa55e7161f7c547212d0a87f01367976727',
    'kustomize': '6e4452f7b136fb9a261afe60830867a875183a71',
    'git-lfs': 'a662a6dbfedf706cfa9fc7a5b7bcc7ba2e2c8a65',
}


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def load_lock(path=LOCK):
    if path.is_symlink() or not path.is_file():
        raise ValueError('Reviewed Argo CD image input lock is missing')
    lock = json.loads(path.read_text())
    if (lock['schema_version'] != 1 or lock['base'] != BASE or lock['base_image_id'] != BASE_ID
            or lock['upstream_image_index'] != INDEX or lock['argo_commit'] != SOURCE_COMMITS['argocd']):
        raise ValueError('Argo CD source or Alpine base identity mismatch')
    if lock.get('source_commits') != SOURCE_COMMITS:
        raise ValueError('Exact authenticated source commit required for every Go build')
    if not SHA.fullmatch(lock['license_inventory_sha256']):
        raise ValueError('Reviewed complete license inventory is required')
    if type(lock['source_date_epoch']) is not int or lock['source_date_epoch'] <= 0:
        raise ValueError('Pinned build epoch required')
    files = lock['files']
    optional = files.keys() - REQUIRED
    apks = {name for name in optional if APK.fullmatch(name)}
    wheels = {name for name in optional if WHEEL.fullmatch(name)}
    valkey_apks = {name for name in optional if VALKEY_APK.fullmatch(name)}
    valkey_lock = json.loads((HERE.parent/'valkey-core/apk-lock.json').read_text())
    valkey_pins = {
        f"valkey-apks/{row['id']}.apk": {k: row[k] for k in ('bytes', 'sha256')}
        for row in valkey_lock['apks']
    }
    if any(files[name] != valkey_pins.get(name) for name in valkey_apks):
        raise ValueError('Packet Valkey APK differs from the pinned Valkey input')
    if (not REQUIRED <= files.keys() or not all(any(name.startswith(prefix) for name in apks) for prefix in ('apks/', 'build-apks/'))
            or not wheels or apks | wheels | valkey_apks != optional):
        raise ValueError('Exact builder, source, license and runtime APK closure required')
    if files[GO]['sha256'] != GO_SHA or files[GO]['bytes'] != GO_BYTES:
        raise ValueError('Go archive differs from the publisher checksum')
    for name, (size, checksum) in TOOLS.items():
        if (files[name]['bytes'], files[name]['sha256']) != (size, checksum):
            raise ValueError('Kubernetes harness tool differs from its publisher pin: ' + name)
    return lock


def validate_file_pins(files):
    for name, entry in files.items():
        relative_parts(name)
        if (not isinstance(entry, dict) or type(entry.get('bytes')) is not int or entry['bytes'] <= 0
                or not isinstance(entry.get('sha256'), str) or not SHA.fullmatch(entry['sha256'])):
            raise ValueError('Missing exact input size or SHA-256: ' + name)


def verify_apk_selection(lock):
    """Use the authenticated repository solve, including required base upgrades."""
    review = json.loads((HERE/'cached-inputs.lock.json').read_text())
    expected = {}
    for name, row in review['apk']['packages'].items():
        for stage in row['stages']:
            folder = 'apks' if stage == 'runtime' else 'build-apks'
            expected[f"{folder}/{name}-{row['version']}.apk"] = row
    files = lock['files']
    if {name for name in files if APK.fullmatch(name)} != set(expected):
        raise ValueError('Alpine APK inventory differs from the authenticated offline solve')
    for name, row in expected.items():
        if files[name]['bytes'] != row['bytes'] or (row.get('cache_sha256') and files[name]['sha256'] != row['cache_sha256']):
            raise ValueError('Alpine APK differs from authenticated evidence: ' + name)


def artifact(lock):
    item = lock['hosted_packet']
    if (type(item['id']) is not int or item['id'] <= 0 or type(item['bytes']) is not int
            or item['bytes'] <= 0 or not SHA.fullmatch(item['sha256'])):
        raise ValueError('Exact approved hosted artifact ID, byte count and digest required')
    return item


def verify_execution_budget(approved_digest, profile, policy_path=EXECUTION_LOCK,
                            image_path=LOCK, node_path=NODE_LOCK, inventory_path=INVENTORY):
    if profile not in RUNNER_MINUTES or not SHA.fullmatch(approved_digest):
        raise ValueError('An exact approved hosted execution budget is required')
    if not policy_path.is_file() or policy_path.is_symlink() or digest(policy_path) != approved_digest:
        raise ValueError('Approved hosted execution budget is missing or has drifted')
    policy = json.loads(policy_path.read_text())
    if (policy['schema_version'] != 1 or policy['profile'] != profile
            or policy['runner'] != 'ubuntu-24.04' or policy['maximum_runner_minutes'] != RUNNER_MINUTES[profile]):
        raise ValueError('Approved execution profile differs from the workflow limits')
    for field in ('total_transfer_bytes', 'packet_transfer_bytes', 'retained_artifact_bytes', 'minimum_free_disk_bytes'):
        if type(policy.get(field)) is not int or policy[field] <= 0:
            raise ValueError('Missing approved hosted limit: ' + field)
    if policy['packet_transfer_bytes'] > policy['total_transfer_bytes']:
        raise ValueError('Packet transfer exceeds the approved transfer budget')
    if (policy['image_lock_sha256'] != digest(image_path) or policy['node_lock_sha256'] != digest(node_path)):
        raise ValueError('Hosted build packet or kind node lock differs from the approved budget')
    if policy['inventory_sha256'] != digest(inventory_path):
        raise ValueError('Hosted acquisition inventory differs from the approved budget')
    inventory = json.loads(inventory_path.read_text())
    if (inventory['status'] != 'COMPLETE_REVIEWED'
            or type(inventory['exact_total_transfer_bytes']) is not int
            or not 0 < inventory['exact_total_transfer_bytes'] <= policy['total_transfer_bytes']
            or type(inventory['exact_total_requests']) is not int or inventory['exact_total_requests'] <= 0):
        raise ValueError('Hosted acquisition inventory is incomplete or outside the approved budget')
    image_lock = load_lock(image_path)
    validate_file_pins(image_lock['files'])
    verify_apk_selection(image_lock)
    if artifact(image_lock)['bytes'] != policy['packet_transfer_bytes']:
        raise ValueError('Hosted packet size differs from the approved transfer budget')
    minimum_restore_bytes = policy['packet_transfer_bytes'] + sum(
        entry['bytes'] for entry in image_lock['files'].values())
    minimum_working_disk = max(minimum_restore_bytes, 8 * 1024 * 1024 * 1024)
    if policy['minimum_free_disk_bytes'] < minimum_working_disk:
        raise ValueError('Approved disk is smaller than concurrent build, extraction, Kind, and Trivy working requirements')
    return policy


def restore_packet(archive, root, lock):
    validate_file_pins(lock['files'])
    item = artifact(lock)
    if archive.stat().st_size != item['bytes'] or digest(archive) != item['sha256']:
        raise ValueError('Hosted packet does not match the approved archive')
    with zipfile.ZipFile(archive) as packet:
        files = [member for member in packet.infolist() if not member.is_dir()]
        if len(files) != len(lock['files']) or {member.filename for member in files} != set(lock['files']):
            raise ValueError('Hosted packet has missing, duplicate or unexpected entries')
        for member in files:
            if member.file_size != lock['files'][member.filename]['bytes']:
                raise ValueError('Hosted packet expansion differs from the reviewed file size')
        root.mkdir(mode=0o700)
        try:
            for member in files:
                parts = relative_parts(member.filename)
                target = root.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with packet.open(member) as source, target.open('xb') as output:
                    shutil.copyfileobj(source, output)
            verify_inputs(root, lock)
        except BaseException:
            shutil.rmtree(root)
            raise


def verify_inputs(root, lock):
    validate_file_pins(lock['files'])
    if root.is_symlink() or not root.is_dir():
        raise ValueError('Reviewed Argo CD cached build packet is missing')
    for path in root.rglob('*'):
        if path.is_symlink() or (not path.is_dir() and not path.is_file()):
            raise ValueError('Argo CD cached inputs must be regular files')
    found = {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()}
    if found != set(lock['files']):
        raise ValueError('Argo CD cached input inventory differs from reviewed lock')
    requirements = (root/'wheels/requirements.txt').read_text() if 'wheels/requirements.txt' in found else None
    if requirements is not None:
        pin = re.compile(r'[a-zA-Z0-9_.-]+==[A-Za-z0-9.+!-]+(?: --hash=sha256:[0-9a-f]{64})+')
        lines = [line.strip() for line in requirements.splitlines() if line.strip()]
        if not lines or any(not pin.fullmatch(line) for line in lines):
            raise ValueError('Hosted test wheels must use exact local package and hash pins')
    for name, entry in lock['files'].items():
        path = confined_file(root, name)
        if (not SHA.fullmatch(entry['sha256']) or type(entry['bytes']) is not int
                or entry['bytes'] <= 0 or path.stat().st_size != entry['bytes'] or digest(path) != entry['sha256']):
            raise ValueError('Argo CD cached input differs from reviewed lock: ' + name)


def license_inventory(scan):
    """Canonicalize actual per-package scanner results for independent review."""
    scan = json.loads(read_operator_bytes(scan))
    results = scan.get('Results', [])
    inventory = {(item.get('PkgName', ''), item['Name'], item.get('Category', ''))
                 for result in results if result.get('Class') in {'license', 'license-file'}
                 for item in result.get('Licenses', [])}
    if not inventory or any(not name or name.lower() in {'unknown', 'unlicensed', 'noassertion'} for _, name, _ in inventory):
        raise ValueError('Missing or unknown Argo CD licenses')
    return hashlib.sha256(json.dumps(sorted(inventory), separators=(',', ':')).encode()).hexdigest()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inputs', type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument('--license-scan', type=operator_path)
    modes.add_argument('--artifact', action='store_true')
    modes.add_argument('--source-commits', action='store_true')
    modes.add_argument('--execution-budget')
    parser.add_argument('--profile', choices=RUNNER_MINUTES)
    modes.add_argument('--restore', type=Path)
    args = parser.parse_args()
    if args.execution_budget is not None:
        print(json.dumps(verify_execution_budget(args.execution_budget, args.profile), sort_keys=True))
        raise SystemExit(0)
    lock = load_lock()
    verify_apk_selection(lock)
    if args.artifact:
        item = artifact(lock)
        print(item['id'], item['bytes'], item['sha256'])
    elif args.source_commits:
        for name in SOURCE_COMMITS:
            print(name, lock['source_commits'][name])
    elif args.restore:
        restore_packet(args.restore, args.inputs, lock)
    elif args.license_scan:
        if license_inventory(args.license_scan) != lock['license_inventory_sha256']:
            raise SystemExit('Argo CD license inventory differs from review')
    else:
        verify_inputs(args.inputs, lock)
        print(lock['source_date_epoch'])
