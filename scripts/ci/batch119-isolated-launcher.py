#!/usr/bin/env python3
"""Batch 11.9 fail-closed Docker launcher (no payload runs unless confinement is proven)."""
import fcntl, json, os, re, subprocess, sys, time, uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEDGER = ROOT / 'deploy/readiness/batch-11-9-runtime-ledger.jsonl'
TOTAL_BUDGET = 1200.0
PRIOR_SECONDS = 628.696  # reconciled cumulative before this ledger existed
IMAGE_ID = 'sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'
IMAGE_DIGEST = 'alpine@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
PROBE = ['/bin/sh', '-c',
         'cat /proc/self/status; echo ==ATTR; cat /proc/self/attr/current; echo ==MNT; '
         'cat /proc/self/mountinfo; echo ==NET; ls /sys/class/net']


def expected_cmd(name, inputs, work_size='4g', cpus='2', memory='4g', pids='128', payload=()):
    """The ONLY permitted argv shape; validate_cmd compares by exact equality."""
    return [
        'docker', 'run', '--rm', '--pull=never', '--name', name,
        '--network', 'none', '--user', '1000:1000', '--cap-drop', 'ALL',
        '--security-opt', 'no-new-privileges:true',
        '--security-opt', 'apparmor=docker-default',
        '--read-only', '-v', f'{inputs}:/inputs:ro',
        '--tmpfs', f'/work:rw,exec,nosuid,nodev,size={work_size}',
        '-e', 'PATH=/inputs/rust/bin:/inputs/runtime/usr/bin:/inputs/runtime/bin:/usr/bin:/bin',
        '-e', 'LD_LIBRARY_PATH=/inputs/rust/lib:/inputs/runtime/usr/lib:/inputs/runtime/lib',
        '-e', 'CARGO_HOME=/work/.cargo', '-e', 'RUSTUP_HOME=/work/.rustup',
        '-e', 'TMPDIR=/work/tmp', '-e', 'TEST_TMPDIR=/work/tmp',
        '--cpus', cpus, '--memory', memory, '--memory-swap', memory, '--pids-limit', pids,
        IMAGE_ID, *payload]


def validate_cmd(cmd, name, inputs, payload):
    if cmd != expected_cmd(name, inputs, payload=payload):
        raise ValueError('argv differs from exact allowlist')
    if not Path(inputs).is_dir():
        raise FileNotFoundError(inputs)


def verify_evidence_dir(d: Path) -> Path:
    if d.exists():
        raise ValueError(f'{d} exists; reuse/overwrite/deletion prohibited')
    d.mkdir(parents=True, mode=0o700)
    return d


# ---- crash-safe serialized accounting: flock + fsync; orphan starts charged in full ----
def _append(ledger, rec):
    with open(ledger, 'a+') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.write(json.dumps(rec) + '\n'); f.flush(); os.fsync(f.fileno())


def _read(ledger):
    if not Path(ledger).exists():
        return []
    with open(ledger) as f:
        fcntl.flock(f, fcntl.LOCK_SH)
        return [json.loads(l) for l in f if l.strip()]  # corrupt line -> raises -> fail closed


def cumulative(ledger=LEDGER, prior=PRIOR_SECONDS):
    ends, tot = {}, prior
    recs = _read(ledger)
    for r in recs:
        if r['ev'] == 'end':
            ends[r['id']] = r['elapsed']
    for r in recs:
        if r['ev'] == 'start':
            tot += ends.get(r['id'], r['reserved'])
    return tot


def reserve(ledger, phase, budget):
    with open(str(ledger) + '.lock', 'a') as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        remaining = TOTAL_BUDGET - cumulative(ledger)
        if budget > remaining:
            raise RuntimeError(f'phase budget {budget}s exceeds remaining {remaining:.1f}s')
        rid = uuid.uuid4().hex
        _append(ledger, {'ev': 'start', 'id': rid, 'phase': phase, 'reserved': budget, 't': time.time()})
        return rid


# ---- preflight + in-container proof ----
def preflight(sh=subprocess.run, apparmor_enabled='/sys/module/apparmor/parameters/enabled'):
    info = sh(['docker', 'info', '--format', '{{json .SecurityOptions}}'],
              capture_output=True, text=True, check=True).stdout
    if 'name=seccomp,profile=builtin' not in info:
        raise RuntimeError('daemon builtin seccomp not active')
    if 'name=apparmor' not in info:
        raise RuntimeError('daemon AppArmor not active')
    try:
        if Path(apparmor_enabled).read_text().strip() != 'Y':
            raise RuntimeError('host AppArmor disabled')
    except OSError as e:
        raise RuntimeError(f'cannot confirm host AppArmor: {e}')
    img = sh(['docker', 'image', 'inspect', '--format', '{{.Id}}', IMAGE_ID],
             capture_output=True, text=True, check=True).stdout.strip()
    if img != IMAGE_ID:
        raise RuntimeError('image identity mismatch')


def verify_probe(out: str):
    """Parse in-container proof; raise on any deviation."""
    def f(k):
        m = re.search(rf'^{k}:\s*(\S+)', out, re.M)
        if not m: raise RuntimeError(f'probe missing {k}')
        return m.group(1)
    if f('Seccomp') != '2': raise RuntimeError('seccomp filter not active')
    for k in ('CapInh', 'CapPrm', 'CapEff', 'CapBnd', 'CapAmb'):
        if int(f(k), 16) != 0: raise RuntimeError(f'{k} nonzero')
    if f('NoNewPrivs') != '1': raise RuntimeError('no_new_privs off')
    if f('Uid') != '1000': raise RuntimeError('not uid 1000')
    attr = out.split('==ATTR')[1].split('==MNT')[0]
    if 'docker-default' not in attr: raise RuntimeError('AppArmor profile not docker-default')
    mnt = out.split('==MNT')[1].split('==NET')[0]
    mounts = {}
    for l in mnt.strip().splitlines():
        p = l.split(); mounts[p[4]] = (p[5].split(','), p[p.index('-') + 1])
    if 'ro' not in mounts.get('/', ([], ''))[0]: raise RuntimeError('rootfs writable')
    if 'ro' not in mounts.get('/inputs', ([], ''))[0]: raise RuntimeError('/inputs not ro')
    w = mounts.get('/work')
    if not w or w[1] != 'tmpfs' or not {'rw', 'nosuid', 'nodev'} <= set(w[0]):
        raise RuntimeError('/work not nosuid,nodev tmpfs')
    if any('docker.sock' in k for k in mounts): raise RuntimeError('docker socket mounted')
    nets = out.split('==NET')[1].split()
    if set(nets) - {'lo'}: raise RuntimeError(f'network interfaces present: {nets}')


SESSION_IDLE_PAYLOAD = ('/bin/sh', '-c', 'trap "exit 0" TERM INT; while :; do sleep 60 & wait $!; done')


def expected_session_cmd(name, inputs, work_size='4g', cpus='2', memory='4g', pids='128'):
    """The ONLY permitted detached session container argv shape."""
    base = expected_cmd(name, inputs, work_size=work_size, cpus=cpus, memory=memory, pids=pids, payload=SESSION_IDLE_PAYLOAD)
    return base[:2] + ['-d'] + base[2:]


def validate_session_cmd(cmd, name, inputs):
    if cmd != expected_session_cmd(name, inputs):
        raise ValueError('session argv differs from exact allowlist')
    if not Path(inputs).is_dir():
        raise FileNotFoundError(inputs)


def _exec(cmd, name, timeout, sh):
    try:
        r = sh(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except subprocess.TimeoutExpired:
        sh(['docker', 'kill', name], capture_output=True)
        sh(['docker', 'rm', '-f', name], capture_output=True)  # container only, never evidence
        return 124, ''


def _exec_capture(cmd, name, timeout, sh):
    try:
        r = sh(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, getattr(r, 'stderr', '') or ''
    except subprocess.TimeoutExpired:
        sh(['docker', 'kill', name], capture_output=True)
        sh(['docker', 'rm', '-f', name], capture_output=True)  # container only, never evidence
        return 124, '', 'timeout expired'


def run(phase, inputs, payload, budget, ledger=LEDGER, sh=subprocess.run):
    """Sole single-shot execution path: preflight -> reserve -> probe -> payload; ledger closed in finally."""
    preflight(sh)
    rid = reserve(ledger, phase, budget)
    t0 = time.monotonic()
    try:
        pname = f'cf119-probe-{rid[:12]}'
        pc = expected_cmd(pname, inputs, payload=PROBE)
        validate_cmd(pc, pname, inputs, PROBE)
        rc, out = _exec(pc, pname, 30, sh)
        if rc != 0: raise RuntimeError('probe failed')
        verify_probe(out)
        name = f'cf119-{rid[:12]}'
        cmd = expected_cmd(name, inputs, payload=payload)
        validate_cmd(cmd, name, inputs, payload)
        return _exec(cmd, name, max(1.0, budget - (time.monotonic() - t0)), sh)
    finally:
        _append(ledger, {'ev': 'end', 'id': rid, 'elapsed': round(time.monotonic() - t0, 3)})


def run_session(phase, inputs, callback, budget, ledger=LEDGER, sh=subprocess.run):
    """Host-orchestrated confined session: preserves /work tmpfs across docker exec steps while keeping trusted state on host."""
    preflight(sh)
    rid = reserve(ledger, phase, budget)
    t0 = time.monotonic()
    name = f'cf119-sess-{rid[:12]}'
    start_cmd = expected_session_cmd(name, inputs)
    validate_session_cmd(start_cmd, name, inputs)
    started = False
    try:
        rc, _ = _exec(start_cmd, name, 30, sh)
        if rc != 0:
            raise RuntimeError('session container start failed')
        started = True
        rc_p, out_p = _exec(['docker', 'exec', name, *PROBE], name, 30, sh)
        if rc_p != 0:
            raise RuntimeError('probe failed')
        verify_probe(out_p)
        rc_t, _ = _exec(['docker', 'exec', name, '/bin/mkdir', '-p', '/work/tmp'], name, 10, sh)
        if rc_t != 0:
            raise RuntimeError('workspace tmp init failed')

        def exec_step(argv, step_budget):
            rem = budget - (time.monotonic() - t0)
            if rem <= 0:
                sh(['docker', 'kill', name], capture_output=True)
                sh(['docker', 'rm', '-f', name], capture_output=True)
                return 124, '', 'session budget expired'
            timeout = max(0.1, min(float(step_budget), rem))
            return _exec_capture(['docker', 'exec', name, *argv], name, timeout, sh)

        return callback(exec_step)
    finally:
        if started:
            sh(['docker', 'kill', name], capture_output=True)
            sh(['docker', 'rm', '-f', name], capture_output=True)
        _append(ledger, {'ev': 'end', 'id': rid, 'elapsed': round(time.monotonic() - t0, 3)})


if __name__ == '__main__':
    sys.exit('import and call run(); no standalone execution')
