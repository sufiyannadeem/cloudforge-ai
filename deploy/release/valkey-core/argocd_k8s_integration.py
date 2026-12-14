#!/usr/bin/env python3
"""MANDATORY GitHub-hosted, ephemeral-cluster integration test of the reviewed Argo CD manifests + the exact final Valkey image.
Runs only on a GitHub-hosted runner.
Pinned inputs: kind binary (sha256), authenticated kind node, both exact final controller images, and a digest-pinned Alpine Git HTTPS fixture.
Checks (all must pass; any missing/failed => FAIL => release blocked):
  positive  : Valkey ready; server/repo-server/controller ready; Application reconciles to Synced+Healthy from a repository; a second commit is reconciled;
              Valkey MONITOR (redacted in-process; raw never stored) shows real cache commands from EACH of the three Argo pods' IPs.
  positive control THEN negative TLS: correct client cert + correct hostname handshake works; then no-client-cert, rogue-CA client cert, wrong server CA, hostname mismatch, plaintext are rejected.
Usage: argocd_k8s_integration.py OUT.json VALKEY_IMAGE_TAG ARGOCD_IMAGE_TAG"""
from contextlib import contextmanager
import hashlib,json,os,runpy,re,secrets,shutil,socket,ssl,subprocess,sys,tempfile,threading,time,yaml
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path
D=Path(__file__).resolve().parent;ARGO=D.parent/'argocd'
INPUT_REVIEW=runpy.run_path(str(ARGO/'review_inputs.py'))
KIND_SHA=INPUT_REVIEW['TOOLS']['tools/kind'][1]
MIN_K8S=(1,35,11)   # approved patched harness version (docs/BATCH_11_8D): 1.35.8 and any older/other-minor node is REJECTED, never substituted
NODE_LOCK=ARGO/'kind-node.lock.json'
def load_node(lock=NODE_LOCK):
    """Return the pinned patched node image or raise SystemExit. Rejects unpinned, older than MIN_K8S, or different-minor images."""
    try:l=json.loads(Path(lock).read_text())
    except OSError:raise SystemExit('FAIL: no authenticated kind node lock for Kubernetes %d.%d.%d (official kindest/node tag was unavailable); refusing to substitute an older node'%MIN_K8S)
    v=tuple(int(x) for x in re.fullmatch(r'(\d+)\.(\d+)\.(\d+)',l.get('version','')).groups()) if re.fullmatch(r'(\d+)\.(\d+)\.(\d+)',l.get('version','')) else None
    if v is None or v[:2]!=MIN_K8S[:2] or v<MIN_K8S:raise SystemExit('FAIL: kind node version %s is vulnerable/unapproved (need >= %d.%d.%d on the same minor)'%(l.get('version'),*MIN_K8S))
    if not re.fullmatch(r'ghcr\.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:[0-9a-f]{64}',l.get('image','')):
        raise SystemExit('FAIL: reviewed kind node digest required')
    source=l.get('source',{})
    if not isinstance(source,dict) or not all(re.fullmatch('[0-9a-f]{40}',source.get(k,'')) for k in ('kubernetes_commit','build_revision')):
        raise SystemExit('FAIL: pinned Kubernetes and builder source commits required')
    if v == MIN_K8S and source['kubernetes_commit'] != '42b327bab2956b1f7dc113805ac73065e6a7866e':
        raise SystemExit('FAIL: unexpected Kubernetes source commit')
    if source.get('kind_commit') != '407a9675e6d9af1200b5f57f9ca52ec6cdacce74' or not re.fullmatch('[0-9a-f]{64}',source.get('materials_sha256','')):
        raise SystemExit('FAIL: reviewed kind build materials are required')
    return l


NODE_PREDICATE='https://github.com/sufiyannadeem/cloudforge-ai/attestations/kind-node/v1'
NODE_IDENTITY='https://github.com/sufiyannadeem/cloudforge-ai/.github/workflows/kind-node.yml@refs/heads/main'


def authenticate_node(lock):
    options=('--certificate-identity',NODE_IDENTITY,'--certificate-oidc-issuer','https://token.actions.githubusercontent.com',
             '--certificate-github-workflow-sha',lock['source']['build_revision'])
    sh('cosign','verify',*options,lock['image'])
    stream=sh('cosign','verify-attestation',*options,'--type',NODE_PREDICATE,lock['image']).stdout.strip()
    import base64
    while stream:
        value,end=json.JSONDecoder().raw_decode(stream)
        for envelope in value if isinstance(value,list) else [value]:
            claim=json.loads(base64.b64decode(envelope['payload'],validate=True))
            if (claim.get('predicateType')==NODE_PREDICATE and
                claim.get('predicate')=={'version':lock['version'],**lock['source']} and
                any(item.get('digest',{}).get('sha256')==lock['image'].split('@sha256:')[1] for item in claim['subject'])):
                return
        stream=stream[end:].lstrip()
    raise RuntimeError('Authenticated kind node provenance does not match the reviewed lock')


def rbac_checks(projects, denied_namespace):
    checks=[]
    for component in ('application-controller','server'):
        user='system:serviceaccount:argocd:argocd-'+component
        checks.extend((user,'get','pods',ns,True) for ns in projects)
        checks.extend((user,'get',resource,ns,False) for ns in projects for resource in ('secrets','roles','networkpolicies'))
        checks.extend([(user,'get','pods',denied_namespace,False),(user,'list','namespaces','',False)])
    controller='system:serviceaccount:argocd:argocd-application-controller'
    for namespace in projects:
        checks.append((controller,'create','configmaps',namespace,True))
    for user,verb,resource,ns,allowed in checks:
        args=['-n',ns] if ns else []
        result=kc('auth','can-i',verb,resource,'--as',user,*args,check=False)
        if (result.returncode,result.stdout.strip()) != ((0,'yes') if allowed else (1,'no')):
            return False
    return True
HELPER='alpine@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
CACHE_OPS={'get','set','setex','psetex','setnx','getex','mget','mset','hget','hset','hsetnx','hmget','hmset','hgetall','hdel','hexists','hincrby','del','unlink','exists','expire','pexpire','ttl','incr','incrby','scan','sscan','hscan'}
ROLES={'server':'argocd-redis-tls','probe':'argocd-redis-probe-tls','client-server':'argocd-redis-client-server','client-repo-server':'argocd-redis-client-repo-server','client-application-controller':'argocd-redis-client-application-controller'}
PODS={'argocd-server':'app.kubernetes.io/name=argocd-server','argocd-repo-server':'app.kubernetes.io/name=argocd-repo-server','argocd-application-controller':'app.kubernetes.io/name=argocd-application-controller'}
LINE=re.compile(r'^(\d+\.\d+) \[(\d+) ([0-9a-fA-F.:]+):\d+\] "([^"]+)"')
def redact_line(l):
    """MONITOR line -> (timestamp, client ip, lower-case command) ONLY: keys, values, arguments and any AUTH material are dropped."""
    m=LINE.match(l);return (m.group(1),m.group(3),m.group(4).lower()) if m else None
def monitor_evidence(records,ips):
    ev={n:sorted({c for _,ip,c in records if ip==a and c in CACHE_OPS}) for n,a in ips.items()};return ev
def evaluate(checks,required):
    """Fail closed: every required check must be present AND true."""
    missing=[r for r in required if r not in checks];failed=[k for k,v in checks.items() if v is not True]
    return {'status':'PASS' if not missing and not failed else 'FAIL','missing':missing,'failed':failed}
def required_checks():
    r=['valkey_ready','argo_components_ready','app_synced_healthy','second_commit_reconciled','positive_control_handshake','authorized_project_rbac','second_project_synced','cross_project_destination_denied','node_version_verified','positive_control_after_negatives']
    r+=[f'cache_ops:{p}' for p in PODS]+['neg:no_client_cert','neg:rogue_ca_client_cert','neg:wrong_server_ca','neg:hostname_mismatch','neg:plaintext']
    return r
def prepare(valkey_image, argo_image=None):
    """Test-time substitution ONLY: the loaded exact final Valkey image replaces the registry reference (image id recorded in evidence)."""
    docs=[d for d in yaml.safe_load_all((ARGO/'manifests.yaml').read_text()) if d]
    for d in docs:
        if d['kind'] in('Deployment','Job','StatefulSet'):
            for c in d['spec']['template']['spec'].get('initContainers',[])+d['spec']['template']['spec']['containers']:
                if 'cloudforge-valkey-core' in c['image']:c['image']=valkey_image;c['imagePullPolicy']='Never'
                elif argo_image and c['image'].startswith('quay.io/argoproj/argocd:'):c['image']=argo_image;c['imagePullPolicy']='Never'
    return yaml.safe_dump_all(docs,sort_keys=True)
def sh(*a,inp=None,check=True,timeout=300,env=None):
    r=subprocess.run(list(a),input=inp,capture_output=True,text=True,timeout=timeout,env=env)
    if check and r.returncode:
        error=RuntimeError(' '.join(a[:4])+' failed: '+r.stderr[-300:])
        error.returncode=r.returncode
        raise error
    return r
def kc(*a,**k):return sh('kubectl','--context',CTX,*a,**k)
def wait(fn,secs,what):
    end=time.time()+secs;last_error=None
    while time.time()<end:
        try:
            if fn():return True
        except Exception as error:
            last_error={'error_type':type(error).__name__,'signals':diagnostic_signals(str(error))}
        time.sleep(3)
    error=RuntimeError('timeout: '+what)
    error.wait_error=last_error
    raise error
CTX='kind-argocd-it'


@contextmanager
def redis_forward(t,identity):
    """A fresh transport per control; readiness requires a verified positive probe."""
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1',0))
        port=reservation.getsockname()[1]
    process=subprocess.Popen(['kubectl','--context',CTX,'-n','argocd','port-forward',
        '--address=127.0.0.1','svc/argocd-redis',f'{port}:6380'],
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        def ready():
            if process.poll() is not None:raise RuntimeError('port-forward exited before positive control')
            return probe(port,t,identity/'ca.crt',identity/'tls.crt',identity/'tls.key')
        wait(ready,15,'port-forward positive control')
        yield port
    finally:
        process.terminate()
        try:process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill();process.wait(timeout=5)


def fixture_ca_projected(host,expected):
    """Do not start Git reconciliation until the exact public CA is readable."""
    if host!='gitserver.argocd.svc.cluster.local' or not re.fullmatch('[a-f0-9]{64}',expected):
        raise ValueError('Unapproved fixture trust input')
    pod=kc('-n','argocd','get','pod','-l',PODS['argocd-repo-server'],'-o','jsonpath={.items[0].metadata.name}',timeout=10).stdout
    if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}',pod):return False
    path='/app/config/tls/'+host
    return kc('-n','argocd','exec',pod,'--','sha256sum',path,timeout=10).stdout.split()==[expected,path]


def project_destination_denied(application,project,namespace,server):
    """Exact v3.6.3 destination rejection, bound to the attempted project/target."""
    spec=application.get('spec',{})
    if spec.get('project')!=project or spec.get('destination')!={'server':server,'namespace':namespace}:
        return False
    status=application.get('status',{})
    expected=("application destination server '%s' and namespace '%s' do not match any of the allowed destinations in project '%s'" % (server,namespace,project))
    return (status.get('operationState',{}).get('phase')!='Succeeded'
            and any(c.get('type')=='InvalidSpecError' and c.get('message')==expected
                    for c in status.get('conditions',[])))


def integration_configs(repo_url):
    """Synthetic enrollment must satisfy the unchanged environment admission rule."""
    fixture=D.parents[2]/'tests/fixtures/tenant-isolation-inputs.json'
    config=json.loads(fixture.read_text())
    config.pop('purpose')
    return [dict(config,project_id=pid,argocd_repo_url=repo_url,environment='integration')
            for pid in ('11111111-1111-4111-8111-111111111111','22222222-2222-4222-8222-222222222222')]


def crds_established():
    """A fresh CRD may have no status.conditions yet; only explicit True passes."""
    names={'applications.argoproj.io','appprojects.argoproj.io'}
    objects=json.loads(kc('get','crd',*sorted(names),'-o','json').stdout).get('items',[])
    return ({item.get('metadata',{}).get('name') for item in objects} == names
            and len(objects)==len(names)
            and all(any(c.get('type')=='Established' and c.get('status')=='True'
                        for c in item.get('status',{}).get('conditions',[])) for item in objects))


def write_json(path, value):
    path.write_text(json.dumps(value))
    return path

def pki(t):
    pw=t/'pw';pw.write_text(secrets.token_hex(24));os.chmod(pw,0o600);env={**os.environ,'PKI_CA_PASSPHRASE_FILE':str(pw)};st=t/'pki'
    sh(sys.executable,'-I',str(D/'pki.py'),str(st),'init',env=env)
    for r in ROLES:sh(sys.executable,'-I',str(D/'pki.py'),str(st),'issue',r,env=env)
    s=json.loads((st/'state.json').read_text());return {r:st/'identities'/r/s['issued'][r][-1]['version'] for r in ROLES}
def probe(port,t,ca,cert=None,key=None,host='argocd-redis',plaintext=False):
    """True iff a RESP reply (+PONG/-NOAUTH) comes back, i.e. the TLS handshake incl. verification + client auth succeeded."""
    ping=b'*1\r\n$4\r\nPING\r\n'
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=5) as conn:
            if plaintext:
                conn.sendall(ping)
                reply=conn.recv(128)
            else:
                context=ssl.create_default_context(cafile=str(ca))
                context.minimum_version=ssl.TLSVersion.TLSv1_2
                if cert:
                    context.load_cert_chain(cert,key)
                with context.wrap_socket(conn,server_hostname=host) as session:
                    session.sendall(ping)
                    reply=session.recv(128)
    except (ConnectionResetError, BrokenPipeError, ssl.SSLError):
        return False
    # A timeout or a refused connection propagates to the gate. Neither proves
    # that the server rejected a TLS identity or a plaintext protocol request.
    return reply.startswith((b'+PONG',b'-NOAUTH'))

# Diagnostics expose only fixed classifications, never raw stderr, events or logs.
DIAGNOSTIC_SIGNALS = {
    'permission_denied': 'permission denied', 'exec_format': 'exec format error',
    'missing_file': 'no such file or directory', 'connection_refused': 'connection refused',
    'certificate_error': 'certificate', 'forbidden': 'forbidden',
    'image_pull': 'failed to pull image', 'image_never_pull': 'not present with pull policy of never',
    'module_error': 'failed to load module',
    'unknown_flag': 'unknown flag', 'api_kind_missing': 'no matches for kind',
    'invalid_manifest': 'error validating', 'probe_failed': 'probe failed',
    'invalid_object': 'is invalid', 'field_conflict': 'conflict',
    'already_exists': 'alreadyexists', 'not_found': 'notfound',
    'redis_client_certificate': '/app/config/redis-client/tls.crt',
    'redis_probe_certificate': '/app/config/redis-probe/tls.crt',
    'destination_not_allowed': 'do not match any of the allowed destinations',
    'cache_discovery_denied': 'failed to list',
    'environment_admission': 'tenant-service-environment-immutable',
    'conditions_not_initialized': '.status.conditions accessor error',
    'immutable_field': 'field is immutable', 'annotation_too_large': 'annotations: too long',
    'read_only_filesystem': 'read-only file system', 'out_of_memory': 'out of memory',
}
DIAGNOSTIC_REASONS = {'Pending','Running','Succeeded','Failed','Unknown','Ready',
    'ContainerCreating','PodInitializing','CrashLoopBackOff','ImagePullBackOff',
    'ErrImagePull','ErrImageNeverPull','CreateContainerConfigError','CreateContainerError','Error',
    'Completed','OOMKilled','Evicted','ContainerStatusUnknown','FailedScheduling',
    'FailedMount','Unhealthy','BackOff','FailedCreate','Pulling','Pulled',
    'Created','Started','Killing'}
def diagnostic_signals(text):
    # Bound classification work, discard keys, values, credentials and free text.
    text = text[:8192].lower().replace('initialized tls certificate', '')
    return [name for name, marker in DIAGNOSTIC_SIGNALS.items() if marker in text]

def failure_diagnostics():
    """Bounded diagnostic requests <= 5 seconds each; only projected status and signals are retained."""
    result = {'pods': [], 'events': [], 'logs': [], 'init_logs': [], 'applications': [], 'collection_errors': []}
    def request(*args):
        try:
            r = kc(*args, '--request-timeout=4s', check=False, timeout=5)
            if r.returncode:
                result['collection_errors'].append({'signals': diagnostic_signals(r.stderr)})
                return None
            return r.stdout
        except Exception:
            result['collection_errors'].append({'unavailable': True})
            return None
    def reason(value):
        return value if value in DIAGNOSTIC_REASONS else 'other'
    raw = request('-n','argocd','get','pods','-o','json')
    names = {}
    init_targets = []
    try:
        for pod in json.loads(raw or '{"items":[]}')['items'][:16]:
            component = pod.get('metadata',{}).get('labels',{}).get('app.kubernetes.io/name')
            if component not in (*PODS, 'argocd-redis', 'argocd-redis-secret-init'):
                continue
            name = pod['metadata']['name']
            if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}',name):continue
            names[name] = component
            status = pod.get('status',{})
            containers = []
            for is_init, item in [(True, x) for x in status.get('initContainerStatuses',[])] + [(False, x) for x in status.get('containerStatuses',[])]:
                state = item.get('state',{})
                active = next((k for k in ('waiting','terminated','running') if k in state),'unknown')
                entry = {'ready': item.get('ready') is True,
                    'restarts': min(max(int(item.get('restartCount',0)),0),100000),
                    'state': active, 'reason': reason(state.get(active,{}).get('reason'))}
                if is_init:
                    entry['init'] = True
                cname = item.get('name')
                if isinstance(cname, str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{0,62}', cname):
                    entry['name'] = cname
                if active == 'terminated' and type(state[active].get('exitCode')) is int:
                    entry['exit_code'] = state[active]['exitCode']
                last_term = (item.get('lastState') or {}).get('terminated') or {}
                if last_term:
                    entry['last_reason'] = reason(last_term.get('reason'))
                    if type(last_term.get('exitCode')) is int:
                        entry['last_exit_code'] = last_term['exitCode']
                if is_init and 'name' in entry and len(init_targets) < 4:
                    init_targets.append((name, component, entry['name'], entry['restarts'] > 0 or bool(last_term)))
                containers.append(entry)
            result['pods'].append({'component':component,'phase':reason(status.get('phase')),
                'ready':any(c.get('type')=='Ready' and c.get('status')=='True' for c in status.get('conditions',[])),
                'containers':containers[:8]})
    except (ValueError,TypeError,KeyError):result['collection_errors'].append({'invalid_pods':True})
    raw = request('-n','argocd','get','events','--field-selector=type=Warning','-o','json')
    try:
        for event in json.loads(raw or '{"items":[]}')['items'][-32:]:
            obj = event.get('involvedObject',{})
            if obj.get('name') in names:
                result['events'].append({'component':names[obj['name']],
                    'reason':reason(event.get('reason')),'signals':diagnostic_signals(event.get('message',''))})
    except (ValueError,TypeError,KeyError):result['collection_errors'].append({'invalid_events':True})
    # One bounded log request per relevant component; raw content is never saved.
    logged = set()
    for name, component in names.items():
        if component in logged:continue
        logged.add(component)
        raw = request('-n','argocd','logs',name,'--all-containers=true','--tail=40','--limit-bytes=8192')
        result['logs'].append({'component':component,'available':raw is not None,
            'signals':diagnostic_signals(raw or '')})
    for name, component, cname, has_previous in init_targets:
        raw = request('-n','argocd','logs',name,'-c',cname,'--tail=40','--limit-bytes=8192')
        result['init_logs'].append({'component':component,'container':cname,'previous':False,
            'available':raw is not None,'signals':diagnostic_signals(raw or '')})
        if has_previous:
            prev = request('-n','argocd','logs',name,'-c',cname,'--previous','--tail=40','--limit-bytes=8192')
            result['init_logs'].append({'component':component,'container':cname,'previous':True,
                'available':prev is not None,'signals':diagnostic_signals(prev or '')})
    raw = request('-n','argocd','get','applications','it','it-second','it-denied','-o','json')
    try:
        for app in json.loads(raw or '{"items":[]}').get('items',[])[:3]:
            name=app.get('metadata',{}).get('name')
            if name not in ('it','it-second','it-denied'):continue
            status=app.get('status',{})
            result['applications'].append({'name':name,
                'sync':status.get('sync',{}).get('status') if status.get('sync',{}).get('status') in ('Synced','OutOfSync','Unknown') else 'other',
                'conditions':[{'type':c.get('type') if c.get('type') in ('InvalidSpecError','ComparisonError','UnknownError','SyncError') else 'other',
                               'signals':diagnostic_signals(c.get('message',''))} for c in status.get('conditions',[])[:8]]})
    except (ValueError,TypeError,KeyError):result['collection_errors'].append({'invalid_applications':True})
    return result



def _kind_load_ref(ref, service, expected_id):
    """Tag immutable @sha256 controller digests as deterministic :ctrl-<12hex> local tags for kind load."""
    if '@sha256:' not in ref:
        return ref
    repo, digest = ref.split('@sha256:', 1)
    if ':' in repo.rsplit('/', 1)[-1]:
        repo = repo[:repo.rfind(':')]
    if not re.fullmatch(r'[0-9a-f]{64}', digest):
        raise ValueError(f'Invalid controller digest reference for {service}')
    if not re.fullmatch(r'sha256:[0-9a-f]{64}', expected_id):
        raise ValueError(f'Invalid inspected image ID for {service}')
    local_ref = f'{repo}:ctrl-{digest[:12]}'
    sh('docker', 'tag', ref, local_ref)
    if sh('docker', 'image', 'inspect', local_ref, '--format', '{{.Id}}').stdout.strip() != expected_id:
        raise RuntimeError(f'Retagged {service} image ID mismatch')
    return local_ref


def _verify_kind_loaded_images(expected_by_ref):
    """Enforce single-node Kind cluster invariant and verify exact loaded image IDs via crictl."""
    nodes = json.loads(kc('get', 'nodes', '-o', 'json').stdout).get('items', [])
    if len(nodes) != 1:
        raise RuntimeError(f'Expected single-node Kind cluster for image verification, got {len(nodes)}')
    for node in nodes:
        node_name = node['metadata']['name']
        if not re.fullmatch(r'[a-z0-9][a-z0-9.-]{0,252}', node_name):
            raise ValueError('Invalid Kind node name')
        loaded = json.loads(sh('docker', 'exec', node_name, 'crictl', 'images', '--digests', '-o', 'json', timeout=60).stdout)
        loaded_by_tag = {
            tag: img.get('id')
            for img in loaded.get('images', [])
            for tag in (img.get('repoTags') or [])
        }
        missing = []
        for ref, expected_id in expected_by_ref.items():
            candidates = (ref,) if '/' in ref.split(':', 1)[0] else (ref, f'docker.io/library/{ref}')
            if not any(loaded_by_tag.get(c) == expected_id for c in candidates):
                missing.append(ref)
        if missing:
            raise RuntimeError(f'Controller image IDs missing on Kind node {node_name}: ' + ', '.join(sorted(missing)))


def run(out,vimg,aimg=None):
    out=operator_path(out)
    if os.environ.get('GITHUB_ACTIONS')!='true' or os.environ.get('RUNNER_ENVIRONMENT')!='github-hosted':
        raise SystemExit('FAIL: hosted ephemeral runner required')
    if not aimg:raise SystemExit('FAIL: exact hardened Argo CD image required')
    node=load_node()
    authenticate_node(node)
    packet=Path(os.environ['ARGO_INPUTS']).resolve(strict=True)
    for name, (size, digest) in INPUT_REVIEW['TOOLS'].items():
        binary=packet/name
        if binary.is_symlink() or binary.stat().st_size!=size or INPUT_REVIEW['digest'](binary)!=digest:
            raise SystemExit('FAIL: Kubernetes harness tool differs from approved pin')
        binary.chmod(0o700)
    kind=packet/'tools/kind'
    os.environ['PATH']=str(kind.parent)+os.pathsep+os.environ['PATH']
    t=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP']))
    checks={};ev={};pf=None;mon=None;records=[];cluster_started=False;phase='pki'
    try:
        ids=pki(t)
        phase='create_cluster'
        cluster_started=True
        sh(str(kind),'create','cluster','--name','argocd-it','--image',node['image'],'--wait','180s',timeout=400)
        phase='verify_node_version'
        ev['server_version']=json.loads(kc('version','-o','json').stdout)['serverVersion']['gitVersion']
        checks['node_version_verified']=ev['server_version']=='v'+node['version']
        if not checks['node_version_verified']:raise RuntimeError('Kubernetes server version differs from the authenticated node lock')
        phase='inspect_argocd_image'
        aid=sh('docker','image','inspect',aimg,'--format','{{.Id}}').stdout.strip();ev['argocd_image_id']=aid
        phase='inspect_valkey_image'
        vid=sh('docker','image','inspect',vimg,'--format','{{.Id}}').stdout.strip();ev['valkey_image_id']=vid
        phase='load_controller_images'
        load_vimg=_kind_load_ref(vimg,'valkey-core',vid)
        load_aimg=_kind_load_ref(aimg,'argocd',aid)
        sh(str(kind),'load','docker-image','--name','argocd-it',load_vimg,load_aimg)
        _verify_kind_loaded_images({load_vimg:vid,load_aimg:aid})
        phase='create_namespace'
        kc('create','namespace','argocd')
        phase='create_tls_secrets'
        for r,name in ROLES.items():
            d=ids[r];extra=['--from-file=tls.crt='+str(d/'tls.crt'),'--from-file=tls.key='+str(d/'tls.key'),'--from-file=ca.crt='+str(d/'ca.crt')]
            kc('-n','argocd','create','secret','generic',name,*extra)
        phase='apply_crds'
        kc('apply','--server-side','-f',str(ARGO/'crds.yaml'))
        phase='wait_crds'
        wait(crds_established,60,'CRD Established conditions')
        phase='render_manifests'
        pm=t/'m.yaml';pm.write_text(prepare(load_vimg,load_aimg))
        phase='apply_manifests'
        kc('apply','-n','argocd','-f',str(pm))
        phase='valkey_ready'
        wait(lambda:kc('-n','argocd','get','pod','-l','app.kubernetes.io/name=argocd-redis','-o','jsonpath={.items[0].status.containerStatuses[0].ready}').stdout=='true',240,'valkey');checks['valkey_ready']=True
        phase='argo_components_ready'
        for sel in PODS.values():kc('-n','argocd','wait','--for=condition=Ready','pod','-l',sel,'--timeout=300s')
        checks['argo_components_ready']=True
        phase='cache_monitor'
        vpod=kc('-n','argocd','get','pod','-l','app.kubernetes.io/name=argocd-redis','-o','jsonpath={.items[0].metadata.name}').stdout
        mon=subprocess.Popen(['kubectl','--context',CTX,'-n','argocd','exec',vpod,'--','sh','-c','exec /usr/bin/valkey-cli --tls --cacert /app/config/redis-tls/ca.crt --cert /app/config/redis-probe/tls.crt --key /app/config/redis-probe/tls.key -p 6380 MONITOR'],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
        def pump():
            for l in mon.stdout:
                r=redact_line(l)
                if r:records.append(r)
        threading.Thread(target=pump,daemon=True).start()
        phase='git_fixture'
        repo_url='https://gitserver.argocd.svc.cluster.local/repo.git'
        host='gitserver.argocd.svc.cluster.local'
        fixture=t/'gitserver'
        phase='verify_fixture_toolchain'
        go_archive=packet/INPUT_REVIEW['GO']
        if (go_archive.is_symlink() or go_archive.stat().st_size!=INPUT_REVIEW['GO_BYTES']
                or INPUT_REVIEW['digest'](go_archive)!=INPUT_REVIEW['GO_SHA']):
            raise RuntimeError('Go fixture toolchain differs from its publisher pin')
        phase='unpack_fixture_toolchain'
        sh('tar','--no-same-owner','-xzf',str(go_archive),'-C',str(t))
        phase='build_fixture'
        sh(str(t/'go/bin/go'),'build','-trimpath','-o',str(fixture),str(ARGO/'git_https_fixture.go'),
           env={**os.environ,'GOROOT':str(t/'go'),'CGO_ENABLED':'0','GOTOOLCHAIN':'local',
                'GOPROXY':'off','GOWORK':'off','GOENV':'off','GOCACHE':str(t/'go-cache')})
        phase='generate_fixture_tls'
        sh('openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes',
           '-keyout',str(t/'git.key'),'-out',str(t/'git.crt'),'-subj','/CN='+host,
           '-addext','subjectAltName=DNS:'+host,'-days','1')
        phase='configure_fixture_tls'
        kc('-n','argocd','create','secret','tls','it-git-tls','--cert='+str(t/'git.crt'),'--key='+str(t/'git.key'))
        kc('-n','argocd','patch','configmap','argocd-tls-certs-cm','--type=merge',
           '--patch-file',str(write_json(t/'git-ca.json',{'data':{host:(t/'git.crt').read_text()}})))
        phase='fixture_ca_projection'
        expected_ca=hashlib.sha256((t/'git.crt').read_bytes()).hexdigest()
        ev['fixture_ca_sha256']=expected_ca
        wait(lambda:fixture_ca_projected(host,expected_ca),120,'fixture CA projection')
        phase='project_enrollment'
        tenant=runpy.run_path(str(D.parents[2]/'scripts/render-tenant-isolation.py'))['render']
        enrollment=runpy.run_path(str(ARGO/'enrollment.py'))
        # Both namespaces are synthetic and only exist in this ephemeral cluster.
        configs=integration_configs(repo_url)
        projects=[enrollment['project_namespace'](c['project_id']) for c in configs]
        for config in configs:
            kc('apply','-f','-',inp=yaml.safe_dump_all(tenant(config)))
        kc('apply','-f','-',inp=yaml.safe_dump_all(enrollment['render'](configs,tenant)))
        denied=dict(configs[0],project_id='33333333-3333-4333-8333-333333333333')
        kc('apply','-f','-',inp=yaml.safe_dump_all(tenant(denied)))
        phase='authorized_project_rbac'
        checks['authorized_project_rbac']=rbac_checks(projects,'cf-33333333-3333-4333-8333-333333333333')
        phase='git_fixture_pod'
        helper=yaml.safe_load("""
apiVersion: v1
kind: Pod
metadata:
  name: gitserver
  labels: {app: gitserver}
spec:
  automountServiceAccountToken: false
  securityContext: {runAsNonRoot: true, runAsUser: 65534, runAsGroup: 65534, fsGroup: 65534, seccompProfile: {type: RuntimeDefault}}
  containers:
    - name: https
      command: [sh, -ec, 'until test -f /www/.ready; do sleep 1; done; exec /www/gitserver']
      volumeMounts:
        - {name: docs, mountPath: /www}
        - {name: tls, mountPath: /tls, readOnly: true}
      securityContext: {allowPrivilegeEscalation: false, readOnlyRootFilesystem: true, capabilities: {drop: [ALL]}}
  volumes:
    - {name: docs, emptyDir: {}}
    - {name: tls, secret: {secretName: it-git-tls, defaultMode: 288}}
""")
        helper['spec']['containers'][0]['image']=HELPER
        service={'apiVersion':'v1','kind':'Service','metadata':{'name':'gitserver'},
                 'spec':{'selector':{'app':'gitserver'},'ports':[{'port':443,'targetPort':8443}]}}
        kc('-n','argocd','apply','-f','-',inp=yaml.safe_dump_all([helper,service]))
        kc('-n','argocd','wait','--for=condition=Ready','pod/gitserver','--timeout=120s')
        kc('-n','argocd','cp',str(fixture),'gitserver:/www/gitserver')
        kc('-n','argocd','exec','gitserver','--','mkdir','/www/content')
        kc('-n','argocd','exec','gitserver','--','touch','/www/.ready')

        repo=t/'work';bare=t/'repo.git';repo.mkdir()
        def commit(v):
            cm=f'apiVersion: v1\nkind: ConfigMap\nmetadata:\n  name: it-config\ndata:\n  v: "{v}"\n'
            chart=repo/'chart'
            (chart/'templates').mkdir(exist_ok=True,parents=True)
            (chart/'Chart.yaml').write_text('apiVersion: v2\nname: fixture\nversion: 1.0.0\n')
            (chart/'templates/cm.yaml').write_text(cm)
            overlay=repo/'overlay'
            overlay.mkdir(exist_ok=True)
            (overlay/'kustomization.yaml').write_text('resources: [cm.yaml]\n')
            (overlay/'cm.yaml').write_text(cm)
            g=lambda *a:sh('git','-C',str(repo),'-c','user.name=it','-c','user.email=it@example.invalid',*a)
            if not (repo/'.git').exists():
                g('init','-q','-b','main')
                sh('git','init','-q','--bare',str(bare))
            g('add','-A');g('commit','-q','-m','v'+v)
            sh('git','-C',str(bare),'fetch','-q',str(repo),'main:refs/heads/main')
            sh('git','-C',str(bare),'symbolic-ref','HEAD','refs/heads/main')
            sh('git','-C',str(bare),'update-server-info')
            kc('-n','argocd','cp',str(bare),'gitserver:/www/content')
            return g('rev-parse','HEAD').stdout.strip()

        def application(name, project, destination, revision, path):
            kc('apply','-f','-',inp=yaml.safe_dump({
                'apiVersion':'argoproj.io/v1alpha1','kind':'Application',
                'metadata':{'name':name,'namespace':'argocd'},
                'spec':{'project':project,'source':{'repoURL':repo_url,'targetRevision':revision,'path':path},
                        'destination':{'server':enrollment['SERVER'],'namespace':destination},
                        'syncPolicy':{'automated':{'prune':True,'selfHeal':True}}},
            }))

        def synced(name, namespace, version):
            status=kc('-n','argocd','get','application',name,'-o','jsonpath={.status.sync.status}/{.status.health.status}').stdout
            return status=='Synced/Healthy' and kc('-n',namespace,'get','cm','it-config','-o','jsonpath={.data.v}').stdout==version

        phase='fixture_first_commit'
        rev=commit('1')
        application('it',projects[0],projects[0],rev,'chart')
        application('it-second',projects[1],projects[1],rev,'overlay')
        application('it-denied',projects[0],projects[1],rev,'chart')
        phase='app_synced_healthy'
        wait(lambda:synced('it',projects[0],'1'),300,'first project sync')
        checks['app_synced_healthy']=True
        phase='second_project_synced'
        wait(lambda:synced('it-second',projects[1],'1'),300,'second project sync')
        checks['second_project_synced']=True
        def destination_denied():
            application=json.loads(kc('-n','argocd','get','application','it-denied','-o','json').stdout)
            return project_destination_denied(application,projects[0],projects[1],enrollment['SERVER'])
        phase='cross_project_destination_denied'
        wait(destination_denied,120,'cross-project destination denied')
        checks['cross_project_destination_denied']=True
        phase='second_commit_reconciled'
        application('it',projects[0],projects[0],commit('2'),'chart')
        wait(lambda:synced('it',projects[0],'2') and synced('it-second',projects[1],'1'),300,'second commit with project isolation')
        checks['second_commit_reconciled']=True
        sh('sh','-c',f"kubectl --context {CTX} -n argocd create --raw /api/v1/namespaces/argocd/services/https:argocd-server:443/proxy/api/v1/session -f - <<'J' >/dev/null 2>&1 || true\n{json.dumps({'username':'nobody','password':'x'})}\nJ")   # failed login: server records the attempt in the cache (no credential used)
        time.sleep(10)
        phase='cache_operations'
        ips={n:kc('-n','argocd','get','pod','-l',s,'-o','jsonpath={.items[0].status.podIP}').stdout for n,s in PODS.items()}
        ev['cache_operations_redacted']=monitor_evidence(records,ips)
        for n in PODS:checks[f'cache_ops:{n}']=bool(ev['cache_operations_redacted'][n])
        # TLS probes via port-forward: positive control first, then negatives
        phase='tls_port_forward'
        c=ids['client-server'];ca=c/'ca.crt'
        phase='positive_control_handshake'
        with redis_forward(t,c) as port:
            checks['positive_control_handshake']=probe(port,t,ca,c/'tls.crt',c/'tls.key')
        if checks['positive_control_handshake']:
            phase='generate_negative_tls_material'
            rg=t/'rogue';rg.mkdir();sh('openssl','req','-x509','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-keyout',str(rg/'ca.key'),'-out',str(rg/'ca.crt'),'-subj','/CN=rogue','-days','1')
            sh('openssl','req','-newkey','ec','-pkeyopt','ec_paramgen_curve:P-256','-nodes','-keyout',str(rg/'c.key'),'-out',str(rg/'c.csr'),'-subj','/CN=rogue-client');(rg/'x').write_text('extendedKeyUsage=clientAuth\n')
            sh('openssl','x509','-req','-in',str(rg/'c.csr'),'-CA',str(rg/'ca.crt'),'-CAkey',str(rg/'ca.key'),'-CAcreateserial','-out',str(rg/'c.crt'),'-days','1','-extfile',str(rg/'x'))
            phase='neg:no_client_cert'
            with redis_forward(t,c) as port:
                checks['neg:no_client_cert']=not probe(port,t,ca)
            phase='neg:rogue_ca_client_cert'
            with redis_forward(t,c) as port:
                checks['neg:rogue_ca_client_cert']=not probe(port,t,ca,rg/'c.crt',rg/'c.key')
            phase='neg:wrong_server_ca'
            with redis_forward(t,c) as port:
                checks['neg:wrong_server_ca']=not probe(port,t,rg/'ca.crt',c/'tls.crt',c/'tls.key')
            phase='neg:hostname_mismatch'
            with redis_forward(t,c) as port:
                checks['neg:hostname_mismatch']=not probe(port,t,ca,c/'tls.crt',c/'tls.key',host='evil-redis')
            phase='neg:plaintext'
            with redis_forward(t,c) as port:
                checks['neg:plaintext']=not probe(port,t,ca,plaintext=True)
            phase='positive_control_after_negatives'
            with redis_forward(t,c) as port:
                checks['positive_control_after_negatives']=probe(port,t,ca,c/'tls.crt',c/'tls.key')
    except Exception as e:
        ev['error_type']=type(e).__name__
        ev['failure_phase']=phase
        ev['error_signals']=diagnostic_signals(str(e))
        if type(getattr(e,'returncode',None)) is int:ev['command_returncode']=e.returncode
        if getattr(e,'wait_error',None):ev['last_readiness_error']=e.wait_error
        checks['integration_exception']=False
        if cluster_started:
            try:ev['failure_diagnostics']=failure_diagnostics()
            except Exception as diagnostic_error:ev['diagnostic_error_type']=type(diagnostic_error).__name__
        print('Hosted integration failed after checks:', ', '.join(checks), file=sys.stderr)
    finally:
        outcome=evaluate(checks,required_checks())
        if outcome['status']=='FAIL' and 'failure_phase' not in ev:
            ev['failure_phase']=(outcome['failed']+outcome['missing'])[0]
            if cluster_started:
                try:ev['failure_diagnostics']=failure_diagnostics()
                except Exception as diagnostic_error:ev['diagnostic_error_type']=type(diagnostic_error).__name__
        res={**outcome,'checks':checks,'evidence':ev,'argo_manifests_sha256':hashlib.sha256((ARGO/'manifests.yaml').read_bytes()).hexdigest(),'kind_sha256':KIND_SHA,'node_image':node['image'],'node_version':node['version'],'node_lock_sha256':hashlib.sha256(NODE_LOCK.read_bytes()).hexdigest()}
        # Write before deleting the only source of pod/event/log diagnostics.
        try:
            Path(out).write_text(json.dumps(res,indent=1))
        finally:
            try:
                for p in(mon,pf):
                    if p:p.terminate()
            finally:
                try:
                    if cluster_started:sh(str(kind),'delete','cluster','--name','argocd-it',check=False,timeout=60)
                finally:shutil.rmtree(t,ignore_errors=True)
    print(res['status'],res['failed'],res['missing']);return 0 if res['status']=='PASS' else 1
if __name__=='__main__':sys.exit(run(*sys.argv[1:]))
