import pytest,copy,hashlib,json,os,re,subprocess,sys,tempfile,unittest,yaml
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
from manifest_audit import audit
EV=Path(os.path.expanduser('~/.local/share/cloudforge-batch-11-9-evidence'))
def render():
    """The first-party reviewed, committed manifests (rendered once from the hash-pinned chart through the mandatory post-renderer)."""
    return (D.parent/'argocd/manifests.yaml').read_text()
HAVE_EV=EV.exists()
class Manifest(unittest.TestCase):
    @classmethod
    def setUpClass(c):c.text=render();c.docs=[d for d in yaml.safe_load_all(c.text) if d]
    def mutate(s,f):
        docs=copy.deepcopy(s.docs);f(docs);return audit(yaml.safe_dump_all(docs))
    def red(s,docs):return [d for d in docs if d['kind']=='Deployment' and d['metadata'].get('labels',{}).get('app.kubernetes.io/component')=='redis'][0]['spec']['template']['spec']['containers'][0]
    def test_clean(s):s.assertEqual(audit(s.text),[])
    def test_rejects_plaintext_port(s):s.assertTrue(s.mutate(lambda d:s.red(d)['args'].__setitem__(s.red(d)['args'].index('--port')+1,'6379')))
    def test_rejects_no_mtls(s):s.assertTrue(s.mutate(lambda d:(lambda a:a.__setitem__(a.index('--tls-auth-clients')+1,'no'))(s.red(d)['args'])))
    def test_rejects_extra_module(s):s.assertTrue(s.mutate(lambda d:s.red(d)['args'].extend(['--loadmodule','/x/evil.so'])))
    def test_rejects_module_enable(s):s.assertTrue(s.mutate(lambda d:(lambda a:a.__setitem__(a.index('--enable-module-command')+1,'yes'))(s.red(d)['args'])))
    def test_rejects_no_password(s):s.assertTrue(s.mutate(lambda d:(lambda a:a.__setitem__(a.index('--requirepass')+1,''))(s.red(d)['args'])))
    def test_rejects_insecure_probe(s):s.assertTrue(s.mutate(lambda d:s.red(d)['readinessProbe']['exec']['command'].__setitem__(2,'valkey-cli --tls --insecure ping')))
    def test_rejects_redis_cli_probe(s):s.assertTrue(s.mutate(lambda d:s.red(d)['livenessProbe']['exec']['command'].__setitem__(2,'redis-cli -a x ping')))
    def test_rejects_unpinned_image(s):s.assertTrue(s.mutate(lambda d:s.red(d).__setitem__('image','ghcr.io/x/valkey-core:latest')))
    def test_rejects_privileged(s):s.assertTrue(s.mutate(lambda d:s.red(d)['securityContext'].__setitem__('readOnlyRootFilesystem',False)))
    def test_rejects_shared_client_cert(s):
        def f(docs):
            for d in docs:
                if d['kind'] in('Deployment','StatefulSet') and d['metadata'].get('labels',{}).get('app.kubernetes.io/name')=='argocd-repo-server':
                    for v in d['spec']['template']['spec']['volumes']:
                        if v['name']=='redis-client-tls':v['secret']['secretName']='argocd-redis-client-server'
        s.assertTrue(s.mutate(f))
    def test_rejects_skip_verify(s):
        def f(docs):
            for d in docs:
                if d['kind']=='Deployment' and d['metadata'].get('labels',{}).get('app.kubernetes.io/name')=='argocd-server':d['spec']['template']['spec']['containers'][0]['args'].append('--redis-insecure-skip-tls-verify')
        s.assertTrue(s.mutate(f))
    @pytest.mark.workstation
    def test_certificate_hostname(s):
        P=EV/'implementation-01/testpki'
        ok=subprocess.run(['openssl','verify','-CAfile',str(P/'ca.crt'),'-verify_hostname','r-argocd-redis',str(P/'server.crt')],capture_output=True)
        bad=subprocess.run(['openssl','verify','-CAfile',str(P/'ca.crt'),'-verify_hostname','r-argocd-redis',str(P/'wronghost.crt')],capture_output=True)
        s.assertEqual(ok.returncode,0);s.assertNotEqual(bad.returncode,0)
class Image(unittest.TestCase):
    def test_lock_exact_and_no_stunnel(s):
        L=json.load(open(D/'apk-lock.json'));ids=sorted(a['id'] for a in L['apks'])
        s.assertEqual(ids,['busybox-1.37.0-r32','busybox-binsh-1.37.0-r32','libcrypto3-3.5.10-r0','libssl3-3.5.10-r0','ssl_client-1.37.0-r32','valkey-9.0.8-r0','valkey-cli-9.0.8-r0','valkey-tls-9.0.8-r0','zlib-1.4-r0'])
        s.assertFalse(any('stunnel' in a['id'] or 'redis' in a['id'] for a in L['apks']))
    def test_reproducible_build_and_tamper(s):
        out=[]
        for _ in range(2):
            with tempfile.TemporaryDirectory(dir=os.environ.get('VALKEY_EVIDENCE_ROOT')) as t:
                r=subprocess.run([sys.executable,'-I',str(D/'build_image.py'),str(D/'apk-lock.json'),t+'/o'],capture_output=True,text=True,check=True);out.append(json.loads(r.stdout)['manifest_digest'])
        s.assertEqual(out[0],out[1]);s.assertEqual(out[0],'sha256:d0aafee80d9260dd3c0b1c02083dbf14465599eb50cbdd3023c4cd4cf34cafa6')
        L=json.load(open(D/'apk-lock.json'));L['apks'][0]['sha256']='0'*64
        with tempfile.TemporaryDirectory() as t:
            Path(t,'l.json').write_text(json.dumps(L));r=subprocess.run([sys.executable,'-I',str(D/'build_image.py'),t+'/l.json',t+'/o'],capture_output=True,text=True)
            s.assertNotEqual(r.returncode,0)
@pytest.mark.workstation
class BlockedClientApplicability(unittest.TestCase):
    """GHSA-3885-pq5f-788j (client-eviction UAF while a blocked client's command is re-executed): vulnerable <=9.0.7, fixed 9.0.8.
    Audits the hash-pinned 9.0.8 source: the fix flag must exist and evictClients must skip clients still processing a command."""
    SRC=EV/'core-redis-acquisition-05/valkey-9.0.8.tar.gz'
    def files(s):
        import tarfile
        t=tarfile.open(s.SRC);return {n:t.extractfile('valkey-9.0.8/src/'+n).read().decode() for n in('networking.c','server.c','server.h','blocked.c')}
    def test_source_hash_pinned(s):s.assertEqual(hashlib.sha256(s.SRC.read_bytes()).hexdigest(),'bd14f6fb0ee8d5c0e7e78073ef9cb24168bddebbe1b0fbf057e1b8d4f342b585')
    def test_fix_present(s):
        f=s.files()
        s.assertIn('processing_command',f['server.h']);s.assertIn('c->flag.processing_command && c != server.current_client',f['networking.c'])
        s.assertIn('processCommandAndResetClient',f['blocked.c'])  # blocked re-execution goes through the guarded entry point
        s.assertIn('c->flag.processing_command = 1',f['networking.c'])
    def test_pinned_runtime_version_is_fixed(s):
        L=json.load(open(D/'apk-lock.json'));s.assertIn('valkey-9.0.8-r0',[a['id'] for a in L['apks']])
    def test_client_eviction_disabled_by_manifest(s):a=render();s.assertRegex(a,r'--maxmemory-clients\s*\n?\s*-?\s*["\']?0')
if __name__=='__main__':unittest.main()
