#!/usr/bin/env python3
"""Hosted-CI input acquisition for the Valkey image. No workstation paths, no trust-on-first-use.
Authenticity: base layer comes from the digest-pinned alpine image (content-addressed; layer sha256 re-checked); the APK
signing key is extracted from that layer and its sha256 pinned in apk-lock.json; every APK must match its pinned sha256+size
here and is RSA-signature verified again by build_image.py. https + host allowlist, no redirects off-list, size caps, request cap.
Usage: fetch_inputs.py LOCK ROOT  -> files placed under ROOT/<relative path from the lock>, consumed with VALKEY_EVIDENCE_ROOT=ROOT"""
import hashlib,io,json,subprocess,sys,tarfile,tempfile,urllib.parse,urllib.request
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path



sys.path.insert(
    0, str(Path(__file__).resolve().parents[3] / 'scripts')
)
from secure_paths import relative_parts, confined_path
from acquisition_urls import alpine_package_url
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bounded_acquisition import Budget, NotFound
HOSTS={'dl-cdn.alpinelinux.org'};REPOS=('main','community');BASE='https://dl-cdn.alpinelinux.org/alpine/v3.24/%s/x86_64/%s.apk'
CAP=30_000_000;MAXREQ=40
class Guard(urllib.request.HTTPRedirectHandler):
    def redirect_request(s,r,fp,c,m,h,n):
        fp.close()
        return super().redirect_request(r,fp,c,m,h,alpine_package_url(n))
BUDGET=Budget(CAP,MAXREQ)
OP=urllib.request.build_opener(urllib.request.ProxyHandler({}), Guard())
def http_get(u):
    return BUDGET.get(OP,alpine_package_url(u))
def rel(p):
    try:
        return Path(*relative_parts(p))
    except ValueError as exc:
        raise SystemExit('FAIL: invalid lock path') from exc

def put(root,path,data):
    relative = rel(path)
    base = Path(root).absolute()

    if base.resolve() != base:
        raise SystemExit('FAIL: unsafe evidence root')

    base.mkdir(mode=0o700, parents=True, exist_ok=True)

    if base.resolve(strict=True) != base or not base.is_dir():
        raise SystemExit('FAIL: unsafe evidence root')
    current = base

    for part in relative.parts[:-1]:
        current = current / part
        current.mkdir(mode=0o700, exist_ok=True)
        confined_path(base, current.relative_to(base).as_posix())

    target = confined_path(
        base, relative.as_posix(), must_exist=False
    )

    with target.open('xb') as stream:
        stream.write(data)

def base_layer(lock):
    ref=lock['base']['image_digest']
    with tempfile.TemporaryDirectory() as t:
        subprocess.run(['docker','pull','--quiet',ref],check=True,capture_output=True)
        subprocess.run(['docker','save',ref,'-o',t+'/i.tar'],check=True)
        tf=tarfile.open(t+'/i.tar');want=lock['base']['layer_sha256']
        for m in tf.getmembers():
            if m.isfile() and not m.name.endswith(('.json','manifest.json')):
                d=tf.extractfile(m).read()
                if hashlib.sha256(d).hexdigest()==want:return d
    raise SystemExit('FAIL: pinned base layer not found in digest-pinned image')
def acquire(lock,root,fetch=http_get,layer=base_layer,packet=None):
    n=0;cached={}
    if packet:
        from offline_sources import valkey_inputs
        lay,cached=valkey_inputs(packet,lock)
        missing = sorted({apk['id'] for apk in lock['apks']} - cached.keys())
        if missing:
            raise SystemExit('FAIL: offline packet missing locked APKs: ' + ', '.join(missing))
    else:lay=layer(lock)
    if hashlib.sha256(lay).hexdigest()!=lock['base']['layer_sha256']:raise SystemExit('FAIL: base layer hash')
    put(root,lock['base']['layer_path'],lay)
    kp=lock['apk_key']['path'];kn='etc/apk/keys/'+kp.rsplit('/',1)[1]
    key=tarfile.open(fileobj=io.BytesIO(lay)).extractfile(kn).read()
    if hashlib.sha256(key).hexdigest()!=lock['apk_key']['sha256']:raise SystemExit('FAIL: APK key hash')
    put(root,kp,key)
    for a in lock['apks']:
        data=cached.get(a['id'])
        for repo in (() if data is not None else REPOS):
            n+=1
            if n>MAXREQ:raise SystemExit('FAIL: request cap')
            try:d=fetch(BASE%(repo,a['id']))
            except NotFound:continue
            except SystemExit:raise
            if hashlib.sha256(d).hexdigest()==a['sha256'] and len(d)==a['bytes']:data=d;break
            raise SystemExit('FAIL: hash mismatch '+a['id'])
        if data is None:raise SystemExit('FAIL: not found '+a['id'])
        if hashlib.sha256(data).hexdigest()!=a['sha256'] or len(data)!=a['bytes']:raise SystemExit('FAIL: hash mismatch '+a['id'])
        put(root,a['path'],data)
    return BUDGET.requests if fetch is http_get else n
if __name__=='__main__':print(json.dumps({'requests':acquire(json.loads(operator_path(sys.argv[1],must_exist=True).read_text()),operator_path(sys.argv[2]),packet=sys.argv[sys.argv.index('--packet-dir')+1] if '--packet-dir' in sys.argv else None)}))
