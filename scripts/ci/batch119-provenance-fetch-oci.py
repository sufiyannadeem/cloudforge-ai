#!/usr/bin/env python3
"""Bounded provenance acquisition. Allowlisted HTTPS only; quarantine dir arg; counts bytes/requests/time."""
import hashlib, json, re, subprocess, sys, tempfile, time, os, urllib.request, urllib.parse
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path

T = operator_path(sys.argv[1]); Q = T / 'net2'; Q.mkdir(mode=0o700, exist_ok=True)
LIM = dict(bytes=800 * 2**20, obj=300 * 2**20, req=200, wall=900, per=60)
ALLOW = [r'^https://github\.com/web-flow\.gpg$', r'^https://docs\.github\.com/en/authentication/.*',
 r'^https://api\.github\.com/repos/(redis/redis|RedisJSON/RedisJSON|RediSearch/RediSearch|RedisTimeSeries/RedisTimeSeries|RedisBloom/RedisBloom)/(releases/tags/[\w.\-]+|git/ref/tags/[\w.\-]+|git/tags/[0-9a-f]{40}|attestations/sha256:[0-9a-f]{64})$',
 r'^https://raw\.githubusercontent\.com/redis/redis-hashes/master/README$', r'^https://download\.redis\.io/releases/redis-8\.6\.8\.tar\.gz$',
 r'^https://github\.com/redis/redis/archive/refs/tags/8\.6\.8\.tar\.gz$',
 r'^https://auth\.docker\.io/token\?.*', r'^https://registry-1\.docker\.io/v2/library/alpine/(manifests|blobs)/sha256:[0-9a-f]{64}$',
 r'^https://alpinelinux\.org/downloads/$', r'^https://dl-cdn\.alpinelinux\.org/alpine/v[\d.]+/releases/x86_64/alpine-minirootfs-[\d.]+-x86_64\.tar\.gz(\.sha256|\.asc)$']
st = dict(bytes=0, req=0, t0=time.monotonic(), log=[])
class NoRedir(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
op = urllib.request.build_opener(NoRedir)
def get(url, hdr=None, name=None):
    if not any(re.match(p, url) for p in ALLOW): raise RuntimeError('not allowlisted ' + url)
    if st['req'] >= LIM['req'] or time.monotonic() - st['t0'] > LIM['wall'] or st['bytes'] > LIM['bytes']: raise RuntimeError('limit')
    st['req'] += 1; hdr = dict(hdr or {}); hdr['User-Agent'] = 'cf-batch119-provenance'
    tries = 0
    while True:
        try: r = op.open(urllib.request.Request(url, headers=hdr), timeout=LIM['per']); break
        except urllib.error.HTTPError as e:
            if e.code in (301, 302, 307, 308) and tries < 2:   # same-host-family redirect, re-checked against allowlist
                loc = urllib.parse.urljoin(url, e.headers['Location'])
                if not any(re.match(p, loc) for p in ALLOW) and not re.match(r'^https://(objects|codeload)\.githubusercontent\.com/|^https://codeload\.github\.com/|^https://production\.cloudflare\.docker\.com/|^https://[\w.-]+\.cloudflarestorage\.com/', loc):
                    st['log'].append((url, 'redirect-blocked', loc)); return e.code, b''
                hdr.pop('Authorization', None); url = loc; tries += 1; st['req'] += 1; continue
            body = e.read(65536); st['log'].append((url, e.code, len(body))); return e.code, body
        except Exception as e: st['log'].append((url, 'ERR', str(e)[:80])); return 0, b''
    data = r.read(LIM['obj'] + 1)
    if len(data) > LIM['obj']: raise RuntimeError('object limit')
    st['bytes'] += len(data); st['log'].append((url, r.status, len(data), hashlib.sha256(data).hexdigest()))
    if name: (Q / name).write_bytes(data)
    return r.status, data
res = {}
IDX='sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
c,tok=get('https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/alpine:pull'); bh={'Authorization':'Bearer '+json.loads(tok)['token']}
acc='application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json'
ix=json.loads((T/'net'/'alpine-index.json').read_bytes()); ms=ix['manifests']
amd=[m for m in ms if m.get('platform',{}).get('architecture')=='amd64'][0]; att=[m for m in ms if m.get('annotations',{}).get('vnd.docker.reference.digest')==amd['digest']][0]
o={}
c,mf=get(f'https://registry-1.docker.io/v2/library/alpine/manifests/{amd["digest"]}',{**bh,'Accept':acc},'amd64-manifest.json'); o['manifest_http']=c; o['manifest_digest_ok']='sha256:'+hashlib.sha256(mf).hexdigest()==amd['digest']
mj=json.loads(mf); cd=mj['config']['digest']
c,cfg=get(f'https://registry-1.docker.io/v2/library/alpine/blobs/{cd}',bh,'config.json'); o['config_http']=c; o['config_sha256']=hashlib.sha256(cfg).hexdigest(); o['config_is_local_image_id']='sha256:'+o['config_sha256']=='sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'
print(st['log'][-2:]);cj=json.loads(cfg); o['diff_ids']=cj['rootfs']['diff_ids']; o['created']=cj.get('created')
loc=json.loads(subprocess.run(['docker','image','inspect','--format','{{json .RootFS.Layers}}','sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'],capture_output=True,text=True).stdout)
o['local_layers_match']=loc==o['diff_ids']
c,am=get(f'https://registry-1.docker.io/v2/library/alpine/manifests/{att["digest"]}',{**bh,'Accept':acc},'attestation-manifest.json'); aj=json.loads(am)
o['attestation_layers']=[(l['mediaType'],l.get('annotations',{}).get('in-toto.io/predicate-type')) for l in aj['layers']]
for l in aj['layers']:
    if 'provenance' in l.get('annotations',{}).get('in-toto.io/predicate-type',''):
        c,pv=get(f'https://registry-1.docker.io/v2/library/alpine/blobs/{l["digest"]}',bh,'provenance.intoto.json'); s=json.loads(pv)
        o['prov_envelope_keys']=list(s.keys())[:6]; o['prov_signed']=('signatures' in s or 'dsseEnvelope' in s)
        pr=s.get('predicate',{}); o['prov_builder']=json.dumps(pr.get('builder') or pr.get('runDetails',{}).get('builder'))[:160]
        o['prov_source']=json.dumps(pr.get('metadata',{}).get('https://mobyproject.org/buildkit@v1#metadata',{}).get('vcs') or pr.get('invocation',{}).get('environment'))[:300]
        mat=pr.get('materials') or []; o['prov_materials']=json.dumps(mat)[:400]
res['oci']=o; res['_t']={'requests':st['req'],'bytes':st['bytes'],'seconds':round(time.monotonic()-st['t0'],1)}
(T/'network-oci-results.json').write_text(json.dumps(res,indent=1)); print(json.dumps(res,indent=0))
