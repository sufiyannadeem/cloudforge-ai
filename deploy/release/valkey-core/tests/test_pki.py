import shutil
import json,os,subprocess,sys,tempfile,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1];PKIPY=str(D/'pki.py');FAKE=str(D/'tests/fakecli.sh')
def vh(ca,crt,host):return subprocess.run(['openssl','verify','-CAfile',str(ca),'-verify_hostname',host,str(crt)],capture_output=True).returncode
def private_fixture_directory():
    for directory in (tempfile.gettempdir(), '/dev/shm', '/var/tmp'):
        root=Path(directory).resolve()
        if not root.is_dir() or any((parent/'.git').exists() for parent in (root,*root.parents)):
            continue
        try:
            return tempfile.TemporaryDirectory(prefix='cloudforge-pki-',dir=root)
        except OSError:
            continue
    raise RuntimeError('No writable temporary directory outside a Git work tree')


class PKI(unittest.TestCase):
    def setUp(s):
        s.t=private_fixture_directory()
        s.addCleanup(s.t.cleanup)
        s.fake = str(Path(s.t.name) / 'fakecli.sh')
        shutil.copyfile(FAKE, s.fake)
        Path(s.fake).chmod(0o700)
        s.st=Path(s.t.name)/'st';s.log=Path(s.t.name)/'log'
        pw=Path(s.t.name)/'pw';pw.write_text('correct-horse-battery-staple-123');os.chmod(pw,0o600)
        s.env={**os.environ,'PKI_CA_PASSPHRASE_FILE':str(pw),'FAKE_LOG':str(s.log)}
        result=s.pki('init')
        s.assertEqual(result.returncode,0,result.stderr)
        for r in('server','client-server','client-repo-server','client-application-controller','probe'):assert s.pki('issue',r).returncode==0,r
    def pki(s,*a,env=None,test_cli=None):
        command = [sys.executable, '-I', PKIPY, str(s.st), *a]
        if test_cli is not None:
            command = [
                sys.executable, '-I', '-c',
                "import runpy,sys; p,c=sys.argv[1:3]; sys.argv=[p,*sys.argv[3:]]; runpy.run_path(p)['main'](test_cli=c)",
                PKIPY, test_cli, str(s.st), *a
            ]
        return subprocess.run(command,capture_output=True,text=True,env=env or s.env)
    def fin(s,cmd='finalize',**e):return s.pki(cmd,test_cli=s.fake,env={**s.env,**e}) if cmd=='finalize' else s.pki(cmd,'client-server',test_cli=s.fake,env={**s.env,**e})
    def state(s):return json.loads((s.st/'state.json').read_text())
    def cur(s,role,gen=None):
        st=s.state();g=gen or st['generation'];return s.st/'identities'/role/[e for e in st['issued'][role] if e['generation']==g][-1]['version']
    def test_distinct_keys_modes_and_encrypted_ca(s):
        keys={subprocess.run(['openssl','pkey','-in',str(s.cur(r)/'tls.key'),'-pubout'],capture_output=True,text=True).stdout for r in os.listdir(s.st/'identities')};s.assertEqual(len(keys),5)
        s.assertIn('ENCRYPTED',(s.st/'ca/gen-1/ca.key').read_text())
        r=subprocess.run(['openssl','pkey','-in',str(s.st/'ca/gen-1/ca.key'),'-noout','-passin','pass:wrong'],capture_output=True);s.assertNotEqual(r.returncode,0)
    def test_requires_passphrase_file_and_mode(s):
        e={k:v for k,v in s.env.items() if k!='PKI_CA_PASSPHRASE_FILE'};s.assertNotEqual(s.pki('issue','probe',env=e).returncode,0)
        os.chmod(s.env['PKI_CA_PASSPHRASE_FILE'],0o644);s.assertNotEqual(s.pki('issue','probe').returncode,0)
    def test_server_hostnames_and_mismatch_rejected(s):
        d=s.cur('server')
        for h in('argocd-redis','argocd-redis.argocd.svc','argocd-redis.argocd.svc.cluster.local'):s.assertEqual(vh(d/'ca.crt',d/'tls.crt',h),0,h)
        for h in('evil-redis','argocd-redis.other.svc'):s.assertNotEqual(vh(d/'ca.crt',d/'tls.crt',h),0,h)
    def test_eku_separation(s):
        sv=subprocess.run(['openssl','x509','-in',str(s.cur('server')/'tls.crt'),'-noout','-ext','extendedKeyUsage'],capture_output=True,text=True).stdout
        cl=subprocess.run(['openssl','x509','-in',str(s.cur('client-server')/'tls.crt'),'-noout','-ext','extendedKeyUsage'],capture_output=True,text=True).stdout
        s.assertIn('Server Authentication',sv);s.assertNotIn('Client',sv);s.assertIn('Client Authentication',cl);s.assertNotIn('Server',cl)
    def test_lifetime_cap_state_perms_and_git_tree(s):
        s.assertNotEqual(s.pki('issue','probe','--days','91').returncode,0)
        os.chmod(s.st,0o755);s.assertNotEqual(s.pki('status').returncode,0);os.chmod(s.st,0o700)
        r=subprocess.run([sys.executable,'-I',PKIPY,str(D.parents[1]/'pki-state'),'init'],capture_output=True,text=True,env=s.env);s.assertNotEqual(r.returncode,0);s.assertIn('git',r.stderr)
    def test_stage_keeps_old_trust_until_finalize(s):
        old=s.cur('client-server');oldca=(s.st/'ca/gen-1/ca.crt').read_text()
        s.assertEqual(s.pki('rotate-ca').returncode,0);tr=(s.st/'trust/ca.crt').read_text()
        s.assertIn(oldca,tr);s.assertEqual(tr.count('BEGIN CERTIFICATE'),2);s.assertTrue((s.st/'ca/gen-1').exists());s.assertEqual(s.state()['generation'],1)
        s.assertNotEqual(s.pki('issue','probe').returncode,0)  # no issuance mid-rotation
    def test_finalize_enforces_and_proves_old_rejection(s):
        old=s.cur('client-server');oc=(old/'tls.crt').read_text()
        s.assertEqual(s.pki('rotate-ca').returncode,0);r=s.fin();s.assertEqual(r.returncode,0,r.stderr)
        st=s.state();s.assertEqual(st['generation'],2);s.assertNotIn('pending',st);s.assertEqual(os.listdir(s.st/'ca'),['gen-2'])
        s.assertEqual((s.st/'trust/ca.crt').read_text(),(s.st/'ca/gen-2/ca.crt').read_text())
        s.assertFalse(old.exists())
        log=s.log.read_text();s.assertIn('CONFIG SET tls-ca-cert-file',log);s.assertIn('CLIENT KILL TYPE normal',log);s.assertIn('CLIENT KILL TYPE pubsub',log)
        new=s.cur('client-server');ca=s.st/'trust/ca.crt'
        s.assertEqual(subprocess.run(['openssl','verify','-CAfile',str(ca),str(new/'tls.crt')],capture_output=True).returncode,0)
        f=Path(s.t.name)/'old.crt';f.write_text(oc);s.assertNotEqual(subprocess.run(['openssl','verify','-CAfile',str(ca),str(f)],capture_output=True).returncode,0)
    def test_kill_failure_never_restores_old_trust_and_is_recoverable(s):
        s.pki('rotate-ca');newca=(s.st/'ca/gen-2/ca.crt').read_bytes();oldca=(s.st/'ca/gen-1/ca.crt').read_text()
        r=s.fin(FAKE_FAIL_KILL='1');s.assertNotEqual(r.returncode,0)
        s.assertEqual((s.st/'trust/ca.crt').read_bytes(),newca);s.assertNotIn(oldca,(s.st/'trust/ca.crt').read_text())
        s.assertEqual(s.state()['generation'],1);s.assertEqual(s.state()['pending']['phase'],'enforcement_failed')
        r=s.fin();s.assertEqual(r.returncode,0,r.stderr);s.assertEqual(s.state()['generation'],2)
    def test_unrelated_connection_failure_is_not_rejection(s):
        s.assertEqual(s.pki('rotate-ca').returncode, 0)
        r = s.fin(FAKE_CONNECTION_FAILURE='1')
        s.assertNotEqual(r.returncode, 0)
        s.assertIn('old-CA rejection could not be established', r.stderr)
        s.assertEqual(s.state()['generation'], 1)
        s.assertEqual(s.state()['pending']['phase'], 'enforcement_failed')
        s.assertTrue((s.st/'ca/gen-1').exists())
        s.assertEqual(
            (s.st/'trust/ca.crt').read_bytes(),
            (s.st/'ca/gen-2/ca.crt').read_bytes()
        )

    def test_unenforced_server_fails_closed(s):
        s.pki('rotate-ca');r=s.fin(FAKE_ACCEPT_ALL='1');s.assertNotEqual(r.returncode,0);s.assertIn('old-CA certificate still accepted',r.stderr)
        s.assertEqual((s.st/'trust/ca.crt').read_bytes(),(s.st/'ca/gen-2/ca.crt').read_bytes());s.assertEqual(s.state()['generation'],1)
    def test_emergency_revoke_failure_never_restores_compromised_trust(s):
        oldca=(s.st/'ca/gen-1/ca.crt').read_text();r=s.fin('revoke',FAKE_FAIL_KILL='1');s.assertNotEqual(r.returncode,0)
        s.assertNotIn(oldca,(s.st/'trust/ca.crt').read_text());s.assertEqual(s.state()['pending']['phase'],'enforcement_failed')
    def test_revoke_is_stage_plus_finalize(s):
        r=s.fin('revoke');s.assertEqual(r.returncode,0,r.stderr);s.assertEqual(s.state()['generation'],2);s.assertEqual(os.listdir(s.st/'ca'),['gen-2'])
    def test_stage_failure_discards_and_keeps_current(s):
        os.chmod(s.env['PKI_CA_PASSPHRASE_FILE'],0o600)
        e={**s.env,'PATH':'/nonexistent'};r=s.pki('rotate-ca',env=e);s.assertNotEqual(r.returncode,0);s.assertEqual(s.state()['generation'],1);s.assertNotIn('pending',s.state())
    def test_no_private_keys_committed(s):
        r=subprocess.run(['git','ls-files','--','*.key','*.pem'],capture_output=True,text=True,cwd=D);s.assertEqual(r.stdout.strip(),'')
if __name__=='__main__':unittest.main()
