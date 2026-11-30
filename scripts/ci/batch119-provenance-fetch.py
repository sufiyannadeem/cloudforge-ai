#!/usr/bin/env python3
"""Bounded provenance acquisition. Allowlisted HTTPS only; quarantine dir arg; counts bytes/requests/time."""
import hashlib, json, re, subprocess, sys, tempfile, time, os, urllib.request, urllib.parse
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path

T = operator_path(sys.argv[1]); Q = T / 'net'; Q.mkdir(mode=0o700, exist_ok=True)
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
                url = loc; tries += 1; st['req'] += 1; continue
            body = e.read(65536); st['log'].append((url, e.code, len(body))); return e.code, body
        except Exception as e: st['log'].append((url, 'ERR', str(e)[:80])); return 0, b''
    data = r.read(LIM['obj'] + 1)
    if len(data) > LIM['obj']: raise RuntimeError('object limit')
    st['bytes'] += len(data); st['log'].append((url, r.status, len(data), hashlib.sha256(data).hexdigest()))
    if name: (Q / name).write_bytes(data)
    return r.status, data
res = {}
# --- GitHub web-flow key + docs corroboration
c, key = get('https://github.com/web-flow.gpg', name='web-flow.gpg')
c2, doc = get('https://docs.github.com/en/authentication/managing-commit-signature-verification/about-commit-signature-verification', name='gh-docs-signature.html')
home = tempfile.mkdtemp(); os.chmod(home, 0o700)
imp = subprocess.run(['gpg', '--homedir', home, '--batch', '--status-fd', '1', '--import', '--', str(Q / 'web-flow.gpg')], capture_output=True, text=True).stdout
fprs = subprocess.run(['gpg', '--homedir', home, '--with-colons', '--fingerprint', '--list-keys'], capture_output=True, text=True).stdout
fp_list = re.findall(r'^fpr:+([0-9A-F]{40})', fprs, re.M)
res['webflow'] = {'import_http': c, 'fingerprints': fp_list, 'docs_http': c2, 'docs_mentions_fpr': [f for f in fp_list if f.lower() in doc.decode('utf8', 'ignore').lower().replace(' ', '')]}
sd = T / 'signed-commits'; sig = {}
for p in sorted(sd.glob('*.sig')):
    r = subprocess.run(['gpg', '--homedir', home, '--status-fd', '1', '--verify', '--', str(p), str(p.with_suffix('.payload'))], capture_output=True, text=True).stdout
    sig[p.stem] = {'GOODSIG': 'GOODSIG' in r, 'VALIDSIG_fpr': (re.search(r'VALIDSIG (\w+)', r) or [None, None])[1]}
res['commit_sigs_vs_webflow_key'] = sig
# --- Redis core: A4 corroboration only
c, tb = get('https://github.com/redis/redis/archive/refs/tags/8.6.8.tar.gz', name='redis-8.6.8-github-archive.tar.gz')
c3, hs = get('https://raw.githubusercontent.com/redis/redis-hashes/master/README', name='redis-hashes-README')
txt = hs.decode('utf8', 'ignore'); line = [l for l in txt.splitlines() if '8.6.8' in l]
res['redis_core'] = {'archive_http': c, 'archive_sha256': hashlib.sha256(tb).hexdigest(), 'docker_library_pin': 'decabd6a6b910ee2a3a01286c7dc2c05f544d111388819f55a8ccc5d066eddf9', 'redis_hashes_entry': line[:2], 'hashes_http': c3}
# --- module tag/release probes
for repo, tag in [('redis/redis', '8.6.8'), ('RedisJSON/RedisJSON', 'v8.6.0'), ('RediSearch/RediSearch', 'v8.6.8'), ('RedisTimeSeries/RedisTimeSeries', 'v8.6.9'), ('RedisBloom/RedisBloom', 'v8.6.6')]:
    r = {}
    c, ref = get(f'https://api.github.com/repos/{repo}/git/ref/tags/{tag}', {'Accept': 'application/vnd.github+json'}, f'ref-{repo.replace("/", "_")}.json'); r['ref_http'] = c
    try:
        o = json.loads(ref)['object']; r['ref_type'] = o['type']; r['ref_sha'] = o['sha']
        if o['type'] == 'tag':
            c, tg = get(f'https://api.github.com/repos/{repo}/git/tags/{o["sha"]}', {'Accept': 'application/vnd.github+json'}, f'tag-{repo.replace("/", "_")}.json')
            v = json.loads(tg).get('verification', {}); r['tag_verification'] = (v.get('verified'), v.get('reason'))
            r['tag_target'] = json.loads(tg).get('object', {}).get('sha')
    except Exception as e: r['ref_err'] = str(e)[:60]
    c, rel = get(f'https://api.github.com/repos/{repo}/releases/tags/{tag}', {'Accept': 'application/vnd.github+json'}, f'rel-{repo.replace("/", "_")}.json'); r['release_http'] = c
    try:
        a = json.loads(rel).get('assets', []); r['assets'] = len(a)
        r['sig_like'] = [x['name'] for x in a if re.search(r'\.(asc|sig|sigstore|intoto|jsonl|pem|sha256)', x['name'])][:5]
        n = 0; att = {}
        for x in a:
            d = x.get('digest') or ''
            if d.startswith('sha256:') and n < 2:
                cc, bd = get(f'https://api.github.com/repos/{repo}/attestations/{d}', {'Accept': 'application/vnd.github+json'}); att[x['name']] = cc; n += 1
        r['attestation_http_by_asset'] = att
    except Exception as e: r['rel_err'] = str(e)[:60]
    res.setdefault('tags', {})[repo] = r
# --- Alpine OCI
IDX = 'sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
c, tok = get('https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/alpine:pull')
bh = {'Authorization': 'Bearer ' + json.loads(tok)['token']}
acc = 'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json'
c, ix = get(f'https://registry-1.docker.io/v2/library/alpine/manifests/{IDX}', {**bh, 'Accept': acc}, 'alpine-index.json')
oci = {'index_http': c, 'index_sha256': hashlib.sha256(ix).hexdigest(), 'index_digest_matches': 'sha256:' + hashlib.sha256(ix).hexdigest() == IDX}
try:
    ms = json.loads(ix)['manifests']; oci['descriptors'] = [(m['digest'][:19], m.get('platform', {}).get('architecture'), m.get('annotations', {}).get('vnd.docker.reference.type')) for m in ms]
    att = [m for m in ms if m.get('annotations', {}).get('vnd.docker.reference.type') == 'attestation-manifest' and any(x.get('platform', {}).get('architecture') == 'amd64' and x['digest'] == m['annotations'].get('vnd.docker.reference.digest') for x in ms)]
    oci['amd64_attestation_manifests'] = len(att)
    amd = [m for m in ms if m.get('platform', {}).get('architecture') == 'amd64' and 'annotations' not in m or m.get('platform', {}).get('architecture') == 'amd64' and 'vnd.docker.reference.type' not in m.get('annotations', {})][0]
    c, mf = get(f'https://registry-1.docker.io/v2/library/alpine/manifests/{amd["digest"]}', {**bh, 'Accept': acc}, 'alpine-amd64-manifest.json'); mj = json.loads(mf)
    c, cfg = get(f'https://registry-1.docker.io/v2/library/alpine/blobs/{mj["config"]["digest"]}', bh, 'alpine-config.json'); cj = json.loads(cfg)
    oci['amd64_manifest_digest'] = amd['digest']; oci['diff_ids'] = cj['rootfs']['diff_ids']; oci['config_created'] = cj.get('created')
    if att:
        c, am = get(f'https://registry-1.docker.io/v2/library/alpine/manifests/{att[0]["digest"]}', {**bh, 'Accept': acc}, 'alpine-attestation-manifest.json'); aj = json.loads(am)
        oci['attestation_layers'] = [(l['mediaType'], l.get('annotations', {}).get('in-toto.io/predicate-type')) for l in aj['layers']]
        for i, l in enumerate(aj['layers']):
            if 'provenance' in l.get('annotations', {}).get('in-toto.io/predicate-type', ''):
                c, pv = get(f'https://registry-1.docker.io/v2/library/alpine/blobs/{l["digest"]}', bh, 'alpine-provenance.intoto.json')
                try:
                    s = json.loads(pv); oci['provenance_has_signature_envelope'] = 'signatures' in s or 'dsseEnvelope' in s; oci['provenance_predicate'] = s.get('predicateType'); oci['provenance_builder'] = json.dumps(s.get('predicate', {}).get('builder', {}))[:120]
                    oci['provenance_materials'] = json.dumps(s.get('predicate', {}).get('materials', s.get('predicate', {}).get('buildDefinition', {})))[:400]
                except Exception as e: oci['prov_err'] = str(e)[:60]
except Exception as e: oci['err'] = str(e)[:100]
res['alpine_oci'] = oci
# local layer diffID check (inspect only)
loc = subprocess.run(['docker', 'image', 'inspect', '--format', '{{json .RootFS.Layers}}', 'sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'], capture_output=True, text=True).stdout.strip()
res['alpine_oci']['local_layers'] = json.loads(loc) if loc else None
res['alpine_oci']['local_layers_match_registry_config'] = (json.loads(loc) == oci.get('diff_ids')) if loc and oci.get('diff_ids') else None
res['_totals'] = {'requests': st['req'], 'bytes': st['bytes'], 'seconds': round(time.monotonic() - st['t0'], 1), 'log': st['log']}
(T / 'network-results.json').write_text(json.dumps(res, indent=1))
print(json.dumps({k: v for k, v in res.items() if k != '_totals'}, indent=0)[:6000]); print(res['_totals']['requests'], res['_totals']['bytes'], res['_totals']['seconds'])
