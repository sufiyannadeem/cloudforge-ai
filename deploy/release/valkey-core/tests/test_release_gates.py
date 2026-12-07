import pytest,copy,hashlib,json,os,shutil,socket,ssl,subprocess,sys,tarfile,tempfile,unittest
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
import fetch_inputs,license_gate
EV=Path(os.environ.get('VALKEY_EVIDENCE_ROOT') or os.path.expanduser('~/.local/share/cloudforge-batch-11-9-evidence'));LOCK=json.load(open(D/'apk-lock.json'))
BUNDLE=EV/'base-source-01/bundle' if (EV/'base-source-01/bundle').exists() else EV
RAW=(EV/'trivy-valkey-scan.json') if (EV/'trivy-valkey-scan.json').is_file() else D.parents[1]/'readiness/batch-11-10-valkey-final-trivy-all-severity.json'
def gate(man=None,notice=None,scan=RAW,bundle=BUNDLE):
    return license_gate.check(LOCK,man or json.load(open(D/'base-source-manifest.json')),notice if notice is not None else open(D/'NOTICE.txt').read(),bundle,scan)
HAVE=EV.exists()
@pytest.mark.workstation
class Fetch(unittest.TestCase):
    def fake(s,tamper=None):
        data={};
        for a in LOCK['apks']:data[a['id']]=Path(fetch_inputs.__dict__['rel'] and str(EV/fetch_inputs.rel(a['path']))).read_bytes()
        def f(u):
            i=u.rsplit('/',1)[1][:-4]
            if '/community/' in u and i in data and tamper!='x':raise OSError('404')  # served from main in fake
            if i==tamper:return b'evil'
            return data[i]
        return f
    def layer(s,l):return (EV/'implementation-01/base-layer.tar').read_bytes()
    def test_acquire_verifies_and_is_relocatable(s):
        with tempfile.TemporaryDirectory() as t:
            n=fetch_inputs.acquire(LOCK,t,s.fake(),s.layer);s.assertLessEqual(n,2*len(LOCK['apks']))
            for a in LOCK['apks']:s.assertEqual(hashlib.sha256((Path(t)/fetch_inputs.rel(a['path'])).read_bytes()).hexdigest(),a['sha256'])
    def test_hash_mismatch_aborts(s):
        with tempfile.TemporaryDirectory() as t,s.assertRaises(SystemExit):fetch_inputs.acquire(LOCK,t,s.fake('valkey-9.0.8-r0'),s.layer)
    def test_wrong_base_layer_aborts(s):
        with tempfile.TemporaryDirectory() as t,s.assertRaises(SystemExit):fetch_inputs.acquire(LOCK,t,s.fake(),lambda l:b'x')
    def test_host_allowlist_and_traversal(s):
        with s.assertRaises((SystemExit, ValueError)):fetch_inputs.http_get('https://evil.example/x.apk')
        with s.assertRaises((SystemExit, ValueError)):fetch_inputs.http_get('http://dl-cdn.alpinelinux.org/x.apk')
        with s.assertRaises(SystemExit):fetch_inputs.rel('../etc/passwd')
@pytest.mark.workstation
class License(unittest.TestCase):
    def test_clean(s):s.assertEqual(gate(),[])
    def test_missing_origin(s):
        m=json.load(open(D/'base-source-manifest.json'));m['packages']=[p for p in m['packages'] if p['origin']!='busybox'];s.assertTrue(any('busybox' in x for x in gate(m)))
    def test_missing_notice(s):s.assertTrue(gate(notice=''))
    def test_tampered_bundle_file(s):
        with tempfile.TemporaryDirectory() as t:
            b=Path(t)/'b';shutil.copytree(BUNDLE,b);(b/'sources/musl/APKBUILD').write_text('x');s.assertTrue(any('musl' in x for x in gate(bundle=b)))
    def test_no_raw_scan(s):s.assertIn('raw licence scan missing/unreadable',gate(scan='/nonexistent'))
    def test_scan_without_licence_class(s):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t)/'s.json';p.write_text('{"Results":[{"Class":"os-pkgs"}]}');s.assertTrue(gate(scan=p))
    def test_unknown_licence(s):
        L=copy.deepcopy(LOCK);L['apks'][0]['license']=''
        s.assertTrue(any('unknown' in x for x in license_gate.check(L,json.load(open(D/'base-source-manifest.json')),open(D/'NOTICE.txt').read(),BUNDLE,RAW)))
class ArgoManifests(unittest.TestCase):
    def test_reviewed_manifests_pass_review_and_lock(s):
        import render_argocd as r,hashlib as h
        text=(D.parent/'argocd/manifests.yaml').read_text();s.assertEqual(r.review(text),[])
        l=json.load(open(D.parent/'argocd/LOCK.json'))
        for f in('crds.yaml','manifests.yaml'):s.assertEqual(h.sha256((D.parent/'argocd'/f).read_bytes()).hexdigest(),l[f])
    def test_review_rejects_unpinned_and_insecure(s):
        import render_argocd as r
        text=(D.parent/'argocd/manifests.yaml').read_text()
        import re
        s.assertTrue(r.review(re.sub(r'(image: \S+argocd:v3.6.3)@sha256:[0-9a-f]{64}',r'\1',text,count=1)))
        s.assertTrue(r.review(text+'\n---\napiVersion: v1\nkind: ConfigMap\nmetadata: {name: x}\ndata: {server.insecure: "true"}\n'))
        s.assertTrue(r.review(text+'\n# redis-cli -a x\n'))
    def test_dex_absent_and_argocd_image_digest_pinned(s):
        text=(D.parent/'argocd/manifests.yaml').read_text();s.assertNotIn('dexidp',text);s.assertIn('v3.6.3@sha256:f2e45010dbd6aeff01b845d212b436b2d8e7f44d90d437274906c2ab21e59e0d',text)
    def test_compat_dry_run_covers_three_components_with_mtls_flags(s):
        with tempfile.TemporaryDirectory(dir=D) as td:
            out_file=Path(td)/'compat.json'
            r=subprocess.run([sys.executable,'-I',str(D/'argocd_compat.py'),'--out',str(out_file),'--dry-run'],capture_output=True,text=True);s.assertEqual(r.returncode,0,r.stderr)
        j=json.loads(r.stdout);s.assertEqual(set(j['components']),{'argocd-server','argocd-repo-server','argocd-application-controller'})
        for fl in j['components'].values():s.assertIn('--redis-use-tls',fl);s.assertFalse(any('insecure' in f for f in fl))
        s.assertIn('verify',j['provenance']);s.assertNotIn('verify-attestation',j['provenance']);s.assertTrue(any('image-reuse.yaml@refs/tags/v3.6.3' in x for x in j['provenance']))
    def test_digest_reconciliation(s):
        import argocd_compat as c
        s.assertEqual(c.INDEX,json.load(open(D.parents[2]/'ci/controller-acquisition.json'))['objects'][[o['id'] for o in json.load(open(D.parents[2]/'ci/controller-acquisition.json'))['objects']].index('argocd-index')]['url'].rsplit('/',1)[1])
        with s.assertRaises(SystemExit):c.reconcile(b'{}')
        raw=json.dumps({'manifests':[{'digest':c.PLATFORM,'platform':{'os':'linux','architecture':'amd64'}}]}).encode()
        orig=c.INDEX;c.INDEX='sha256:'+hashlib.sha256(raw).hexdigest()
        try:
            c.reconcile(raw);bad=json.dumps({'manifests':[{'digest':'sha256:'+'0'*64,'platform':{'os':'linux','architecture':'amd64'}}]}).encode();c.INDEX='sha256:'+hashlib.sha256(bad).hexdigest()
            with s.assertRaises(SystemExit):c.reconcile(bad)
        finally:c.INDEX=orig
    def test_publisher_signature_must_cover_pinned_index(s):
        import argocd_compat as c
        ok=lambda dg:json.dumps([{'critical':{'image':{'docker-manifest-digest':dg}}}])
        R=lambda out,rc=0:(lambda *a,check=False:type('R',(),{'returncode':rc,'stdout':out})())
        c.check_provenance(R(ok(c.INDEX)))
        with s.assertRaises(SystemExit):c.check_provenance(R(ok('sha256:'+'0'*64)))
        with s.assertRaises(SystemExit):c.check_provenance(R('',1))
        with s.assertRaises(SystemExit):c.check_provenance(R('[]'))
if __name__=='__main__':unittest.main()
