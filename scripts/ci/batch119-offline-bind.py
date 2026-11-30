#!/usr/bin/env python3
"""Offline: GitHub-verified commit signature keyids + git tree binding of cached archives. No network."""
import json, glob, os, re, sys, tarfile, hashlib, subprocess, tempfile
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path

RD = operator_path(sys.argv[1]); Q = operator_path(sys.argv[2]); OUT = operator_path(sys.argv[3])
def walk(o):
    if isinstance(o, str):
        s = o.strip()
        if s[:1] in '{[':
            try: yield from walk(json.loads(s))
            except Exception: pass
    elif isinstance(o, dict):
        yield o
        for v in o.values(): yield from walk(v)
    elif isinstance(o, list):
        for v in o: yield from walk(v)
commits, gitlinks = {}, {}
for f in glob.glob(str(RD / 'batch-11-9-*metadata*.json')) + glob.glob(str(RD / 'batch-11-9-*-tag.json')):
    for d in walk(json.load(open(f))):
        for c in (d.get('commit'), d):
            if isinstance(c, dict) and 'sha' in d and isinstance(c.get('verification'), dict) and 'message' in c:
                v = c['verification']
                commits.setdefault(d['sha'], (v.get('verified'), v.get('reason'), v.get('signature'), v.get('payload'), (c.get('tree') or {}).get('sha')))
        if isinstance(d.get('tree'), list):
            for e in d['tree']:
                if e.get('mode') == '160000': gitlinks.setdefault(d.get('sha'), {})[e['path']] = e['sha']
def blob(data): return hashlib.sha1(b'blob %d\0' % len(data) + data, usedforsecurity=False).hexdigest()
def tree_sha(entries):
    ents = []
    for name, mode, sha in entries:
        ents.append((name + ('/' if mode == '40000' else ''), name, mode, sha))
    ents.sort(key=lambda e: e[0].encode())
    body = b''.join(m.encode() + b' ' + n.encode() + b'\0' + bytes.fromhex(s) for _, n, m, s in ents)
    return hashlib.sha1(b'tree %d\0' % len(body) + body, usedforsecurity=False).hexdigest()
def archive_tree(path, links):
    tf = tarfile.open(path); root = {}
    for m in tf.getmembers():
        parts = m.name.split('/')[1:]
        if not parts or parts == ['']: continue
        if m.name.startswith('pax_global'): continue
        node = root
        for p in parts[:-1]: node = node.setdefault(p, {})
        if m.isdir(): node.setdefault(parts[-1], {})
        elif m.issym(): node[parts[-1]] = ('120000', blob(m.linkname.encode()))
        elif m.isfile(): node[parts[-1]] = ('100755' if m.mode & 0o111 else '100644', blob(tf.extractfile(m).read()))
    def rec(n, prefix):
        out = []
        for k, v in n.items():
            p = prefix + k
            if isinstance(v, dict):
                if not v and p in links: out.append((k, '160000', links[p]))
                else: out.append((k, '40000', rec(v, p + '/')))
            else: out.append((k, v[0], v[1]))
        return tree_sha(out)
    return rec(root, '')
def find_archive(sha):
    for pat in (f'**/*{sha[:8]}*.tar.gz',):
        for p in glob.glob(str(Q / pat), recursive=True): return p
SUBJ = {'redisjson':'107144fd','redistimeseries':'8fbddf0b','redisbloom':'fa800047','redisearch':'c522e673','redis_core':'c522e673','abseil':'d936052d',
 'LibMR':'c6a5ed62','RedisModulesSDK_rts':'58ae8fc1','RedisModulesSDK_bloom':'3b2f6840','cpu_features':'da55bc41','fast_double_parser':'47d76a06',
 'readies':'f31347bf','t-digest-c':'5b89d70a','hiredis':'19cfd60d','libuv':'e9f29cb9','libevent_gitlink':'5df3037d'}
mods = {'redisjson':'001-redisjson','redistimeseries':'002-redistimeseries','redisbloom':'003-redisbloom','redisearch':'004-redisearch'}
res = {}
for name, pre in SUBJ.items():
    full = next((s for s in commits if s.startswith(pre)), None)
    r = {'commit': full}
    if not full: r['status'] = 'NO_COMMIT_METADATA'; res[name] = r; continue
    ver, reason, sig, payload, _ = commits[full]
    r.update(github_verified=ver, reason=reason)
    arc = glob.glob(str(Q / f'**/{mods[name]}-*.tar.gz'), recursive=True)[0] if name in mods else find_archive(full)
    if name == 'redis_core': arc = None
    r['archive'] = os.path.basename(arc) if arc else None
    if ver and sig and payload:
        m = re.search(r'^tree ([0-9a-f]{40})', payload, re.M); ptree = m.group(1) if m else None
        with tempfile.TemporaryDirectory() as h:
            os.chmod(h, 0o700); Path(h, 's').write_text(sig); Path(h, 'p').write_text(payload)
            out = subprocess.run(['gpg', '--homedir', h, '--status-fd', '1', '--verify', f'{h}/s', f'{h}/p'], capture_output=True, text=True).stdout
        k = re.search(r'(?:ERRSIG|NO_PUBKEY) (\w+)', out)
        sd = OUT.parent / 'signed-commits'; sd.mkdir(exist_ok=True, mode=0o700); (sd / (full + '.sig')).write_text(sig); (sd / (full + '.payload')).write_text(payload)
        r.update(signer_keyid=k.group(1) if k else None, payload_tree=ptree)
        if arc and ptree:
            tl = {}
            for key, gl in gitlinks.items():
                tl = gl if key in (full, ptree) else tl
            try: t = archive_tree(arc, tl); r.update(archive_tree=t, tree_bound=(t == ptree))
            except Exception as e: r.update(tree_error=str(e))
    res[name] = r
OUT.write_text(json.dumps(res, indent=1))
for n, r in res.items(): print(n, r.get('github_verified'), r.get('signer_keyid'), 'bound' if r.get('tree_bound') else ('MISMATCH' if 'archive_tree' in r else r.get('tree_error', '-')))
