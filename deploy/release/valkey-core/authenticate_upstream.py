#!/usr/bin/env python3
"""Authenticate upstream Argo CD v3.6.3 install manifests WITHOUT any install.yaml.sig or locally generated trust root.
Chain: (1) `cosign verify` of the publisher's own keyless signature on the pinned image index digest, pinned to the GitHub OIDC identity
argoproj/argo-cd image-reuse.yaml@refs/tags/v3.6.3; the signed annotation `sha` is the release source commit. (2) The upstream tag must resolve to that commit.
(3) manifests/install.yaml is fetched over TLS at that exact commit and its git blob id (sha1('blob N\\0'+bytes)) must equal the blob id the
GitHub contents API reports for that commit. Output auth.json records every value; verify_argocd_manifests.py re-derives the blob id.
Usage: authenticate_upstream.py OUTDIR  (OUTDIR must be new/empty)"""
import hashlib,json,subprocess,sys,urllib.request,os
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path

INDEX='sha256:f2e45010dbd6aeff01b845d212b436b2d8e7f44d90d437274906c2ab21e59e0d';REPO='quay.io/argoproj/argocd'
IDENT='https://github.com/argoproj/argo-cd/.github/workflows/image-reuse.yaml@refs/tags/v3.6.3';ISSUER='https://token.actions.githubusercontent.com'
API='https://api.github.com/repos/argoproj/argo-cd';CAP=8_000_000
def blob_id(b):return hashlib.sha1(b'blob %d\0'%len(b)+b, usedforsecurity=False).hexdigest()
def get(u,accept=None):
    r=urllib.request.Request(u,headers={'Accept':accept} if accept else {});d=urllib.request.urlopen(r,timeout=60).read(CAP+1)
    if len(d)>CAP:raise SystemExit('FAIL: object too large')
    return d
def main(out,packet=None):
    packet=packet or os.environ.get('ARGO_INPUTS')
    if os.environ.get('GITHUB_ACTIONS')=='true' and not packet:
        raise SystemExit('FAIL: hosted upstream sources require the reviewed offline packet')
    out=operator_path(out);out.mkdir(parents=True);req=0
    c=subprocess.run(['cosign','verify','--certificate-identity',IDENT,'--certificate-oidc-issuer',ISSUER,f'{REPO}@{INDEX}'],capture_output=True,text=True,timeout=120)
    if c.returncode:raise SystemExit('FAIL: publisher signature verification failed')
    sigs=json.loads(c.stdout);req+=3
    if not sigs or any(s['critical']['image']['docker-manifest-digest']!=INDEX for s in sigs):raise SystemExit('FAIL: signed digest differs from pin')
    commits={s['optional'].get('sha') for s in sigs}
    if len(commits)!=1 or None in commits or any(x['optional'].get('repo')!='argoproj/argo-cd' for x in sigs):raise SystemExit('FAIL: signed source commit missing/ambiguous')
    commit=commits.pop();packet_sha=None
    if packet:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from offline_sources import upstream_install
        raw,blob,packet_sha=upstream_install(packet,commit)
    else:
        ref=json.loads(get(API+'/git/ref/tags/v3.6.3'));req+=1
        if ref['object']['type']!='commit' or ref['object']['sha']!=commit:raise SystemExit('FAIL: tag v3.6.3 does not resolve to the signed commit')
        meta=json.loads(get(f'{API}/contents/manifests/install.yaml?ref={commit}'));req+=1
        raw=get(f'https://raw.githubusercontent.com/argoproj/argo-cd/{commit}/manifests/install.yaml');req+=1
        blob=meta['sha']
    if blob_id(raw)!=blob:raise SystemExit('FAIL: install.yaml blob id does not match the commit tree')
    (out/'install.yaml').write_bytes(raw)
    auth={'method':'publisher keyless cosign signature -> signed source commit -> git blob id','image_index':INDEX,'certificate_identity':IDENT,'oidc_issuer':ISSUER,'source_commit':commit,'blob_id':blob,'install_yaml_sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'requests':req}
    if packet_sha:auth.update(source_packet_sha256=packet_sha,method='publisher keyless cosign signature -> pinned packet Git tag/commit/tree -> git blob id')
    (out/'auth.json').write_text(json.dumps(auth,indent=1,sort_keys=True));print(json.dumps(auth))
if __name__=='__main__':main(sys.argv[1],sys.argv[sys.argv.index('--packet-dir')+1] if '--packet-dir' in sys.argv else None)
