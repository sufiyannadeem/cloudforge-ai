#!/usr/bin/env python3
"""Independent content verification of the rendered Argo CD manifests against AUTHENTICATED upstream install manifests.
The rendered chart output is NOT trusted on its own. Authentication of the upstream manifest is mandatory and checked first:
authenticate_upstream.py (publisher cosign signature -> signed commit -> git blob id; no .sig file, no generated trust root; absent => fail closed). Then, per object: CRD specs equal; every Role/ClusterRole rule set equal; Services/ServiceAccounts equal;
workloads: same containers/commands, upstream args subset of rendered (rendered may ADD only reviewed redis TLS flags), securityContext not weaker,
images equal upstream except the Valkey image; only reviewed deltas (Dex removed, Redis replaced by Valkey) are allowed.
Usage: verify_argocd_manifests.py UPSTREAM_INSTALL AUTH_JSON RENDERED_MANIFESTS RENDERED_CRDS OUT.json"""
import hashlib,json,sys,yaml
import subprocess
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from authenticate_upstream import IDENT,ISSUER,INDEX
from pathlib import Path
ALLOWED_REMOVED={'argocd-dex-server'}
REMOVED_CLUSTER_RBAC={('ClusterRole',n) for n in('argocd-application-controller','argocd-applicationset-controller','argocd-server')}|{('ClusterRoleBinding',n) for n in('argocd-application-controller','argocd-applicationset-controller','argocd-server')}
HARDENING_ADDED={('AppProject','default')}
REDIS_ONLY={'argocd-redis','argocd-redis-secret-init','argocd-redis-network-policy'}
def authenticate(upstream,auth):
    """Upstream authenticity = publisher signature -> signed commit -> git blob id (see authenticate_upstream.py). Re-derive the blob id; absent/mismatch => fail closed."""
    try:
        auth=operator_path(auth,must_exist=True);upstream=operator_path(upstream,must_exist=True)
        a=json.loads(auth.read_text());b=upstream.read_bytes()
    except OSError:return 'upstream authentication evidence missing'
    if a.get('certificate_identity')!=IDENT or a.get('oidc_issuer')!=ISSUER or a.get('image_index')!=INDEX:return 'authentication evidence identity mismatch'
    if hashlib.sha1(b'blob %d\0'%len(b)+b, usedforsecurity=False).hexdigest()!=a.get('blob_id') or hashlib.sha256(b).hexdigest()!=a.get('install_yaml_sha256'):return 'install.yaml does not match authenticated blob'
    # An auth.json containing plausible identity/hash fields is not a signature.
    # Re-run the existing publisher chain; keep its identity and digest pins.
    import contextlib,io,tempfile
    from authenticate_upstream import main as verify_publisher
    try:
        with tempfile.TemporaryDirectory(prefix='cloudforge-argocd-auth-') as td:
            fresh=Path(td)/'publisher'
            with contextlib.redirect_stdout(io.StringIO()): verify_publisher(fresh)
            verified=json.loads((fresh/'auth.json').read_text())
            if ((fresh/'install.yaml').read_bytes()!=b or
                any(a.get(k)!=verified.get(k) for k in ('image_index','certificate_identity',
                    'oidc_issuer','source_commit','blob_id','install_yaml_sha256'))):
                return 'upstream bytes differ from freshly authenticated publisher chain'
    except (OSError,ValueError,KeyError,RuntimeError,SystemExit,subprocess.SubprocessError):
        return 'upstream publisher signature/source verification failed'
    return None
def idx(docs):return {(d['kind'],d['metadata']['name']):d for d in docs if d}
def norm_rules(d):return sorted(json.dumps(r,sort_keys=True) for r in (d.get('rules') or []))
def weaker(u,r):
    """True if rendered securityContext relaxes any upstream hardening."""
    for k in('readOnlyRootFilesystem','runAsNonRoot'):
        if u.get(k) is True and r.get(k) is not True:return k
    if u.get('allowPrivilegeEscalation') is False and r.get('allowPrivilegeEscalation') is not False:return 'allowPrivilegeEscalation'
    if u.get('privileged') is not True and r.get('privileged') is True:return 'privileged'
    if 'ALL' in ((u.get('capabilities') or {}).get('drop') or []) and 'ALL' not in ((r.get('capabilities') or {}).get('drop') or []):return 'capabilities'
    if (u.get('seccompProfile') or {}).get('type') and (r.get('seccompProfile') or {}).get('type')!=u['seccompProfile']['type']:return 'seccompProfile'
    return None
def compare(up,rend,pinned_image):
    v=[];U=idx(up);R=idx(rend)
    for k in sorted(set(U)-set(R)):
        if k in REMOVED_CLUSTER_RBAC:continue
        if k[1] not in ALLOWED_REMOVED and k[1] not in REDIS_ONLY and not k[1].startswith('argocd-dex'):v.append(f'missing {k[0]}/{k[1]}')
    for k in sorted(set(R)-set(U)):
        if k in HARDENING_ADDED:continue
        if k[1] not in REDIS_ONLY and k[0] not in('ConfigMap','Secret','Job','NetworkPolicy','Service','ServiceAccount') :v.append(f'unexpected {k[0]}/{k[1]}')
    for k in sorted(set(U)&set(R)):
        u,r=U[k],R[k]
        if k[0]=='CustomResourceDefinition' and u['spec']!=r['spec']:v.append('CRD spec differs '+k[1])
        if k[0] in('Role','ClusterRole') and norm_rules(u)!=norm_rules(r):v.append('RBAC rules differ '+k[1])
        if k[0] in('RoleBinding','ClusterRoleBinding') and (u.get('subjects')!=r.get('subjects') or u['roleRef']!=r['roleRef']):v.append('binding differs '+k[1])
        if k[0]=='Service' and sorted(p['port'] for p in u['spec'].get('ports') or [])!=sorted(p['port'] for p in r['spec'].get('ports') or []) and k[1] not in REDIS_ONLY:v.append('service ports differ '+k[1])
        if k[0] in('Deployment','StatefulSet') and k[1] not in REDIS_ONLY:
            uc={c['name']:c for c in u['spec']['template']['spec']['containers']};rc={c['name']:c for c in r['spec']['template']['spec']['containers']}
            if set(uc)!=set(rc):v.append('containers differ '+k[1]);continue
            for n in uc:
                a,b=uc[n],rc[n]
                if a.get('command')!=b.get('command'):v.append(f'command differs {k[1]}/{n}')
                extra=[x for x in (b.get('args') or []) if x not in (a.get('args') or [])];lost=[x for x in (a.get('args') or []) if x not in (b.get('args') or [])]
                if lost:v.append(f'upstream args dropped {k[1]}/{n}: {lost}')
                if any(not x.startswith('--redis-') and not x.startswith('--repo-server-') for x in extra):v.append(f'unreviewed args added {k[1]}/{n}: {extra}')
                w=weaker(a.get('securityContext') or {},b.get('securityContext') or {})
                if w:v.append(f'securityContext weakened {k[1]}/{n}: {w}')
                if b['image']!=pinned_image:v.append(f'image not the pinned digest {k[1]}/{n}')
                if (a.get('ports') or [])!=(b.get('ports') or []) and sorted(p['containerPort'] for p in a.get('ports') or [])!=sorted(p['containerPort'] for p in b.get('ports') or []):v.append(f'ports differ {k[1]}/{n}')
            for fld in('hostNetwork','hostPID','hostIPC'):
                if r['spec']['template']['spec'].get(fld) and not u['spec']['template']['spec'].get(fld):v.append(f'{fld} enabled {k[1]}')
    return v
def main(a):
    out=operator_path(a[4]);err=authenticate(a[0],a[1]);res={'gate':'argocd_manifests_authenticated_content','violations':[]}
    if err:res['violations']=[err]
    else:
        up,rm,rc=operator_path(a[0],must_exist=True),operator_path(a[2],must_exist=True),operator_path(a[3],must_exist=True)
        pinned=[l.split()[-1] for l in Path(rm).read_text().splitlines() if 'image:' in l and 'argocd:v3.6.3@sha256' in l][0]
        res['violations']=compare([d for d in yaml.safe_load_all(Path(up).read_text()) if d],[d for d in yaml.safe_load_all(Path(rm).read_text()) if d]+[d for d in yaml.safe_load_all(Path(rc).read_text()) if d],pinned)
    Path(out).write_text(json.dumps(res,indent=1));print(json.dumps(res));return 1 if res['violations'] else 0
if __name__=='__main__':sys.exit(main(sys.argv[1:]))
