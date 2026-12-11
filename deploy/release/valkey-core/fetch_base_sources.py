#!/usr/bin/env python3
"""Corresponding-source bundle for the copyleft (GPL/MPL) packages in the pinned Alpine base layer.
For each installed copyleft origin (base layer plus locked APK overrides): aports package dir at the signed-APK-recorded commit (APKBUILD, patches, local files) +
every upstream source URL listed in the APKBUILD; EVERY file is verified against the APKBUILD sha512sums before it is
bundled. https only, host allowlist, per-object cap, hard request cap, no redirects to other hosts, nothing executed.
Usage: fetch_base_sources.py LOCK OUTDIR [--apkbuild-dir DIR]  (OUTDIR must not exist) -> OUTDIR/{sources/,SOURCES.json,NOTICE.txt}"""
import hashlib,io,json,re,sys,tarfile,urllib.request,urllib.parse,os
from pathlib import Path

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path, relative_parts, confined_path
from secure_paths import read_operator_bytes, confined_file
sys.path.insert(0, str(Path(__file__).resolve().parent))
from bounded_acquisition import Budget

sys.path.insert(0,str(Path(__file__).resolve().parent))
ORIGINS=('alpine-baselayout','apk-tools','busybox','pax-utils','musl','ca-certificates')
HOSTS={'gitlab.alpinelinux.org','busybox.net','musl.libc.org','dev.gentoo.org','salsa.debian.org'}
CAP=20_000_000;MAXREQ=25;req=[0];CACHE=None
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(s,r,fp,c,m,h,n):
        if urllib.parse.urlsplit(n).hostname not in HOSTS or not n.startswith('https://'):raise SystemExit('FAIL: redirect off allowlist')
        fp.close()
        return super().redirect_request(r,fp,c,m,h,n)
OP=urllib.request.build_opener(NoRedirect)
BUDGET=Budget(CAP,MAXREQ)
def get(u):
    p=urllib.parse.urlsplit(u)
    if p.scheme!='https' or p.hostname not in HOSTS:raise SystemExit('FAIL: url not allowed')
    c=CACHE/hashlib.sha256(u.encode()).hexdigest() if CACHE else None
    if c and c.exists():
        d=c.read_bytes()
        if len(d)>CAP:raise SystemExit('FAIL: cached object too large')
        return d
    try:
        d=BUDGET.get(OP,u)
    finally:
        req[0]=BUDGET.requests
    if c:c.write_bytes(d)
    return d
def parse(apkbuild):
    vars_={}
    for m in re.finditer(r'^(\w+)=(?:"([^"]*)"|(\S+))$',apkbuild,re.M):vars_[m.group(1)]=' '.join((m.group(2) if m.group(2) is not None else m.group(3)).split())
    src=re.search(r'^source="(.*?)"',apkbuild,re.M|re.S).group(1);sums=re.search(r'^sha512sums="(.*?)"',apkbuild,re.M|re.S).group(1)
    sub=lambda s:re.sub(r'\$\{?(\w+)\}?',lambda m:vars_.get(m.group(1),m.group(0)),s)
    ents=[]
    for l in sub(src).split():
        name,_,url=l.partition('::');ents.append((name if url else None,url or l))
    sm={}
    for l in sums.split('\n'):
        l=l.strip()
        if l:h,n=l.split(None,1);sm[sub(n.strip())]=h
    return ents,sm
def main(lockp,out,apkdir=None,packet=None):
    if packet:
        from offline_sources import restore_base_sources
        receipt=restore_base_sources(lockp,out,packet)
        print(json.dumps({'requests':0,'packages':len(receipt['packages']),'source_packet_sha256':receipt['source_packet_sha256']}))
        return
    if os.environ.get('GITHUB_ACTIONS')=='true':
        raise SystemExit('FAIL: hosted corresponding sources require the reviewed offline packet')
    lockp=operator_path(lockp,must_exist=True);out=operator_path(out)
    if apkdir: apkdir=operator_path(apkdir,must_exist=True)
    lock=json.load(open(lockp));o=Path(out);o.mkdir(mode=0o755)
    t=tarfile.open(__import__('build_image').P(lock['base']['layer_path']));db=t.extractfile('lib/apk/db/installed').read().decode().strip().split('\n\n')
    org={}
    overridden={a['id'].rsplit('-',2)[0] for a in lock['apks']}
    def select(origin,commit,version):
        if origin not in ORIGINS:return
        if not re.fullmatch(r'[0-9a-f]{40}',commit):raise SystemExit('FAIL: invalid aports commit')
        value=(commit,version)
        if origin in org and org[origin]!=value:raise SystemExit('FAIL: ambiguous installed source origin '+origin)
        org[origin]=value
    for r in db:
        f={l[0]:l[2:] for l in r.split('\n') if len(l)>1}
        if f['P'] not in overridden:select(f['o'],f['c'],f['V'])
    for a in lock['apks']:
        if a.get('origin') in ORIGINS:
            select(a['origin'],a['aports_commit'],'-'.join(a['id'].rsplit('-',2)[1:]))
    assert set(org)==set(ORIGINS),'origin set changed'
    manifest=[]
    for k,(commit,ver) in sorted(org.items()):
        ab=read_operator_bytes(confined_file(operator_path(apkdir), k+'.APKBUILD')) if apkdir else get(f'https://gitlab.alpinelinux.org/alpine/aports/-/raw/{commit}/main/{k}/APKBUILD')
        ents,sums=parse(ab.decode());d=o/'sources'/k;d.mkdir(parents=True)
        (d/'APKBUILD').write_bytes(ab)
        arc=tarfile.open(fileobj=io.BytesIO(get(f'https://gitlab.alpinelinux.org/alpine/aports/-/archive/{commit}/aports-{commit}.tar.gz?path=main/{k}')))
        local={}
        for m in arc.getmembers():
            if m.isreg() and '..' not in m.name.split('/') and m.name.split('/')[-2]==k:local[m.name.split('/')[-1]]=arc.extractfile(m).read()
        assert local.get('APKBUILD')==ab,'APKBUILD mismatch '+k
        files=[]
        for name,loc in ents:
            if '://' in loc:fn=name or loc.rsplit('/',1)[1];data=get(loc);origin=loc
            else:fn=loc;data=local[loc];origin='aports@'+commit
            h=hashlib.sha512(data).hexdigest()
            if sums.get(fn)!=h:raise SystemExit(f'FAIL: sha512 mismatch {k}/{fn}')
            if len(relative_parts(fn)) != 1:
                raise ValueError('Unsafe source filename')
            target = confined_path(d, fn, must_exist=False)
            with target.open('xb') as stream:
                stream.write(data)
            files.append({'file':fn,'sha512':h,'bytes':len(data),'origin':origin})
        manifest.append({'origin':k,'version':ver,'aports_commit':commit,'apkbuild_sha512':hashlib.sha512(ab).hexdigest(),'files':files})
    (o/'SOURCES.json').write_text(json.dumps({'requests':req[0],'packages':manifest},indent=1,sort_keys=True))
    L=['Corresponding source / notice inventory for copyleft components of the Alpine base layer','']
    for p in manifest:L.append(f"{p['origin']} {p['version']} (aports {p['aports_commit']}): "+', '.join(f['file'] for f in p['files']))
    L+=['','GPL-2.0 components: alpine-baselayout, apk-tools(libapk), busybox(+binsh, ssl_client), pax-utils(scanelf), musl-utils (getconf/getent/iconv are MIT/BSD; GPL-2.0-or-later per package metadata).','MPL-2.0: ca-certificates-bundle (source above = ca-certificates tarball incl. Mozilla data).','Licence texts: GPL-2.0 https://www.gnu.org/licenses/old-licenses/gpl-2.0.txt ; MPL-2.0 https://www.mozilla.org/MPL/2.0/ (packaged under sources/ upstream tarballs COPYING/LICENSE files).']
    (o/'NOTICE.txt').write_text('\n'.join(L)+'\n');print(json.dumps({'requests':req[0],'packages':len(manifest)}))
if __name__=='__main__':
    a=sys.argv
    if '--cache' in a:CACHE=operator_path(a[a.index('--cache')+1]);CACHE.mkdir(exist_ok=True,mode=0o700)
    main(a[1],a[2],a[a.index('--apkbuild-dir')+1] if '--apkbuild-dir' in a else None, a[a.index('--packet-dir')+1] if '--packet-dir' in a else None)
