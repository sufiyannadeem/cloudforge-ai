#!/usr/bin/env python3
"""Hosted-CI authentication of the ACTUAL Argo CD v3.6.3 image identity (no component execution here).
1. Reconcile digests: the pinned manifest-list digest must equal sha256 of the fetched index bytes, and its linux/amd64 entry must equal the pinned platform digest.
2. Authenticate: publisher keyless `cosign verify` on the index digest, pinned to argoproj/argo-cd image-reuse.yaml@refs/tags/v3.6.3 (GitHub OIDC); platform digest bound via step 1. Any error => fail closed.
3. The reviewed manifests must carry the mTLS redis flags for server, repo-server and application-controller.
Real component behaviour (reconciliation, repository operations, cache operations, TLS negatives) is proved by argocd_k8s_integration.py in an ephemeral cluster.
Usage: argocd_compat.py --out RESULT.json [--dry-run]"""
import base64,hashlib,json,os,re,secrets,subprocess,sys,tempfile,time,yaml
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path

D=Path(__file__).resolve().parent
INDEX='sha256:f2e45010dbd6aeff01b845d212b436b2d8e7f44d90d437274906c2ab21e59e0d';PLATFORM='sha256:2d1a0b9389ad3a74283b2ac56bc5b3fb0803173512a2481970ca879844271ebd'
REPO='quay.io/argoproj/argocd';ARGO=f'{REPO}@{INDEX}';VALKEY='cloudforge-valkey-core:final'
IDENT='https://github.com/argoproj/argo-cd/.github/workflows/image-reuse.yaml@refs/tags/v3.6.3';ISSUER='https://token.actions.githubusercontent.com'
COMPONENTS={'argocd-server':'argocd-server','argocd-repo-server':'argocd-repo-server','argocd-application-controller':'argocd-application-controller'}
def reconcile(raw):
    if 'sha256:'+hashlib.sha256(raw).hexdigest()!=INDEX:raise SystemExit('FAIL: index bytes do not match pinned index digest')
    idx=json.loads(raw);m=[x for x in idx.get('manifests',[]) if x.get('platform',{}).get('os')=='linux' and x['platform'].get('architecture')=='amd64' and 'variant' not in x['platform']]
    if len(m)!=1 or m[0]['digest']!=PLATFORM:raise SystemExit('FAIL: linux/amd64 platform digest differs from pin')
def provenance_cmd(digest=INDEX):return ['cosign','verify','--certificate-identity',IDENT,'--certificate-oidc-issuer',ISSUER,f'{REPO}@{digest}']
def check_provenance(runner):
    """Publisher keyless signature (cosign verify) pinned to the argoproj/argo-cd release workflow at tag v3.6.3 on the INDEX digest; the platform digest is bound by reconcile()."""
    r=runner(*provenance_cmd(),check=False)
    if r.returncode:raise SystemExit('FAIL: no authenticated publisher signature for the pinned Argo CD index digest')
    sigs=json.loads(r.stdout)
    if not sigs or any(s['critical']['image']['docker-manifest-digest']!=INDEX for s in sigs):raise SystemExit('FAIL: signed digest is not the pinned index')
def reviewed(component):
    docs=[d for d in yaml.safe_load_all((D.parent/'argocd/manifests.yaml').read_text()) if d]
    d=[x for x in docs if x['kind'] in('Deployment','StatefulSet') and x['metadata']['name']==component][0]
    a=[x for c in d['spec']['template']['spec']['containers'] for x in (c.get('args') or [])]
    need=['--redis-use-tls','--redis-ca-certificate=/app/config/redis-tls/ca.crt','--redis-client-certificate=/app/config/redis-client/tls.crt','--redis-client-key=/app/config/redis-client/tls.key']
    if any(n not in a for n in need) or any('insecure' in x for x in a):raise SystemExit('FAIL: reviewed mTLS flags missing for '+component)
    return [x for x in a if x.startswith('--redis-')]
def run(*a,check=True,**k):
    r=subprocess.run(list(a),capture_output=True,text=True,**k)
    if check and r.returncode:raise SystemExit('FAIL: '+' '.join(a[:3])+': '+r.stderr[-300:])
    return r
def fetch_index():
    """Index bytes straight from the registry by digest (no buildx dependency); reconcile() re-hashes them against the pin."""
    import urllib.request
    from bounded_acquisition import Budget
    class CloseRedirectBody(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,request,fp,code,msg,headers,url):
            fp.close()  # urllib must not drain an unbounded redirect body.
            return super().redirect_request(request,fp,code,msg,headers,url)
    opener=urllib.request.build_opener(CloseRedirectBody())
    opener.addheaders.append(('Accept','application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json'))
    return Budget(2_000_000,6,seconds=100).get(opener,f'https://quay.io/v2/argoproj/argocd/manifests/{INDEX}')
def main(args):
    out=operator_path(args[args.index('--out')+1])
    flags={c:reviewed(c) for c in COMPONENTS}
    if '--dry-run' in args:print(json.dumps({'index':INDEX,'platform':PLATFORM,'provenance':provenance_cmd(),'components':flags},indent=1));return
    raw=fetch_index();reconcile(raw);check_provenance(run)
    json.dump({'status':'PASS','results':{'index_digest_reconciled':True,'publisher_signature':True,'reviewed_mtls_flags_present':True},'argo_index':INDEX,'argo_platform':PLATFORM,'component_compatibility':'proved ONLY by argocd_k8s_integration.py (real cluster); not claimed here'},open(out,'w'),indent=1)
if __name__=='__main__':sys.exit(main(sys.argv[1:]))
