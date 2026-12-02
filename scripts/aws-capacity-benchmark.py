#!/usr/bin/env python3
"""Read-only exact-image benchmark support for the signed portfolio release.

Used only by the manually dispatched `aws-capacity-benchmark` workflow. It verifies
the signed release contract (signature, revision, digest set, run and attempt),
proves each pulled image matches the signed image identity, measures a
representative frontend workload, and assembles evidence. It never publishes,
pushes, signs, provisions or deploys, and its output is measurement only, never a GO.
"""
import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import re
import secrets
import stat
import runpy
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from secure_paths import confined_path, relative_parts  # noqa: E402
EXPECTED_RUN_ID = '46601095177'
EXPECTED_RUN_ATTEMPT = '3'
EXPECTED_REVISION = 'ad7e76bffe25c8d4d9bb790aac997aad1415420d'
EXPECTED_CONTRACT_SHA256 = '568c10ecec6021548c80d8fbf7a162d85f6aa6ded7311a99a9eefa18a53eba81'
RAG_CPUS = ('0.8', '0.4', '0.25')
RAG_PHASES = ('sequential', 'concurrent')
HELPERS = ('scripts/aws-capacity-benchmark.py', 'scripts/batch-12-rag-benchmark.py')
PROFILE_ARTIFACTS = {'portfolio': 'immutable-portfolio-images', 'enterprise': 'immutable-release-images'}
PLATFORM = 'linux/amd64'
FRONTEND_FLAGS = ['--read-only', '--user', '1001:1001', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
                  '--tmpfs', '/tmp:rw,noexec,nosuid,size=64m', '--tmpfs', '/app/.next/cache:rw,noexec,nosuid,uid=1001,size=64m',
                  '--memory', '512m', '--cpus', '0.5']

SERVICE_URL_NAMES = ('PROJECT_SERVICE_URL', 'INFRASTRUCTURE_SERVICE_URL', 'DEPLOYMENT_SERVICE_URL', 'AIOPS_SERVICE_URL',
                     'FINOPS_SERVICE_URL', 'PROMETHEUS_URL', 'GRAFANA_URL')
SENSITIVE_DIRS = frozenset({'.cloudforge-rotation', '.ssh', '.aws', '.gnupg', '.git', '.kube', '.docker', '.config'})
FRONTEND_PORT = 3000
FRONTEND_PATH = '/login'
SYNTHETIC_ORIGIN = 'https://benchmark.invalid'
FRONTEND_SCOPE = 'unauthenticated /login only; frontend container only; backends, authenticated routes and TLS relay not exercised'


def synthetic_frontend_env(secret=None):
    """Synthetic runtime configuration only: every service URL is loopback (no backend exists), the origin is the
    reserved .invalid TLD, cookies are secure and the session secret is random per run (never stored)."""
    env = {name: 'http://127.0.0.1:9' for name in SERVICE_URL_NAMES}
    env.update(CLOUDFORGE_PUBLIC_ORIGIN=SYNTHETIC_ORIGIN, CLOUDFORGE_AUTH_COOKIE_SECURE='true',
               CLOUDFORGE_SESSION_SECRET=secret or secrets.token_hex(32))
    return env


def sanitize_diagnostics(text, secret=''):
    """Bounded log tail with the session secret, long hex/base64 tokens and bearer-style values removed."""
    text = (text or '')[-2000:]
    if secret:
        text = text.replace(secret, '[redacted]')
    text = re.sub(r'[A-Za-z0-9+/_=-]{32,}', '[redacted]', text)
    return re.sub(r'(?i)(secret|token|password|authorization|cookie)\S*\s*[:=]\s*\S+', r'\1=[redacted]', text)


def release_module():
    return runpy.run_path(str(ROOT / 'scripts/release-images.py'))


def check_invocation(run_id, run_attempt, revision, contract_sha256):
    if run_id != EXPECTED_RUN_ID or run_attempt != EXPECTED_RUN_ATTEMPT:
        raise ValueError(f'Benchmark is bound to signed release run {EXPECTED_RUN_ID} attempt {EXPECTED_RUN_ATTEMPT}')
    if not re.fullmatch(r'[0-9a-f]{40}', revision or '') or revision != EXPECTED_REVISION:
        raise ValueError(f'Benchmark is bound to release revision {EXPECTED_REVISION}')
    if not re.fullmatch(r'[0-9a-f]{64}', contract_sha256 or '') or contract_sha256 != EXPECTED_CONTRACT_SHA256:
        raise ValueError('Benchmark is bound to the independently approved contract SHA-256')


def verify_release(contract, bundle, contract_sha256, repository, revision, run_id, run_attempt,
                   profile='portfolio', release=None):
    """Verify contract signature and hash, run/attempt binding, then every signed image attestation."""
    check_invocation(run_id, run_attempt, revision, contract_sha256)
    if profile not in PROFILE_ARTIFACTS:
        raise ValueError('Unknown publication profile')
    release = release or release_module()
    manifest = release['verify_contract'](contract, bundle, contract_sha256, repository, revision)
    if manifest.get('run_id') != run_id or manifest.get('run_attempt') != run_attempt:
        raise ValueError('Release contract run or attempt mismatch')
    if ('publication' in manifest) != (profile == 'portfolio'):
        raise ValueError('Release contract publication profile mismatch')
    release['verify_manifest'](manifest, repository, revision, run_id, run_attempt, portfolio=profile == 'portfolio')
    return manifest


def docker(*args):
    result = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=1500)
    if result.returncode:
        raise RuntimeError((result.stdout + result.stderr)[-2000:])
    return result.stdout.strip()


def verify_images(manifest, services=None, run=docker):
    """Pull by signed digest only and bind the local image ID/platform to signed provenance."""
    services = services or sorted(manifest['images'])
    identities = {}
    for service in services:
        image = manifest['images'][service]
        expected = manifest['provenance'][service]['image_id']
        if not re.fullmatch(r'[a-z0-9][a-z0-9./_-]*@sha256:[0-9a-f]{64}', image):
            raise ValueError('Registry digest reference required')
        run('pull', '--platform', PLATFORM, image)
        observed = run('image', 'inspect', '--format', '{{.Os}}/{{.Architecture}} {{.Id}}', image)
        if observed != f'{PLATFORM} {expected}':
            raise ValueError(f'Image identity mismatch for {service}')
        digests = run('image', 'inspect', '--format', '{{join .RepoDigests " "}}', image).split()
        if image not in digests:
            raise ValueError(f'Registry digest not present locally for {service}')
        identities[service] = dict(image=image, image_id=expected, platform=PLATFORM)
    return identities


def parse_percent(value):
    return float(value.rstrip('%'))


def parse_mib(value):
    match = re.fullmatch(r'([0-9.]+)(B|KiB|MiB|GiB)', value.split('/')[0].strip())
    if not match:
        raise ValueError('Unparseable docker memory sample')
    return float(match.group(1)) * {'B': 1 / 1048576, 'KiB': 1 / 1024, 'MiB': 1, 'GiB': 1024}[match.group(2)]


def frontend_load(image, *, requests=300, workers=4, path='/login', run=docker, now=time.monotonic, probe=None,
                  network='cloudforge-capacity-frontend'):
    """Drive a bounded load against the unmodified frontend on an internal-only Docker network
    (no published port, no external route) and sample cgroup usage. Only 2xx counts as success."""
    if path != FRONTEND_PATH or not re.fullmatch(r'[a-z0-9][a-z0-9_.-]{0,62}', network):
        raise ValueError(f'Only GET {FRONTEND_PATH} on a plain Docker network name is permitted')
    run('network', 'create', '--internal', network)
    container = None
    env = synthetic_frontend_env()
    env_file = tempfile.NamedTemporaryFile('w', prefix='frontend-env-', delete=False)  # mode 0600
    env_file.write(''.join(f'{k}={v}\n' for k, v in env.items()))
    env_file.close()
    samples, stop = [], threading.Event()
    expected = {}
    diagnostics = {}

    def diagnose():
        try:
            diagnostics['logs'] = sanitize_diagnostics(run('logs', '--tail', '50', container), env['CLOUDFORGE_SESSION_SECRET'])
        except RuntimeError:
            diagnostics['logs'] = 'unavailable'
        return diagnostics

    def sampler():
        while not stop.is_set():
            try:
                row = json.loads(run('stats', '--no-stream', '--format', '{{json .}}', container))
                samples.append((parse_percent(row['CPUPerc']), parse_mib(row['MemUsage'])))
            except (RuntimeError, ValueError, KeyError):
                pass
            time.sleep(0.5)

    def status_of(url, timeout):
        """One GET to the verified container only. http.client neither follows redirects (a 3xx is returned and counts
        as a failure) nor consults proxy environment variables; any other target or path is refused."""
        if url != expected['url']:
            return 0
        connection = http.client.HTTPConnection(expected['address'], FRONTEND_PORT, timeout=timeout)
        try:
            connection.request('GET', FRONTEND_PATH, headers={'Accept': 'text/html'})
            return connection.getresponse().status
        except (OSError, http.client.HTTPException):
            return 0
        finally:
            connection.close()

    probe = probe or status_of
    try:
        container = run('run', '-d', '--pull', 'never', '--network', network, '--env-file', env_file.name, *FRONTEND_FLAGS, image)
        address, reason = verified_container_address(run, container, network)
        if address is None:
            return dict(workload='frontend', status='BLOCKED', reason=reason, scope=FRONTEND_SCOPE, **diagnose())
        # Reviewed cleartext hop: the unmodified frontend image serves plain HTTP on :3000 and the only peer is this
        # harness over a `docker network create --internal` bridge (no published port, no external route, nothing
        # secret on the wire). `address` is validated above as a private, non-loopback IPv4 from `docker inspect`.
        url = f'http://{address}:{FRONTEND_PORT}{path}'
        expected.update(url=url, address=address)
        for _ in range(60):
            if 200 <= probe(url, 2) < 300:  # readiness is a 2xx, never merely "something answered"
                break
            time.sleep(1)
        else:
            return dict(workload='frontend', status='BLOCKED', reason='Frontend did not return 2xx on /login under the hardened flags',
                        scope=FRONTEND_SCOPE, **diagnose())
        thread = threading.Thread(target=sampler, daemon=True)
        thread.start()

        def fetch(_):
            started = now()
            code = probe(url, 10)
            return None, started, code, now()

        begin = now()
        with ThreadPoolExecutor(max_workers=workers) as pool:
            raw = list(pool.map(fetch, range(requests)))
        elapsed = now() - begin
        stop.set()
        thread.join(timeout=5)
        results = [((end - started) * 1000, code) for _, started, code, end in raw]
        latencies = sorted(ms for ms, code in results if 200 <= code < 300)
        failures = sum(1 for _, code in results if not 200 <= code < 300)
        metrics = dict(
            workload='frontend', path=path, requests=requests, concurrency=workers, failures=failures, non_2xx=failures,
            throughput_rps=round(requests / elapsed, 2) if elapsed else None,
            p95_ms=round(latencies[int(0.95 * (len(latencies) - 1))], 2) if latencies else None,
            median_ms=round(statistics.median(latencies), 2) if latencies else None,
            peak_cpu_percent_of_one_core=max((c for c, _ in samples), default=None),
            peak_memory_mib=round(max((m for _, m in samples), default=0), 2) or None, samples=len(samples),
            limits=dict(cpus=0.5, memory_mib=512), network='internal-only, no published port',
            scope=FRONTEND_SCOPE, runtime_config='synthetic: loopback service URLs, https://benchmark.invalid origin, secure cookies, random session secret')
        missing = [k for k in ('throughput_rps', 'p95_ms', 'median_ms', 'peak_cpu_percent_of_one_core', 'peak_memory_mib')
                   if metrics[k] is None] + (['samples'] if not samples else [])
        if failures or missing:
            return dict(metrics, status='FAILED', reason=f'{failures} non-2xx responses; missing metrics: {missing}', **diagnose())
        return dict(metrics, status='MEASURED')
    finally:
        stop.set()
        try:
            os.unlink(env_file.name)
        except OSError:
            pass
        for command in (('rm', '-f', container) if container else None, ('network', 'rm', network)):
            if command:
                try:
                    run(*command)
                except RuntimeError:
                    pass


def internal_address(address):
    """True only for a private, non-loopback, non-link-local IPv4 literal (a Docker internal-network address)."""
    try:
        ip = ipaddress.IPv4Address(address)
    except ValueError:
        return False
    return ip.is_private and not (ip.is_loopback or ip.is_link_local or ip.is_unspecified or ip.is_multicast)


def benchmark_roots():
    """Benchmark-specific trusted roots: this checkout and, on a hosted runner, RUNNER_TEMP. A private (owner-only)
    first-level directory under the system temp dir is also accepted as staging. The credential-rotation and evidence
    stores that other operator tools trust are deliberately not roots here."""
    roots = [ROOT]
    if os.environ.get('GITHUB_ACTIONS') == 'true' and os.environ.get('RUNNER_TEMP'):
        roots.append(Path(os.environ['RUNNER_TEMP']).absolute())
    return roots


def staging_root(absolute):
    temp = Path(tempfile.gettempdir()).resolve()
    if absolute.is_relative_to(temp) and len(absolute.relative_to(temp).parts) >= 2:
        staging = temp / absolute.relative_to(temp).parts[0]
        try:
            info = staging.lstat()
        except FileNotFoundError:
            return None
        if stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
            return staging
    return None


def benchmark_path(value, *, must_exist):
    """Lexically and component-wise validated path inside a benchmark root: no traversal, links or sensitive directories."""
    raw = os.fspath(value)
    if not isinstance(raw, str) or not raw or raw.startswith('-'):
        raise ValueError('Explicit benchmark path required')
    relative_parts(raw[1:] if raw.startswith('/') else raw)
    absolute = Path(os.path.abspath(raw))
    if SENSITIVE_DIRS & set(absolute.parts):
        raise ValueError('Sensitive directory denied')
    for root in (*benchmark_roots(), staging_root(absolute)):
        if root is None or root == Path('/') or not root.is_absolute() or absolute == root or not absolute.is_relative_to(root):
            continue
        relative = absolute.relative_to(root).as_posix()
        if SENSITIVE_DIRS & set(relative.split('/')):
            raise ValueError('Sensitive directory denied')
        return confined_path(root, relative, must_exist=must_exist)
    raise ValueError('Path outside approved benchmark workspace')


def checked_input(path):
    result = benchmark_path(path, must_exist=True)
    info = result.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError('Single-link regular file required')
    return result


def checked_output(path):
    """Validate an output destination (callers do this before any Docker or other side effect)."""
    result = benchmark_path(path, must_exist=False)
    if not result.parent.is_dir():
        raise ValueError('Output directory must exist')
    if result.exists() or result.is_symlink():
        info = result.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Single-link regular output file required')
    return result


def read_bytes(path):
    """Validate, then open without following links and re-check the descriptor (no check/use gap)."""
    fd = os.open(checked_input(path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0))
    with os.fdopen(fd, 'rb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('Single-link regular file required')
        return stream.read()


def write_bytes(path, data):
    target = checked_output(path)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK | getattr(os, 'O_CLOEXEC', 0), 0o600)
    with os.fdopen(fd, 'wb') as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError('Unsafe benchmark output')
        stream.truncate(0)
        stream.write(data)


def read_json(path):
    return json.loads(read_bytes(path))


def write_json(path, value, **kwargs):
    write_bytes(path, json.dumps(value, **kwargs).encode())


def verified_container_address(run, container, network):
    """Inspect the container and network: the container must be attached to exactly the internal network, publish no
    port, and be the network's only member. Returns (private IPv4, None) or (None, reason)."""
    try:
        info = json.loads(run('inspect', '--format', '{{json .}}', container))
        net = json.loads(run('network', 'inspect', '--format', '{{json .}}', network))
        attached = info['NetworkSettings']['Networks']
        address = attached[network]['IPAddress']
        subnets = [ipaddress.ip_network(c['Subnet']) for c in net['IPAM']['Config']]
        members = {k: v.get('IPv4Address', '').split('/')[0] for k, v in (net.get('Containers') or {}).items()}
        published = any(info['NetworkSettings'].get('Ports', {}).values()) or any(info['HostConfig'].get('PortBindings', {}).values())
        if set(attached) != {network} or net['Name'] != network or net.get('Internal') is not True or published:
            return None, 'Container is not isolated on the internal benchmark network'
        if set(members) != {info['Id']} or members[info['Id']] != address:
            return None, 'Unexpected benchmark network membership'
        if not internal_address(address) or not any(ipaddress.ip_address(address) in subnet for subnet in subnets):
            return None, 'No internal container address'
    except (RuntimeError, ValueError, KeyError, TypeError, AttributeError):
        return None, 'No internal container address'
    return address, None


def not_measured_services(manifest):
    """Services needing PostgreSQL or external dependencies are listed, never silently passed."""
    measured = {'aiops-rag', 'frontend'}
    return sorted(s for s in manifest['images'] if s not in measured)


def sha256_file(path):
    return hashlib.sha256(read_bytes(path)).hexdigest()


def load_rag_matrix(directory):
    """Read rag-<cpus>-<phase>.json for the whole CPU matrix; a missing run is an error, not a skip."""
    directory = os.fspath(directory).rstrip('/') or '/'
    matrix, artifacts = {}, {}
    for cpus in RAG_CPUS:
        for phase in RAG_PHASES:
            file = f'{directory}/rag-{cpus}-{phase}.json'
            matrix.setdefault(cpus, {})[phase] = read_json(file)
            artifacts[f'rag-{cpus}-{phase}'] = file
    return matrix, artifacts


def assemble_evidence(manifest, contract_sha256, identities, rag, frontend, *, bundle_sha256, artifacts, helper_root=ROOT):
    """Evidence carries signed provenance, observed identities, helper hashes, artifact hashes and the raw
    measurements. `artifacts` maps names to workspace-relative evidence/ paths, hashed here."""
    return dict(
        release=dict(run_id=manifest['run_id'], run_attempt=manifest['run_attempt'], revision=manifest['revision'],
                     contract_sha256=contract_sha256),
        contract_signature=dict(verified=True, tool='cosign verify-blob', contract_sha256=contract_sha256,
                                bundle_sha256=bundle_sha256),
        provenance={s: dict(image_id=v['image_id']) for s, v in manifest['provenance'].items()},
        image_identity_verified=set(identities) == set(manifest['images']),
        identities=identities,
        helpers={name: sha256_file(Path(helper_root) / name) for name in HELPERS},
        artifacts={name: dict(path=str(path), sha256=sha256_file(path)) for name, path in artifacts.items()},
        measurements=dict(aiops_rag=rag, frontend=frontend),
        not_measured=dict(services=not_measured_services(manifest),
                          reason='Require PostgreSQL, secrets or cluster dependencies; reuse of release gates only'),
        verdict='MEASUREMENT_ONLY_DEPLOYMENT_REMAINS_NO_GO')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    verify = sub.add_parser('verify-release')
    for name in ('contract', 'bundle', 'contract-sha256', 'repository', 'revision', 'run-id', 'run-attempt'):
        verify.add_argument('--' + name, required=True)
    verify.add_argument('--profile', default='portfolio')
    verify.add_argument('--output', required=True)
    images = sub.add_parser('verify-images')
    images.add_argument('--manifest', required=True)
    images.add_argument('--output', required=True)
    load = sub.add_parser('frontend-load')
    load.add_argument('--manifest', required=True)
    load.add_argument('--output', required=True)
    evidence = sub.add_parser('evidence')
    for name in ('manifest', 'identities', 'rag-dir', 'frontend', 'bundle', 'contract-sha256', 'output'):
        evidence.add_argument('--' + name, required=True)
    args = parser.parse_args(argv)
    try:
        output = checked_output(args.output)  # destination validated before Docker, cosign or any other side effect
        if args.command == 'verify-release':
            # Authenticated downstream (hash + cosign) only from paths already confined to benchmark roots.
            contract, bundle = checked_input(args.contract), checked_input(args.bundle)
            manifest = verify_release(str(contract), str(bundle), args.contract_sha256, args.repository, args.revision,
                                      args.run_id, args.run_attempt, args.profile)
            write_json(args.output, manifest)
        elif args.command == 'verify-images':
            manifest = read_json(args.manifest)
            write_json(args.output, verify_images(manifest))
        elif args.command == 'frontend-load':
            manifest = read_json(args.manifest)
            measured = frontend_load(manifest['images']['frontend'])
            write_json(args.output, measured)
            if measured['status'] != 'MEASURED':
                raise RuntimeError(f"frontend load {measured['status']}: {measured.get('reason')}")
        else:
            load_json = read_json
            check_invocation(EXPECTED_RUN_ID, EXPECTED_RUN_ATTEMPT, load_json(args.manifest)['revision'], args.contract_sha256)
            rag, rag_files = load_rag_matrix(args.rag_dir)
            result = assemble_evidence(load_json(args.manifest), args.contract_sha256, load_json(args.identities), rag,
                                       load_json(args.frontend), bundle_sha256=sha256_file(args.bundle),
                                       artifacts=dict(rag_files, frontend=args.frontend))
            write_json(args.output, result, indent=2)
    except (OSError, KeyError, ValueError, RuntimeError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        print(f'NO-GO: {error}', file=sys.stderr)
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
