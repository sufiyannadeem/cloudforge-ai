"""REAL CA rotation / revocation against the exact final Valkey image (real mTLS server, real valkey-cli). Needs docker + cloudforge-valkey-core:final (loaded in the hosted release job); part of the mandatory run."""
import json,os,secrets,stat,subprocess,sys,tempfile,time,unittest,yaml,pytest
from pathlib import Path
D=Path(__file__).resolve().parents[1];IMG=os.environ.get('VALKEY_TEST_IMAGE', 'cloudforge-valkey-core:final')
def sh(*a,env=None):return subprocess.run(list(a),capture_output=True,text=True,env=env)
class Real(unittest.TestCase):
    def setUp(s):
        os.makedirs(os.path.expanduser('~/.cache'),exist_ok=True);s.t=tempfile.TemporaryDirectory(dir=os.path.expanduser('~/.cache'));s.root=Path(s.t.name);os.chmod(s.root,0o700);s.st=s.root/'pki';s.pw=secrets.token_hex(16)
        pf=s.root/'pw';pf.write_text(secrets.token_hex(24));os.chmod(pf,0o600);s.env={**os.environ,'PKI_CA_PASSPHRASE_FILE':str(pf)};s.name='vkrot-'+secrets.token_hex(3);s.net=s.name+'-net';s.assertEqual(sh('docker','network','create','--internal',s.net).returncode,0)
        s.args=[s.pw if x=='$(REDIS_PASSWORD)' else x for d in yaml.safe_load_all((D.parent/'argocd/manifests.yaml').read_text()) if d and d['kind']=='Deployment' and d['metadata'].get('labels',{}).get('app.kubernetes.io/component')=='redis' for x in d['spec']['template']['spec']['containers'][0]['args']]
        s.args[s.args.index('--tls-ca-cert-file')+1]='/trust/ca.crt'
        w=s.root/'cli.sh';w.write_text(f'#!/bin/sh\nexec docker run --rm --user {os.getuid()}:{os.getgid()} --network {s.net} -v {s.st}:{s.st}:ro -e REDISCLI_AUTH={s.pw} --entrypoint /usr/bin/valkey-cli {IMG} "$@"\n');os.chmod(w,0o700);s.cli=str(w)
        s.pki('init')
        for r in('server','client-server','client-repo-server','client-application-controller','probe'):s.assertEqual(s.pki('issue',r).returncode,0)
    def tearDown(s):sh('docker','rm','-f',s.name);sh('docker','network','rm',s.net);s.t.cleanup()
    def pki(s,*a):
        return sh(
            sys.executable, '-I', '-c',
            "import runpy,sys; p,c=sys.argv[1:3]; sys.argv=[p,*sys.argv[3:]]; runpy.run_path(p)['main'](test_cli=c)",
            str(D/'pki.py'), s.cli, str(s.st), *a,
            '--host', 'argocd-redis',
            '--server-ca-path', '/trust/ca.crt',
            env=s.env
        )
    def state(s):return json.loads((s.st/'state.json').read_text())
    def ident(s,role,gen=None):
        st=s.state();e=[x for x in st['issued'][role] if x['generation']==(gen or st['generation'])][-1];return s.st/'identities'/role/e['version']
    def start(s):
        sh('docker','rm','-f',s.name);srv=s.ident('server',(s.state().get('pending') or {}).get('to'))
        r=sh('docker','run','-d','--name',s.name,'--network',s.net,'--network-alias','argocd-redis','--user',f'{os.getuid()}:{os.getgid()}','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--tmpfs','/data:rw,noexec,nosuid,size=16m','-w','/data','-v',f'{srv}:/app/config/redis-tls:ro','-v',f'{s.st/"trust"}:/trust:ro',IMG,*s.args);s.assertEqual(r.returncode,0,r.stderr);time.sleep(3)
    def ping(s,role,gen=None,trust=None):
        d=s.ident(role,gen);r=sh(s.cli,'--tls','--cacert',str(trust or s.st/'trust/ca.crt'),'--cert',str(d/'tls.crt'),'--key',str(d/'tls.key'),'-h','argocd-redis','-p','6380','PING');return 'PONG' in r.stdout
    def test_rotation_then_old_rejected_by_real_server(s):
        s.start();s.assertTrue(s.ping('client-server'),'baseline mTLS ping');o=s.ident('client-server');s.keep=s.root/'k1';s.keep.mkdir()
        for f in('tls.crt','tls.key'):(s.keep/f).write_bytes((o/f).read_bytes())
        old=s.state()['generation']
        s.assertEqual(s.pki('rotate-ca').returncode,0);s.start()   # roll server onto gen-2 identity; trust = old+new
        s.assertTrue(s.ping('client-server',old));s.assertTrue(s.ping('client-server',old+1))
        r=s.pki('finalize');s.assertEqual(r.returncode,0,r.stderr);s.assertEqual(s.state()['generation'],old+1)
        s.assertTrue(s.ping('client-server'))
        r=sh(s.cli,'--tls','--cacert',str(s.st/'trust/ca.crt'),'--cert',str(s.keep/'tls.crt'),'--key',str(s.keep/'tls.key'),'-h','argocd-redis','-p','6380','PING');s.assertNotIn('PONG',r.stdout)
        # the real server must now reject a client certificate issued by the revoked CA
    def test_revocation_failure_never_restores_compromised_trust(s):
        s.start();oldca=(s.st/'ca/gen-1/ca.crt').read_text();oldid=s.ident('client-server');keep=s.root/'keep';keep.mkdir()
        for f in('tls.crt','tls.key'):(keep/f).write_bytes((oldid/f).read_bytes())
        s.assertEqual(s.pki('rotate-ca').returncode,0);s.start()
        w=Path(s.cli).read_text();Path(s.cli).write_text(w.replace('exec docker','case "$*" in *"CLIENT KILL"*) exit 1;; esac\nexec docker',1))   # CLIENT KILL fails => enforcement failure
        r=s.pki('revoke','client-server');s.assertNotEqual(r.returncode,0)
        s.assertNotIn(oldca,(s.st/'trust/ca.crt').read_text());s.assertEqual(s.state()['pending']['phase'],'enforcement_failed')
        r=sh(s.cli,'--tls','--cacert',str(s.st/'trust/ca.crt'),'--cert',str(keep/'tls.crt'),'--key',str(keep/'tls.key'),'-h','argocd-redis','-p','6380','PING');s.assertNotIn('PONG',r.stdout)   # compromised identity stays rejected
if __name__=='__main__':unittest.main()
