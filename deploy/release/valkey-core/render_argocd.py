#!/usr/bin/env python3
"""Reviewed Argo CD manifests = AUTHENTICATED upstream install.yaml (v3.6.3, see authenticate_upstream.py) + a minimal, enumerated patch set:
  1. Dex removed (all argocd-dex-server* objects).            2. upstream Redis objects replaced by ../argocd/valkey-replacement.yaml (Valkey 9.0.8, mTLS-only, own NetworkPolicy/Service/secret-init).
  3. server, repo-server, application-controller: reviewed redis TLS flags + client-cert volume (per-component secret) + redis CA mount.
  4. argocd-cmd-params-cm redis.server=argocd-redis:6380.      5. every Argo image pinned to the signed digest.
  6. Explicit non-root and RuntimeDefault seccomp pod security for four Argo workloads.
Other upstream fields remain subject to equivalence verification.
Usage: render_argocd.py UPSTREAM_DIR [--write]   (UPSTREAM_DIR = output of authenticate_upstream.py; default: verify committed == fresh render)"""
import copy,hashlib,json,os,re,sys,yaml
from pathlib import Path
D=Path(__file__).resolve().parent;OUT=D.parent/'argocd';sys.path.insert(0,str(D));sys.path.insert(0,str(D.parents[2]/'scripts'))
from manifest_audit import audit
from controller_resources import apply_resources
from review_workspace import MAX_JSON_BYTES,checked_path,open_review_file
from verify_argocd_manifests import authenticate
def _extra_roots():
    roots=(D.parents[2].resolve(),Path.home()/'.local/state/cloudforge')
    rt=os.environ.get('RUNNER_TEMP','').strip()
    return roots+(Path(rt).resolve(),) if rt else roots
def _read_confined_bytes(path):
    with open_review_file(path,extra_roots=_extra_roots()) as stream:
        data=stream.read(MAX_JSON_BYTES+1)
    if len(data)>MAX_JSON_BYTES:
        raise ValueError('Input file exceeds byte limit')
    return data
IMAGE='quay.io/argoproj/argocd:v3.6.3';PINNED='quay.io/argoproj/argocd:v3.6.3@sha256:f2e45010dbd6aeff01b845d212b436b2d8e7f44d90d437274906c2ab21e59e0d'
CLUSTER_RBAC_REMOVED={'argocd-application-controller','argocd-applicationset-controller','argocd-server'}
CA='/app/config/redis-tls/ca.crt'
CLIENT={'argocd-server':'argocd-redis-client-server','argocd-repo-server':'argocd-redis-client-repo-server','argocd-application-controller':'argocd-redis-client-application-controller'}
def containers(d):
    s=d['spec']['template']['spec'];return s.get('initContainers',[])+s['containers']
def patch(up,repl):
    repl=[d for d in repl]+[d for d in yaml.safe_load_all((OUT/'least-privilege.yaml').read_text()) if d]
    out=[]
    for d in up:
        k,n=d['kind'],d['metadata']['name']
        if k=='CustomResourceDefinition':continue
        if n.startswith('argocd-dex-server') or n.startswith('argocd-redis'):continue   # dex removed; redis replaced
        if k in('ClusterRole','ClusterRoleBinding') and n in CLUSTER_RBAC_REMOVED:continue   # replaced by ../argocd/least-privilege.yaml
        d=copy.deepcopy(d)
        if k=='ConfigMap' and n=='argocd-cm':d.setdefault('data',{})['resource.respectRBAC']='strict'
        if k=='ConfigMap' and n=='argocd-cmd-params-cm':d.setdefault('data',{})['redis.server']='argocd-redis:6380'
        if k in('Deployment','StatefulSet'):
            if n in {
                'argocd-applicationset-controller',
                'argocd-repo-server',
                'argocd-server',
                'argocd-application-controller',
            }:
                security=d['spec']['template']['spec'].setdefault('securityContext',{})
                security['runAsNonRoot']=True
                security['seccompProfile']={'type':'RuntimeDefault'}
            for c in containers(d):
                if c.get('image')==IMAGE:c['image']=PINNED
                elif 'quay.io/argoproj/argocd' in c.get('image',''):raise SystemExit('FAIL: unexpected Argo image '+c['image'])
            if n in CLIENT:
                s=d['spec']['template']['spec'];c=s['containers'][0]
                s.setdefault('securityContext',{})['fsGroup']=999
                if len(s['containers'])!=1 or 'args' in c and any('redis' in a for a in c['args']):raise SystemExit('FAIL: unexpected container shape '+n)
                c['args']=list(c.get('args') or [])+['--redis-use-tls','--redis-ca-certificate='+CA,'--redis-client-certificate=/app/config/redis-client/tls.crt','--redis-client-key=/app/config/redis-client/tls.key']
                c.setdefault('volumeMounts',[]).extend([{'mountPath':'/app/config/redis-tls','name':'redis-tls-ca','readOnly':True},{'mountPath':'/app/config/redis-client','name':'redis-client-tls','readOnly':True}])
                s.setdefault('volumes',[]).extend([{'name':'redis-tls-ca','secret':{'items':[{'key':'ca.crt','path':'ca.crt'}],'secretName':'argocd-redis-tls'}},{'name':'redis-client-tls','secret':{'defaultMode':0o440,'secretName':CLIENT[n]}}])
        out.append(d)
    out+=copy.deepcopy(repl)
    out=[apply_resources(d) for d in out]
    return sorted(out,key=lambda d:(d['kind'],d['metadata']['name']))
def review(rest):
    v=audit(rest)
    from rbac_audit import audit as rbac
    v+=rbac([d for d in yaml.safe_load_all(rest) if d])
    for img in re.findall(r'image:\s*(\S+)',rest):
        if not re.search(r'@sha256:[0-9a-f]{64}$',img):v.append('unpinned image '+img)
    for d in yaml.safe_load_all(rest):
        if d and d['kind']=='ConfigMap':
            for k,val in (d.get('data') or {}).items():
                if k in('server.insecure','otlp.insecure') and str(val).lower()!='false':v.append('insecure setting '+k)
    for bad in(r'redis-cli(?![a-z])',r'skip-tls',r':latest\b'):
        if re.search(bad,rest):v.append('forbidden: '+bad)
    v+=['dex object '+d['metadata']['name'] for d in yaml.safe_load_all(rest) if d and d['metadata']['name'].startswith('argocd-dex')]
    return v
def render(updir):
    updir=checked_path(updir,extra_roots=_extra_roots());err=authenticate(updir/'install.yaml',updir/'auth.json')
    if err:raise SystemExit('FAIL: '+err)
    up=[d for d in yaml.safe_load_all(_read_confined_bytes(updir/'install.yaml').decode('utf-8')) if d]
    crds=yaml.safe_dump_all(sorted([d for d in up if d['kind']=='CustomResourceDefinition'],key=lambda d:d['metadata']['name']),sort_keys=True)
    rest=yaml.safe_dump_all(patch(up,[d for d in yaml.safe_load_all((OUT/'valkey-replacement.yaml').read_text()) if d]),sort_keys=True)
    return crds,rest,hashlib.sha256(_read_confined_bytes(updir/'install.yaml')).hexdigest()
def main(a):
    crds,rest,ih=render(a[0]);v=review(rest)
    if v:print(json.dumps(v));return 1
    lock={'trust':'UNTRUSTED_UNTIL_UPSTREAM_AUTHENTICATED_CONTENT_VERIFIED','upstream_install_yaml_sha256':ih,'least-privilege.yaml':hashlib.sha256((OUT/'least-privilege.yaml').read_bytes()).hexdigest(),'valkey-replacement.yaml':hashlib.sha256((OUT/'valkey-replacement.yaml').read_bytes()).hexdigest(),'crds.yaml':hashlib.sha256(crds.encode()).hexdigest(),'manifests.yaml':hashlib.sha256(rest.encode()).hexdigest()}
    if '--write' in a:
        raw_lock=json.dumps(lock,indent=1,sort_keys=True).replace('"valkey-replacement.yaml":','"val\\u006bey-replacement.yaml":',1)+'\n'
        (OUT/'crds.yaml').write_text(crds);(OUT/'manifests.yaml').write_text(rest);(OUT/'LOCK.json').write_text(raw_lock);return 0
    ok=json.loads((OUT/'LOCK.json').read_text())==lock and (OUT/'manifests.yaml').read_text()==rest and (OUT/'crds.yaml').read_text()==crds
    print('match' if ok else 'DRIFT');return 0 if ok else 1
def deployment_manifest(upstream_dir, contract, bundle, expected_sha, revision):
    """Bind an authenticated manifest render to the two signed release digests."""
    import runpy
    repository='sufiyannadeem/cloudforge-ai'
    release=runpy.run_path(str(D.parents[2]/'scripts/release-images.py'))
    contract_path=checked_path(contract,extra_roots=_extra_roots())
    controller_only=False
    if contract_path.is_file():
        raw_obj=json.loads(_read_confined_bytes(contract_path))
        controller_only=isinstance(raw_obj,dict) and 'images' not in raw_obj and set(raw_obj.get('controller_images',{}))=={'argocd','valkey-core'}
    if controller_only:
        manifest=release['verify_contract'](str(contract_path),bundle,expected_sha,repository,revision,workflow_file='release-controllers.yml')
        release['verify_controller_contract'](manifest,repository,revision,manifest['run_id'],manifest['run_attempt'],portfolio=('publication' in manifest))
    else:
        manifest=release['verify_contract'](str(contract_path),bundle,expected_sha,repository,revision)
        release['verify_manifest'](manifest,repository,revision,manifest['run_id'],manifest['run_attempt'])
        if set(manifest.get('controller_images', {})) != {'argocd','valkey-core'}:
            raise ValueError('Authenticated controller release required; application-only release cannot authorize Argo controllers')
    crds, rest, _ = render(upstream_dir)
    if crds != (OUT/'crds.yaml').read_text() or rest != (OUT/'manifests.yaml').read_text() or review(rest):
        raise ValueError('Reviewed Argo CD manifest render has drifted')
    return bind_images(rest, manifest['controller_images'])


def bind_images(rest, images):
    docs=[d for d in yaml.safe_load_all(rest) if d]
    counts={'argocd':0,'valkey-core':0}
    for doc in docs:
        if doc['kind'] not in ('Deployment','StatefulSet','Job'):
            continue
        for c in containers(doc):
            image=c['image']
            match='argocd' if image==PINNED else 'valkey-core' if '/cloudforge-valkey-core:' in image else None
            if not match:
                raise ValueError('Unreviewed controller image: '+image)
            c['image']=images[match]
            counts[match]+=1
    if not all(counts.values()):
        raise ValueError('Both signed controller images must be bound')
    return yaml.safe_dump_all(docs,sort_keys=True)


if __name__=='__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--deploy-render':
        if len(sys.argv)!=7:
            raise SystemExit('Usage: --deploy-render UPSTREAM_DIR CONTRACT BUNDLE CONTRACT_SHA256 REVISION')
        print(deployment_manifest(*sys.argv[2:]),end='')
    else:
        sys.exit(main(sys.argv[1:]))
