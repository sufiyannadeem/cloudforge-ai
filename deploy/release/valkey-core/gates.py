#!/usr/bin/env python3
"""Release-gate evidence producer (runs ONLY inside the hosted release workflow; the index is then keyless-signed by cosign and verified in publish).
record DIR NAME REV [--json F] [--raw FILE ...] [--image-id ID]: bind gate to repository/workflow/run/attempt/revision/image id and COPY+hash the raw evidence files into DIR/raw/.
index DIR REV: hash every required gate file into DIR/release-gates.json; exits 1 if any is missing.  A bare PASS file is never sufficient: the publisher re-evaluates raw evidence."""
import argparse,hashlib,json,os,re,shutil,sys
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path, confined_path, confined_file, read_operator_bytes

REQUIRED=('input_acquisition','license_compliance','valkey_image_scan','valkey_runtime_and_revocation','argocd_image_provenance','argocd_v3_6_3_compatibility','argocd_manifests_reviewed','argocd_image_scan','vulnerability_intelligence')
ALLOWED_WORKFLOWS=frozenset({'release-images.yml','release-controllers.yml'})
def workflow(repo,workflow_file='release-images.yml'):
    if workflow_file not in ALLOWED_WORKFLOWS:raise ValueError('Unsupported release workflow identity')
    return f'https://github.com/{repo}/.github/workflows/{workflow_file}@refs/heads/main'
def record(d,name,rev,src=None,raw=(),image_id=None,env=os.environ,workflow_file='release-images.yml'):
    if name not in REQUIRED:raise SystemExit('FAIL: unknown gate')
    d=operator_path(d)
    if src:src=operator_path(src,must_exist=True)
    raw=[operator_path(f,must_exist=True) for f in raw]
    body=json.loads(read_operator_bytes(src)) if src else {}
    if body.get('violations'):raise SystemExit('FAIL: gate has violations')
    repo=env['GITHUB_REPOSITORY'].lower();p=Path(d);(p/'raw').mkdir(parents=True,exist_ok=True);hashes={}
    for f in raw:
        f=Path(f)
        if f.name in hashes:
            raise ValueError('Duplicate evidence filename')
        target=confined_path(p, 'raw/'+f.name, must_exist=False)
        with f.open('rb') as source, target.open('xb') as output:
            shutil.copyfileobj(source, output)
        hashes[f.name]=hashlib.sha256(target.read_bytes()).hexdigest()
    body.update(gate=name,revision=rev,status='PASS',repository=repo,workflow=workflow(repo,workflow_file),run_id=env['GITHUB_RUN_ID'],run_attempt=env['GITHUB_RUN_ATTEMPT'],raw=hashes)
    if image_id:body['image_id']=image_id
    target=confined_path(p, name+'.json', must_exist=False)
    with target.open('x') as output:
        json.dump(body,output,sort_keys=True)
def index(d,rev):
    d=operator_path(d,must_exist=True)
    g={}
    for n in REQUIRED:
        f=confined_file(d,n+'.json')
        if not f.is_file():raise SystemExit('FAIL: missing gate evidence '+n)
        g[n]={'file':f.name,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
    target=confined_path(d,'release-gates.json',must_exist=False)
    with target.open('x') as output:
        json.dump({'revision':rev,'gates':g},output,sort_keys=True)
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('cmd',choices=['record','index']);ap.add_argument('dir');ap.add_argument('a');ap.add_argument('b',nargs='?')
    ap.add_argument('--json');ap.add_argument('--raw',nargs='*',default=[]);ap.add_argument('--image-id');ap.add_argument('--workflow',default='release-images.yml');o=ap.parse_args()
    if o.cmd=='record':record(o.dir,o.a,o.b,o.json,o.raw,o.image_id,workflow_file=o.workflow)
    else:index(o.dir,o.a)
