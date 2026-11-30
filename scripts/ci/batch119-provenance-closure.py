#!/usr/bin/env python3
"""Closure acquisition: pinned OCI blobs (CDN redirect, auth stripped), Alpine rootfs binding, Debian-signed comparison."""
import hashlib, json, re, subprocess, sys, tempfile, time, os, tarfile, io, lzma, urllib.request, urllib.parse, urllib.error
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path

T = operator_path(sys.argv[1]); Q = T / 'closure-net'; Q.mkdir(mode=0o700, exist_ok=True)
ARCH = operator_path(sys.argv[2])  # batch-01 cached archives
LIM = dict(obj=300 * 2**20, req=200, per=60, bytes=800 * 2**20, wall=900)
st = dict(req=25, bytes=4578800, t0=time.monotonic(), base_s=15, log=[])
ALLOW = [r'^https://auth\.docker\.io/token\?.*', r'^https://registry-1\.docker\.io/v2/library/alpine/(manifests|blobs)/sha256:[0-9a-f]{64}$',
 r'^https://alpinelinux\.org/downloads/$', r'^https://dl-cdn\.alpinelinux\.org/alpine/v[\d.]+/releases/x86_64/alpine-minirootfs-[\d.]+-x86_64\.tar\.gz(\.sha256|\.asc)?$',
 r'^https://ftp-master\.debian\.org/keys\.html$', r'^https://ftp-master\.debian\.org/keys/archive-key-\d+\.asc$',
 r'^https://deb\.debian\.org/debian/dists/stable/(InRelease|main/source/Sources\.xz)$',
 r'^https://deb\.debian\.org/debian/pool/main/(a/abseil|c/cpu-features|h/hiredis|libu/libuv1)/[\w.+~-]+$',
 r'^https://api\.github\.com/repos/(redis/redis|RedisJSON/RedisJSON|RediSearch/RediSearch|RedisTimeSeries/RedisTimeSeries|RedisBloom/RedisBloom)/git/commits/[0-9a-f]{40}$']
class NR(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k): return None
op = urllib.request.build_opener(NR)
def raw(url, hdr, name=None, pin=None):
    if st['req'] >= LIM['req'] or st['bytes'] > LIM['bytes'] or time.monotonic() - st['t0'] + st['base_s'] > LIM['wall']: raise RuntimeError('limit')
    st['req'] += 1
    try: r = op.open(urllib.request.Request(url, headers={**hdr, 'User-Agent': 'cf-batch119'}), timeout=LIM['per']); code, h = r.status, r.headers
    except urllib.error.HTTPError as e: code, h, r = e.code, e.headers, e
    except Exception as e: st['log'].append((url, 'ERR', str(e)[:60])); return 0, b'', {}
    if code in (301, 302, 307, 308):
        loc = h['Location']; u = urllib.parse.urlparse(loc)
        if not (pin and u.scheme == 'https' and u.hostname == 'production.cloudfront.docker.com' and pin in u.path):
            st['log'].append((url, 'redirect-blocked', u.hostname)); return code, b'', {}
        st['req'] += 1; st['log'].append((url, 'cdn-redirect', u.hostname))
        r = op.open(urllib.request.Request(loc, headers={'User-Agent': 'cf-batch119'}), timeout=LIM['per']); code = r.status  # Authorization NOT forwarded
    d = r.read(LIM['obj'] + 1)
    if len(d) > LIM['obj']: raise RuntimeError('object limit')
    st['bytes'] += len(d); st['log'].append((url, code, len(d)))
    if name and code == 200: (Q / name).write_bytes(d)
    return code, d, h
def get(url, hdr=None, name=None):
    if not any(re.match(p, url) for p in ALLOW): raise RuntimeError('not allowlisted ' + url)
    return raw(url, hdr or {}, name)[:2]
R = {}
# ---------------- OCI
REG = 'https://registry-1.docker.io/v2/library/alpine/'
IDX = 'sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf'
c, tok = get('https://auth.docker.io/token?service=registry.docker.io&scope=repository:library/alpine:pull'); bh = {'Authorization': 'Bearer ' + json.loads(tok)['token']}
ACC = 'application/vnd.oci.image.index.v1+json, application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.oci.image.manifest.v1+json'
def manifest(dg, name):
    c, d = get(REG + 'manifests/' + dg, {**bh, 'Accept': ACC}, name); assert 'sha256:' + hashlib.sha256(d).hexdigest() == dg, 'manifest digest mismatch'; return json.loads(d)
def blob(desc, name):
    dg = desc['digest']; assert re.fullmatch(r'sha256:[0-9a-f]{64}', dg)
    url = REG + 'blobs/' + dg
    if not re.match(ALLOW[1], url): raise RuntimeError('x')
    c, d, h = raw(url, bh, name, pin=dg.split(':')[1])
    ok = c == 200 and len(d) == desc['size'] and 'sha256:' + hashlib.sha256(d).hexdigest() == dg
    return d, ok
ix = manifest(IDX, 'index.json'); ms = ix['manifests']
amd = next(m for m in ms if m.get('platform', {}).get('architecture') == 'amd64')
att = next(m for m in ms if m.get('annotations', {}).get('vnd.docker.reference.digest') == amd['digest'])
mj = manifest(amd['digest'], 'amd64-manifest.json'); am = manifest(att['digest'], 'attestation-manifest.json')
o = {'index_digest_ok': True, 'amd64_manifest': amd['digest'], 'attestation_manifest': att['digest']}
cfg, o['config_ok'] = blob(mj['config'], 'config.json'); o['config_is_local_image_id'] = mj['config']['digest'] == 'sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'
diff = json.loads(cfg)['rootfs']['diff_ids']
loc = json.loads(subprocess.run(['docker', 'image', 'inspect', '--format', '{{json .RootFS.Layers}}', 'sha256:3ea06e4cb95e726ea6c6cc4377570ac4c4050d78710004cbd631ca809daf7e8e'], capture_output=True, text=True).stdout)
o['local_diffids_match_config'] = loc == diff
lay, o['layer_blob_ok'] = blob(mj['layers'][0], 'layer.tar.gz')
import gzip; lt = gzip.decompress(lay); o['layer_diffid_ok'] = 'sha256:' + hashlib.sha256(lt).hexdigest() == diff[0]
o['attestation_layers'] = []
for l in am['layers']:
    d, ok = blob(l, 'att-' + l['digest'][7:19]); pt = l.get('annotations', {}).get('in-toto.io/predicate-type')
    e = {'predicate': pt, 'blob_ok': ok}
    try:
        s = json.loads(d); e['envelope_keys'] = list(s)[:6]; e['signed'] = 'signatures' in s or 'dsseEnvelope' in s
        if 'provenance' in (pt or ''):
            p = s.get('predicate', {}); md = p.get('metadata', {}).get('https://mobyproject.org/buildkit@v1#metadata', {})
            e['builder'] = json.dumps(p.get('builder') or p.get('runDetails', {}).get('builder'))[:120]
            e['vcs'] = md.get('vcs') ; e['materials'] = [(m.get('uri'), m.get('digest')) for m in (p.get('materials') or [])][:4]
            e['buildConfig_has_steps'] = bool(p.get('buildConfig'))
            e['subject'] = s.get('subject')
            e['complete'] = p.get('metadata', {}).get('completeness') ; e['reproducible'] = p.get('metadata', {}).get('reproducible')
            e['subject_is_amd64_manifest'] = any(('sha256:' + x['digest'].get('sha256', '')) == amd['digest'] for x in (s.get('subject') or []))
    except Exception as ex: e['parse_err'] = str(ex)[:60]
    o['attestation_layers'].append(e)
# ---- Alpine rootfs binding
mem = {}
with tarfile.open(fileobj=io.BytesIO(lt)) as tf:
    for m in tf:
        if m.isfile(): mem[m.name.lstrip('./')] = hashlib.sha256(tf.extractfile(m).read()).hexdigest()
ver = mem.get('etc/alpine-release', None)
vv = next((tarfile.open(fileobj=io.BytesIO(lt)).extractfile(m).read().decode().strip() for m in tarfile.open(fileobj=io.BytesIO(lt)) if m.name.lstrip('./') == 'etc/alpine-release'), None)
o['alpine_release'] = vv; o['layer_files'] = len(mem)
if vv:
    mv = '.'.join(vv.split('.')[:2]); base = f'https://dl-cdn.alpinelinux.org/alpine/v{mv}/releases/x86_64/alpine-minirootfs-{vv}-x86_64.tar.gz'
    c1, rf = get(base, name='minirootfs.tar.gz'); c2, sh = get(base + '.sha256', name='minirootfs.sha256'); c3, asc = get(base + '.asc', name='minirootfs.asc')
    o['rootfs_http'] = [c1, c2, c3]; o['rootfs_sha256'] = hashlib.sha256(rf).hexdigest(); o['rootfs_sha256_matches_published'] = o['rootfs_sha256'] in sh.decode('utf8', 'ignore')
    rm = {}
    with tarfile.open(fileobj=io.BytesIO(rf)) as tf:
        for m in tf:
            if m.isfile(): rm[m.name.lstrip('./')] = hashlib.sha256(tf.extractfile(m).read()).hexdigest()
    o['rootfs_files'] = len(rm); o['layer_vs_rootfs_identical_files'] = sum(1 for k, v in mem.items() if rm.get(k) == v); o['layer_only'] = sorted(set(mem) - set(rm))[:5]; o['rootfs_only'] = sorted(set(rm) - set(mem))[:5]
    pk = subprocess.run(['gpg', '--list-packets'], input=asc, capture_output=True).stdout.decode('utf8', 'ignore'); o['asc_signer_keyid'] = re.findall(r'keyid (\w+)', pk)[:2]
    c4, pg = get('https://alpinelinux.org/downloads/', name='alpine-downloads.html'); t = pg.decode('utf8', 'ignore')
    o['downloads_page_fingerprints'] = sorted(set(re.findall(r'\b[0-9A-F]{4}(?: ?[0-9A-F]{4}){9}\b', t)))[:4]; o['downloads_page_mentions_keyid'] = [k for k in o['asc_signer_keyid'] if k.lower() in t.lower()]
R['alpine_oci'] = o
# ---------------- Debian-signed comparison (metadata + small orig tarballs); no substitution
D = {}
c, kp = get('https://ftp-master.debian.org/keys.html', name='debian-keys.html'); ktxt = re.sub(r'\s', '', kp.decode('utf8', 'ignore'))
c, ir = get('https://deb.debian.org/debian/dists/stable/InRelease', name='InRelease')
sig_ids = re.findall(r'keyid (\w+)', subprocess.run(['gpg', '--list-packets'], input=ir, capture_output=True).stdout.decode('utf8', 'ignore')); D['inrelease_signer_keyids'] = sig_ids[:3]
home = tempfile.mkdtemp(); os.chmod(home, 0o700)
ks = re.findall(r'archive-key-(\d+)\.asc', kp.decode('utf8', 'ignore'))
for n in sorted(set(ks), key=int, reverse=True)[:2]: get(f'https://ftp-master.debian.org/keys/archive-key-{n}.asc', name=f'archive-key-{n}.asc')
for f in Q.glob('archive-key-*.asc'): subprocess.run(['gpg', '--homedir', home, '--batch', '--import', '--', str(f)], capture_output=True)
vr = subprocess.run(['gpg', '--homedir', home, '--status-fd', '1', '--verify', '--', str(Q / 'InRelease')], capture_output=True, text=True).stdout
D['inrelease_verify'] = [s for s in ('GOODSIG', 'EXPKEYSIG', 'BADSIG', 'NO_PUBKEY', 'ERRSIG', 'REVKEYSIG') if s in vr]; vf = re.search(r'VALIDSIG (\w+)', vr); D['validsig_fpr'] = vf.group(1) if vf else None
D['validsig_fpr_listed_on_keys_html'] = bool(vf and vf.group(1) in ktxt.upper() or (vf and any(vf.group(1)[-16:] in ktxt.upper() for _ in [0])))
body = subprocess.run(['gpg', '--homedir', home, '--decrypt'], input=ir, capture_output=True).stdout.decode()
m = re.search(r'^ ([0-9a-f]{64}) +(\d+) main/source/Sources\.xz$', body, re.M); D['sources_xz'] = m.groups() if m else None
if m and D['inrelease_verify'] == ['GOODSIG']:
    c, sx = get('https://deb.debian.org/debian/dists/stable/main/source/Sources.xz', name='Sources.xz'); D['sources_sha_ok'] = hashlib.sha256(sx).hexdigest() == m.group(1) and len(sx) == int(m.group(2))
    txt = lzma.decompress(sx).decode('utf8', 'ignore')
    want = {'abseil': ('a/abseil', 'abseil'), 'cpu-features': ('c/cpu-features', 'cpu_features'), 'hiredis': ('h/hiredis', 'hiredis'), 'libuv1': ('libu/libuv1', 'libuv')}
    cached = {'abseil': 'd936052d', 'cpu_features': 'da55bc41', 'hiredis': '19cfd60d', 'libuv': 'e9f29cb9'}
    for blk in txt.split('\n\n'):
        pk = re.search(r'^Package: (\S+)', blk, re.M)
        if not pk or pk.group(1) not in want: continue
        pkg = pk.group(1); ver_ = re.search(r'^Version: (\S+)', blk, re.M).group(1); dr = re.search(r'^Directory: (\S+)', blk, re.M).group(1)
        files = re.findall(r'^ ([0-9a-f]{64}) (\d+) (\S+)$', blk.split('Checksums-Sha256:')[1].split('\n' + chr(92) + 'w')[0], re.M)
        orig = [f for f in files if '.orig.tar.' in f[2] and not f[2].endswith('.asc')]
        e = {'debian_version': ver_, 'dir': dr, 'orig': orig[:1]}
        if orig and int(orig[0][1]) < 60 * 2**20:
            c, ob = get(f'https://deb.debian.org/debian/{dr}/{orig[0][2]}', name=orig[0][2]); e['orig_sha_ok'] = hashlib.sha256(ob).hexdigest() == orig[0][0]
            if e['orig_sha_ok']:
                dm = {}
                with tarfile.open(fileobj=io.BytesIO(ob), mode='r:*') as tf:
                    for mm in tf:
                        if mm.isfile(): dm['/'.join(mm.name.split('/')[1:])] = hashlib.sha256(tf.extractfile(mm).read()).hexdigest()
                ca = next(Path(ARCH).glob(f'*{cached[want[pkg][1]]}*.tar.gz')); cm = {}
                with tarfile.open(ca) as tf:
                    for mm in tf:
                        if mm.isfile() and not mm.name.startswith('pax'): cm['/'.join(mm.name.split('/')[1:])] = hashlib.sha256(tf.extractfile(mm).read()).hexdigest()
                same = sum(1 for k, v in cm.items() if dm.get(k) == v); e.update(cached_files=len(cm), identical_to_debian=same, identical_ratio=round(same / max(1, len(cm)), 3))
        D[pkg] = e
R['debian'] = D
R['_totals'] = {'requests_cumulative': st['req'], 'bytes_cumulative': st['bytes'], 'seconds_cumulative': round(time.monotonic() - st['t0'] + st['base_s'], 1), 'log_tail': st['log'][-6:]}
(T / 'closure-results.json').write_text(json.dumps(R, indent=1)); print(json.dumps(R, indent=0)[:7000])
