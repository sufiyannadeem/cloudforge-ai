#!/usr/bin/env python3
"""Release-gate evidence producer (runs ONLY inside the hosted release workflow; the index is then keyless-signed by cosign and verified in publish).
record DIR NAME REV [--json F] [--raw FILE ...] [--image-id ID]: bind gate to repository/workflow/run/attempt/revision/image id and COPY+hash the raw evidence files into DIR/raw/.
index DIR REV: hash every required gate file into DIR/release-gates.json; exits 1 if any is missing.  A bare PASS file is never sufficient: the publisher re-evaluates raw evidence."""
import argparse,hashlib,json,os,shutil,sys
from pathlib import Path
REQUIRED=('input_acquisition','license_compliance','valkey_image_scan','valkey_runtime_and_revocation','argocd_image_provenance','argocd_v3_6_3_compatibility','argocd_manifests_reviewed','argocd_image_scan','vulnerability_intelligence')
def workflow(repo):return f'https://github.com/{repo}/.github/workflows/release-images.yml@refs/heads/main'
def record(d,name,rev,src=None,raw=(),image_id=None,env=os.environ):
    if name not in REQUIRED:raise SystemExit('FAIL: unknown gate')
    body=json.load(open(src)) if src else {}
    if body.get('violations'):raise SystemExit('FAIL: gate has violations')
    repo=env['GITHUB_REPOSITORY'].lower();p=Path(d);(p/'raw').mkdir(parents=True,exist_ok=True);hashes={}
    for f in raw:
        f=Path(f);shutil.copyfile(f,p/'raw'/f.name);hashes[f.name]=hashlib.sha256(f.read_bytes()).hexdigest()
    body.update(gate=name,revision=rev,status='PASS',repository=repo,workflow=workflow(repo),run_id=env['GITHUB_RUN_ID'],run_attempt=env['GITHUB_RUN_ATTEMPT'],raw=hashes)
    if image_id:body['image_id']=image_id
    (p/(name+'.json')).write_text(json.dumps(body,sort_keys=True))
def index(d,rev):
    g={}
    for n in REQUIRED:
        f=Path(d)/(n+'.json')
        if not f.is_file():raise SystemExit('FAIL: missing gate evidence '+n)
        g[n]={'file':f.name,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()}
    (Path(d)/'release-gates.json').write_text(json.dumps({'revision':rev,'gates':g},sort_keys=True))
if __name__=='__main__':
    ap=argparse.ArgumentParser();ap.add_argument('cmd',choices=['record','index']);ap.add_argument('dir');ap.add_argument('a');ap.add_argument('b',nargs='?')
    ap.add_argument('--json');ap.add_argument('--raw',nargs='*',default=[]);ap.add_argument('--image-id');o=ap.parse_args()
    if o.cmd=='record':record(o.dir,o.a,o.b,o.json,o.raw,o.image_id)
    else:index(o.dir,o.a)
