"""Exact final-image validation: builds the OCI image offline, loads it, runs the POST-RENDERED server args as uid 999
(read-only rootfs, no caps, internal-only docker network = no external egress) with PKI issued by pki.py, then
checks entrypoint, mTLS, distinct identities, hostname-mismatch rejection (valkey-cli, openssl and a Go TLS client that
mirrors go-redis verification). Does NOT run the real Argo CD v3.6.3 image (see blockers). Needs docker, helm, go, openssl."""
import json,os,secrets,shutil,subprocess,sys,tempfile,unittest,yaml
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
from test_valkey_core import render
EXPECT_MANIFEST='sha256:f309f4c8ad4b79105c3396af6fc8195ffd672136c031a612eb37abf6128920b3';EXPECT_ID='sha256:943184b90d83c90ead258f596b8568df99c513e7eb76c5c61efa8f3f5c8e150f'
TAG='cloudforge-valkey-core:final'
def sh(*a,env=None,check=True):
    r=subprocess.run(list(a),capture_output=True,text=True,env=env)
    if check and r.returncode:raise RuntimeError(' '.join(a[:4])+': '+r.stderr[-300:])
    return r
class FinalImage(unittest.TestCase):
    @classmethod
    def setUpClass(c):
        for tool in('docker','go','openssl'):
            if not shutil.which(tool):raise RuntimeError('required tool missing (no skipping): '+tool)
        c.tmp=Path(tempfile.mkdtemp(dir='/tmp'));os.chmod(c.tmp,0o755);c.names=[];c.net='vkfinal-'+secrets.token_hex(3)
        o=c.tmp/'o';r=sh(sys.executable,'-I',str(D/'build_image.py'),str(D/'apk-lock.json'),str(o));c.built=json.loads(r.stdout)
        idx=json.load(open(o/'index.json'));m=json.load(open(o/'blobs/sha256'/idx['manifests'][0]['digest'][7:]))
        json.dump([{'Config':'blobs/sha256/'+m['config']['digest'][7:],'RepoTags':[TAG],'Layers':['blobs/sha256/'+l['digest'][7:] for l in m['layers']]}],open(o/'manifest.json','w'))
        sh('tar','-C',str(o),'-cf',str(c.tmp/'i.tar'),'oci-layout','index.json','manifest.json','blobs');sh('docker','load','-i',str(c.tmp/'i.tar'))
        c.insp=json.loads(sh('docker','image','inspect',TAG).stdout)[0]
        st=c.tmp/'pki';os.mkdir(tmp:=str(c.tmp/'pkiparent'),0o700);c.pki=Path(tmp)/'st'
        pw=c.tmp/'pw';pw.write_text(secrets.token_hex(24));os.chmod(pw,0o600);pe={**os.environ,'PKI_CA_PASSPHRASE_FILE':str(pw)}
        sh(sys.executable,'-I',str(D/'pki.py'),str(c.pki),'init',env=pe)
        for r in('server','client-server','client-repo-server','client-application-controller','probe'):sh(sys.executable,'-I',str(D/'pki.py'),str(c.pki),'issue',r,env=pe)
        # ephemeral copies readable by uid 999 (test-only; deleted in tearDown)
        c.certs=c.tmp/'certs';c.certs.mkdir()
        def cp(role,dst):
            d=sorted((c.pki/'identities'/role).iterdir())[-1];t=c.certs/dst;t.mkdir()
            for f in('tls.crt','tls.key','ca.crt'):shutil.copy(d/f,t/f);os.chmod(t/f,0o644)
            return t
        c.srv=cp('server','redis-tls');c.probe=cp('probe','redis-probe');c.cl={r:cp('client-'+r,'cl-'+r) for r in('server','repo-server','application-controller')}
        docs=[d for d in yaml.safe_load_all(render()) if d]
        cont=[d for d in docs if d['kind']=='Deployment' and d['metadata']['labels'].get('app.kubernetes.io/component')=='redis'][0]['spec']['template']['spec']['containers'][0]
        c.pw=secrets.token_hex(16);c.args=[c.pw if a=='$(REDIS_PASSWORD)' else a for a in cont['args']];c.probecmd=cont['readinessProbe']['exec']['command'][2]
        sh('docker','network','create','--internal',c.net)
        c.sname='vkfinal-srv-'+secrets.token_hex(3)
        sh('docker','run','-d','--name',c.sname,'--network',c.net,'--user','999:999','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--tmpfs','/data:rw,noexec,nosuid,size=16m','-w','/data','--memory','256m',
           '-v',f'{c.srv}:/app/config/redis-tls:ro','-v',f'{c.probe}:/app/config/redis-probe:ro','-e','REDISCLI_AUTH='+c.pw,TAG,*c.args)
        for _ in range(40):
            if sh('docker','exec','-e','REDISCLI_AUTH='+c.pw,c.sname,'/bin/sh','-c',c.probecmd,check=False).returncode==0:break
            import time;time.sleep(0.5)
        else:raise RuntimeError('server not ready: '+sh('docker','logs',c.sname,check=False).stderr[-300:]+sh('docker','logs',c.sname,check=False).stdout[-300:])
        c.ip=sh('docker','inspect','-f','{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}',c.sname).stdout.strip()
        sh('go','build','-o',str(c.tmp/'tlsclient'),str(D/'tests/tlsclient.go'),env={**os.environ,'GO111MODULE':'off'})
    @classmethod
    def tearDownClass(c):
        sh('docker','rm','-f',c.sname,check=False);sh('docker','network','rm',c.net,check=False);shutil.rmtree(c.tmp,ignore_errors=True)
    def go(s,host,role,ca=None,cert=None,key=None):
        d=s.cl[role];r=subprocess.run([str(s.tmp/'tlsclient'),s.ip+':6380',host,ca or str(d/'ca.crt'),cert or str(d/'tls.crt'),key or str(d/'tls.key')],capture_output=True,text=True,env={'REDISCLI_AUTH':s.pw});return r
    def test_digest_and_image_identity(s):
        s.assertEqual(s.built['manifest_digest'],EXPECT_MANIFEST);s.assertEqual(s.insp['Id'],EXPECT_ID)
    def test_entrypoint_user_no_shell_entry(s):
        c=s.insp['Config'];s.assertEqual(c['Entrypoint'],['/usr/bin/valkey-server']);s.assertEqual(c['User'],'999:999');s.assertFalse(c.get('Cmd'))
        s.assertEqual(sh('docker','inspect','-f','{{.Config.User}} {{.HostConfig.ReadonlyRootfs}} {{.HostConfig.CapDrop}}',s.sname).stdout.split(),['999:999','true','[ALL]'])
    def test_server_runs_exact_rendered_args(s):
        r=sh('docker','exec','-e','REDISCLI_AUTH='+s.pw,s.sname,'/usr/bin/valkey-cli','--tls','--cacert','/app/config/redis-tls/ca.crt','--cert','/app/config/redis-probe/tls.crt','--key','/app/config/redis-probe/tls.key','-p','6380','INFO','server').stdout
        s.assertIn('valkey_version:9.0.8',r)
    def test_go_client_all_three_identities_with_correct_hostname(s):
        for role in('server','repo-server','application-controller'):
            r=s.go('argocd-redis.argocd.svc',role);s.assertEqual(r.returncode,0,r.stdout);s.assertIn('PONG',r.stdout)
    def test_go_client_hostname_mismatch_rejected(s):
        for h in('evil-redis','argocd-redis.other.svc','127.0.0.1'):
            r=s.go(h,'server');s.assertEqual(r.returncode,2,h+r.stdout);s.assertNotIn('PONG',r.stdout)
    def test_openssl_hostname_mismatch_rejected(s):
        d=s.cl['server'];base=['openssl','s_client','-connect',s.ip+':6380','-CAfile',str(d/'ca.crt'),'-cert',str(d/'tls.crt'),'-key',str(d/'tls.key'),'-verify_return_error','-brief']
        ok=subprocess.run(base+['-verify_hostname','argocd-redis.argocd.svc'],input='',capture_output=True,text=True,timeout=15)
        bad=subprocess.run(base+['-verify_hostname','evil-redis'],input='',capture_output=True,text=True,timeout=15)
        s.assertEqual(ok.returncode,0,ok.stderr);s.assertNotEqual(bad.returncode,0)
    def test_no_client_cert_and_wrong_ca_rejected(s):
        r=subprocess.run(['openssl','s_client','-connect',s.ip+':6380','-CAfile',str(s.cl['server']/'ca.crt'),'-verify_return_error','-brief'],input='PING\r\n',capture_output=True,text=True,timeout=15)
        s.assertNotIn('+PONG',r.stdout+r.stderr);s.assertNotIn('+OK',r.stdout)
        wrong=s.tmp/'wrongca';wrong.mkdir()
        subprocess.run(['openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-keyout',str(wrong/'k'),'-out',str(wrong/'ca.crt'),'-subj','/CN=rogue','-days','1'],capture_output=True,check=True)
        r=s.go('argocd-redis.argocd.svc','server',ca=str(wrong/'ca.crt'));s.assertEqual(r.returncode,2)
    def test_plaintext_rejected(s):
        r=subprocess.run(['bash','-c',f'exec 3<>/dev/tcp/{s.ip}/6380; printf "PING\\r\\n" >&3; timeout 3 head -c 20 <&3'],capture_output=True,text=True)
        s.assertNotIn('PONG',r.stdout)
    def test_blocked_client_uaf_regression_client_eviction_on(s):
        """GHSA-3885 class: BLPOP-blocked clients + writer + maxmemory-clients enabled must not crash the server (fixed in 9.0.8)."""
        d=s.cl['server'];base=['docker','run','--rm','--network','container:'+s.sname,'--entrypoint','/usr/bin/valkey-cli','-v',f'{d}:/c:ro','-e','REDISCLI_AUTH='+s.pw,TAG,'--tls','--cacert','/c/ca.crt','--cert','/c/tls.crt','--key','/c/tls.key','-p','6380']
        sh(*base,'CONFIG','SET','maxmemory-clients','64kb')
        try:
            blockers=[sh('docker','run','-d','--network','container:'+s.sname,'--entrypoint','/usr/bin/valkey-cli','-v',f'{d}:/c:ro','-e','REDISCLI_AUTH='+s.pw,TAG,'--tls','--cacert','/c/ca.crt','--cert','/c/tls.crt','--key','/c/tls.key','-p','6380','BLPOP','bq','8').stdout.strip() for _ in range(6)]
            import time;time.sleep(1)
            for i in range(30):sh(*base,'LPUSH','bq','x'*20000)
            time.sleep(1);sh(*base,'PING');s.assertIn('PONG',sh(*base,'PING').stdout)
            s.assertEqual(sh('docker','inspect','-f','{{.State.Running}}',s.sname).stdout.strip(),'true')
            sh('docker','rm','-f',*blockers,check=False)
        finally:sh(*base,'CONFIG','SET','maxmemory-clients','0',check=False)
if __name__=='__main__':unittest.main()
