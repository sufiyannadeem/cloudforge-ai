import importlib.util, subprocess, tempfile, unittest
from pathlib import Path
from types import SimpleNamespace as NS
P = Path(__file__).resolve().parents[2] / 'scripts/ci/batch119-isolated-launcher.py'
s = importlib.util.spec_from_file_location('l', P); L = importlib.util.module_from_spec(s); s.loader.exec_module(L)

GOOD = """Uid:\t1000\t1000\t1000\t1000
NoNewPrivs:\t1
Seccomp:\t2
CapInh:\t0000000000000000
CapPrm:\t0000000000000000
CapEff:\t0000000000000000
CapBnd:\t0000000000000000
CapAmb:\t0000000000000000
==ATTR
docker-default (enforce)
==MNT
1 0 0:1 / / ro,relatime - overlay overlay rw
2 1 0:2 / /inputs ro,relatime - ext4 /dev/x rw
3 1 0:3 / /work rw,nosuid,nodev - tmpfs tmpfs rw
==NET
lo
"""
INFO_OK = '["name=apparmor","name=seccomp,profile=builtin"]'

def fake(info=INFO_OK, img=L.IMAGE_ID, probe=GOOD, log=None, hang=False):
    def sh(cmd, **kw):
        if log is not None: log.append(cmd)
        if cmd[:2] == ['docker', 'info']: return NS(returncode=0, stdout=info)
        if cmd[:3] == ['docker', 'image', 'inspect']: return NS(returncode=0, stdout=img + '\n')
        if cmd[:2] in (['docker', 'kill'], ['docker', 'rm']): return NS(returncode=0, stdout='')
        if hang and L.IMAGE_ID in cmd and 'cat /proc' not in ' '.join(cmd):
            raise subprocess.TimeoutExpired(cmd, 1)
        return NS(returncode=0, stdout=probe)
    return sh

class T(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp()); self.led = self.d / 'led'; self.inp = str(self.d)
        self.aa = self.d / 'aa'; self.aa.write_text('Y\n')
    def run_(self, **k):
        sh = fake(**k)
        L.preflight(sh, str(self.aa))
        return L.run('p', self.inp, ['/bin/true'], 100, self.led, sh)
    def test_pass(self):
        L.preflight(fake(), str(self.aa))
        self.assertEqual(self.run_(), (0, GOOD))
    def test_no_seccomp(self):
        with self.assertRaises(RuntimeError): L.preflight(fake(info='["name=apparmor"]'), str(self.aa))
    def test_no_apparmor_daemon(self):
        with self.assertRaises(RuntimeError): L.preflight(fake(info='["name=seccomp,profile=builtin"]'), str(self.aa))
    def test_apparmor_host_off(self):
        self.aa.write_text('N\n')
        with self.assertRaises(RuntimeError): L.preflight(fake(), str(self.aa))
    def test_image_mismatch(self):
        with self.assertRaises(RuntimeError): L.preflight(fake(img='sha256:bad'), str(self.aa))
    def test_probe_rejections(self):
        for a, b in [('Seccomp:\t2', 'Seccomp:\t0'), ('CapEff:\t0000000000000000', 'CapEff:\t00000000a80425fb'),
                     ('NoNewPrivs:\t1', 'NoNewPrivs:\t0'), ('Uid:\t1000', 'Uid:\t0'),
                     ('docker-default', 'unconfined'), ('/ ro,', '/ rw,'), ('/inputs ro,', '/inputs rw,'),
                     ('rw,nosuid,nodev - tmpfs', 'rw - tmpfs'), ('lo\n', 'lo\neth0\n'),
                     ('3 1 0:3', '9 1 0:9 / /run/docker.sock rw - tmpfs t rw\n3 1 0:3')]:
            with self.subTest(b), self.assertRaises(RuntimeError): L.verify_probe(GOOD.replace(a, b))
    def test_payload_blocked_when_probe_bad(self):
        log = []
        with self.assertRaises(RuntimeError): self.run_(probe=GOOD.replace('Seccomp:\t2', 'Seccomp:\t0'), log=log)
        self.assertFalse(any(c[:2] == ['docker', 'run'] and '/bin/true' in c for c in log))
    def test_allowlist_exact(self):
        n = 'x'; ok = L.expected_cmd(n, self.inp, payload=['/bin/true']); L.validate_cmd(ok, n, self.inp, ['/bin/true'])
        for bad in (ok + ['--privileged'], ok[:3] + ['--cap-add', 'ALL'] + ok[3:],
                    [a.replace('none', 'host') for a in ok], [a.replace('apparmor=docker-default', 'apparmor=unconfined') for a in ok],
                    [a.replace(':ro', '') for a in ok], [a for a in ok if a != '--read-only'],
                    [a.replace(L.IMAGE_ID, 'alpine:latest') for a in ok]):
            with self.assertRaises(ValueError): L.validate_cmd(bad, n, self.inp, ['/bin/true'])
    def test_timeout_cleanup(self):
        log = []
        rc, _ = self.run_(hang=True, log=log)
        self.assertEqual(rc, 124)
        self.assertTrue(any(c[:2] == ['docker', 'kill'] for c in log) and any(c[:2] == ['docker', 'rm'] for c in log))
    def test_budget_and_crash_accounting(self):
        L._append(self.led, {'ev': 'start', 'id': 'orph', 'phase': 'x', 'reserved': 500.0, 't': 0})  # crashed run
        self.assertAlmostEqual(L.cumulative(self.led), L.PRIOR_SECONDS + 500.0)
        with self.assertRaises(RuntimeError): L.reserve(self.led, 'y', 100.0)  # 571.3-500 < 100
        L.reserve(self.led, 'z', 70.0)
    def test_corrupt_ledger_fails_closed(self):
        self.led.write_text('{bad\n')
        with self.assertRaises(ValueError): L.cumulative(self.led)
    def test_evidence_dir_not_reused(self):
        with self.assertRaises(ValueError): L.verify_evidence_dir(self.d)
unittest.main() if __name__ == '__main__' else None
