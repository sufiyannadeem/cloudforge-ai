#!/usr/bin/env python3
"""Offline deterministic Valkey image builder. Verifies signed APKs against apk-lock.json, overlays them on the
pinned Alpine base layer and emits an OCI layout. Never touches the network. Usage: build_image.py LOCK OUTDIR"""
import base64,hashlib,io,json,os,subprocess,sys,tarfile,tempfile,zlib
from pathlib import Path, PurePosixPath

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[3] / "scripts"))
from secure_paths import operator_path, confined_file


BASE_ROOT_SYMLINKS = frozenset({
    '/bin/busybox',
    '/etc/ssl/cert.pem',
    '/etc/ssl/certs',
})


def validate_archive_member(member, *, allow_root_symlinks=frozenset()):
    name = member.name.rstrip('/')
    parts = name.split('/')

    need(
        bool(name)
        and not name.startswith('/')
        and '\\' not in name
        and all(x not in ('', '.', '..') for x in parts)
        and not any(ord(c) < 32 for c in name),
        'unsafe archive member'
    )

    need(
        member.isreg() or member.isdir()
        or member.issym() or member.islnk(),
        'unsupported archive member type'
    )

    if member.issym() or member.islnk():
        target = member.linkname

        if member.issym() and target in allow_root_symlinks:
            return name

        need(
            bool(target)
            and not target.startswith('/')
            and '\\' not in target
            and not any(ord(c) < 32 for c in target),
            'unsafe archive link'
        )

        stack = list(PurePosixPath(name).parent.parts) if member.issym() else []

        for part in target.split('/'):
            if part in ('', '.'):
                continue
            if part == '..':
                need(bool(stack), 'archive link escapes root')
                stack.pop()
            else:
                stack.append(part)

        need(bool(stack), 'invalid archive link destination')

    return name

def validate_archive_tree(entries, *, allow_root_symlinks=frozenset()):
    for name, (member, _) in entries.items():
        need(
            validate_archive_member(member, allow_root_symlinks=allow_root_symlinks) == name,
            'archive member identity mismatch'
        )

        for parent in PurePosixPath(name).parents:
            ancestor = parent.as_posix()
            if ancestor == '.':
                continue

            if ancestor in entries:
                need(
                    entries[ancestor][0].isdir(),
                    'archive ancestor is not a directory'
                )

        if member.islnk():
            target = PurePosixPath(member.linkname)

            need(
                '..' not in target.parts
                and target.as_posix() in entries
                and entries[target.as_posix()][0].isreg(),
                'unsafe archive hardlink destination'
            )


SDE=1795600000
def P(path):
    root = os.environ.get('VALKEY_EVIDENCE_ROOT')
    if not root:
        raise SystemExit('FAIL: VALKEY_EVIDENCE_ROOT is required')
    base = operator_path(root, must_exist=True)
    return str(confined_file(base, path))
def sha(b):return hashlib.sha256(b).hexdigest()
def need(c,m):
    if not c:raise SystemExit('FAIL: '+m)
def streams(b):
    out=[];i=0
    while i<len(b):
        d=zlib.decompressobj(31);x=d.decompress(b[i:]);u=len(b[i:])-len(d.unused_data);out.append((b[i:i+u],x));i+=u
    return out
def kv(text):
    r={}
    for l in text.splitlines():
        if ' = ' in l and not l.startswith('#'):k,v=l.split(' = ',1);r.setdefault(k,[]).append(v)
    return r
def load_apk(path,pin,key):
    b=Path(P(path)).read_bytes();need(sha(b)==pin['sha256'] and len(b)==pin['bytes'],'apk hash '+path)
    s=streams(b);need(len(s)==3,'apk streams');(_,sigtar),(ctl_raw,ctltar),(data_raw,datatar)=s
    sig=tarfile.open(fileobj=io.BytesIO(sigtar)).extractfile(tarfile.open(fileobj=io.BytesIO(sigtar)).getmembers()[0]).read()
    with tempfile.NamedTemporaryFile() as f:
        f.write(sig);f.flush()
        need(subprocess.run(['openssl','dgst','-sha1','-verify',key,'-signature',f.name],input=ctl_raw,capture_output=True).returncode==0,'apk RSA signature '+path)
    need('Q1'+base64.b64encode(hashlib.sha1(ctl_raw, usedforsecurity=False).digest()).decode()==pin['Q1'],'Q1 '+path)
    info=kv(tarfile.open(fileobj=io.BytesIO(ctltar)).extractfile('.PKGINFO').read().decode())
    need(info['datahash'][0]==sha(data_raw),'datahash '+path);need(info['pkgname'][0]+'-'+info['pkgver'][0]==pin['id'],'identity '+path)
    return info,tarfile.open(fileobj=io.BytesIO(datatar)),pin['Q1']
def dbrecord(info,q1,apk_size,members,fdata):
    g=lambda k:info.get(k,[''])[0]
    L=['C:'+q1,'P:'+g('pkgname'),'V:'+g('pkgver'),'A:'+g('arch'),'S:'+str(apk_size),'I:'+g('size'),'T:'+g('pkgdesc'),'U:'+g('url'),'L:'+g('license'),'o:'+g('origin'),'m:'+g('maintainer'),'t:'+g('builddate'),'c:'+g('commit')]
    if info.get('depend'):L.append('D:'+' '.join(info['depend']))
    if info.get('provides'):L.append('p:'+' '.join(info['provides']))
    cur=None
    for m in sorted(members,key=lambda m:m.name):
        n=m.name.rstrip('/')
        if m.isdir():L.append('F:'+n);cur=n;continue
        d,_,f=n.rpartition('/')
        if d!=cur:L.append('F:'+d);cur=d
        L.append('R:'+f)
        if m.isreg():L.append('Z:Q1'+base64.b64encode(hashlib.sha1(fdata[m.name], usedforsecurity=False).digest()).decode())
    return '\n'.join(L)+'\n'
def main(lockp,out):
    lockp=operator_path(lockp, must_exist=True);out=operator_path(out)
    lock=json.load(open(lockp));base=Path(P(lock['base']['layer_path']));key=P(lock['apk_key']['path'])
    need(sha(Path(key).read_bytes())==lock['apk_key']['sha256'],'apk key hash')
    bb=base.read_bytes();need(sha(bb)==lock['base']['layer_sha256'],'base layer hash')
    btar=tarfile.open(fileobj=io.BytesIO(bb));ents={}
    files={};dirs={};dbrecs={};names=set()
    for a in lock['apks']:
        info,t,q1=load_apk(a['path'],a,key);rec_members=[];fdata={}
        for m in t.getmembers():
            if m.name.startswith('.'):continue
            validate_archive_member(m, allow_root_symlinks={'/bin/busybox'})
            rec_members.append(m);fdata[m.name]=t.extractfile(m).read() if m.isreg() else b''
            files[m.name.rstrip('/')]=(m,fdata[m.name])
        dbrecs[info['pkgname'][0]]=dbrecord(info,q1,a['bytes'],rec_members,fdata);names.add(info['pkgname'][0])
    inst=btar.extractfile('lib/apk/db/installed').read().decode().strip('\n').split('\n\n')
    keep=[r for r in inst if r.split('\nP:')[1].split('\n')[0] not in names] if all('\nP:' in '\n'+r for r in inst) else None
    need(keep is not None,'db parse')
    newdb=('\n\n'.join(keep+[dbrecs[k].rstrip('\n') for k in sorted(dbrecs)])+'\n\n').encode()
    passwd=btar.extractfile('etc/passwd').read()+b'valkey:x:999:999:valkey:/var/lib/valkey:/sbin/nologin\n'
    group=btar.extractfile('etc/group').read()+b'valkey:x:999:valkey\n'
    layer=io.BytesIO();ids={'root':0,'valkey':999}
    with tarfile.open(fileobj=layer,mode='w',format=tarfile.PAX_FORMAT) as tf:
        def add(ti,data=b''):
            # Rebuild every entry from its validated name and the few fields the layer needs;
            # the source TarInfo (PAX data, owner names, link metadata) is never forwarded.
            validate_archive_member(ti, allow_root_symlinks={'/bin/busybox'})
            out=tarfile.TarInfo(ti.name)
            out.type=ti.type;out.mode=ti.mode;out.mtime=SDE
            out.uid=ids.get(ti.uname,0) if ti.uname else 0;out.gid=ids.get(ti.gname,0) if ti.gname else 0
            if ti.isreg():
                out.size=len(data)
            elif ti.issym() or ti.islnk():
                out.linkname=ti.linkname
            tf.addfile(out,io.BytesIO(data) if ti.isreg() else None)
        allp=dict(files)
        for p,(d,m) in (('etc/passwd',(passwd,0o644)),('etc/group',(group,0o644)),('lib/apk/db/installed',(newdb,0o644))):
            ti=tarfile.TarInfo(p);ti.size=len(d);ti.mode=m;ti.type=tarfile.REGTYPE;allp[p]=(ti,d)
        for d in ('var/lib/valkey',):
            if d not in allp:
                ti=tarfile.TarInfo(d);ti.type=tarfile.DIRTYPE;ti.mode=0o750;ti.uname='valkey';ti.gname='valkey';allp[d]=(ti,b'')
        validate_archive_tree(allp, allow_root_symlinks={'/bin/busybox'})
        combined = {}
        for member in btar.getmembers():
            if member.name in ('.', './'):
                continue
            name = validate_archive_member(member, allow_root_symlinks=BASE_ROOT_SYMLINKS)
            need(name not in combined, 'duplicate base member')
            combined[name] = (member, b'')
        combined.update(allp)
        validate_archive_tree(combined, allow_root_symlinks=BASE_ROOT_SYMLINKS)
        for p in sorted(allp):
            ti,d=allp[p];ti.name=p;add(ti,d)
    lb=layer.getvalue();ld=sha(lb)
    o=Path(out);(o/'blobs/sha256').mkdir(parents=True);wr=lambda n,b:(o/'blobs/sha256'/n).write_bytes(b)
    dump=lambda x:json.dumps(x,sort_keys=True,separators=(',',':')).encode()
    wr(lock['base']['layer_sha256'],bb);wr(ld,lb)
    cfg={'architecture':'amd64','os':'linux','created':'2026-11-27T00:00:00Z','config':{'User':'999:999','Entrypoint':['/usr/bin/valkey-server'],'ExposedPorts':{'6380/tcp':{}},'Env':['PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin'],'Labels':{'org.opencontainers.image.title':'cloudforge-valkey-core','org.opencontainers.image.licenses':'BSD-3-Clause AND BSD-2-Clause AND MIT','org.opencontainers.image.source':'https://github.com/sufiyannadeem/cloudforge-ai','org.opencontainers.image.base.digest':lock['base']['image_digest']}},'rootfs':{'type':'layers','diff_ids':['sha256:'+lock['base']['layer_sha256'],'sha256:'+ld]},'history':[{'created':'2026-11-27T00:00:00Z','comment':'pinned alpine base'},{'created':'2026-11-27T00:00:00Z','comment':'offline signed apk overlay: '+','.join(sorted(names))}]}
    cb=dump(cfg);wr(sha(cb),cb)
    mt='application/vnd.oci.image.layer.v1.tar'
    mf=dump({'schemaVersion':2,'mediaType':'application/vnd.oci.image.manifest.v1+json','config':{'mediaType':'application/vnd.oci.image.config.v1+json','digest':'sha256:'+sha(cb),'size':len(cb)},'layers':[{'mediaType':mt,'digest':'sha256:'+lock['base']['layer_sha256'],'size':len(bb)},{'mediaType':mt,'digest':'sha256:'+ld,'size':len(lb)}]});wr(sha(mf),mf)
    (o/'index.json').write_bytes(dump({'schemaVersion':2,'manifests':[{'mediaType':'application/vnd.oci.image.manifest.v1+json','digest':'sha256:'+sha(mf),'size':len(mf),'platform':{'architecture':'amd64','os':'linux'}}]}))
    (o/'oci-layout').write_bytes(b'{"imageLayoutVersion":"1.0.0"}')
    (o/'layer-overlay.tar').write_bytes(lb)
    print(json.dumps({'manifest_digest':'sha256:'+sha(mf),'config_digest':'sha256:'+sha(cb),'overlay_diffid':'sha256:'+ld,'overlay_bytes':len(lb)}))
if __name__=='__main__':main(*sys.argv[1:3])
