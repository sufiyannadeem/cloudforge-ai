"""Read source material from the existing reviewed controller packet; never acquire it.

Only digest/length-pinned packet files are read. No tar extraction API, hooks,
filters, repository configuration, network fallback or unpinned source is used.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import tarfile
import tempfile
import sys

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parents[2]/'scripts'))
from secure_paths import operator_path,confined_file,relative_parts


@contextmanager
def material(packet,name):
    review=runpy.run_path(str(HERE.parent/'argocd/review_inputs.py'))
    lock=review['load_lock']();review['validate_file_pins'](lock['files'])
    pin=lock['files'][name]
    path=confined_file(operator_path(packet,must_exist=True),name)
    with path.open('rb') as stream:
        if os.fstat(stream.fileno()).st_size!=pin['bytes']:
            raise ValueError('Offline packet material size mismatch: '+name)
        if hashlib.file_digest(stream,'sha256').hexdigest()!=pin['sha256']:
            raise ValueError('Offline packet material digest mismatch: '+name)
        stream.seek(0)
        yield stream,lock


def members(archive,maximum_members=10000,maximum_bytes=1_000_000_000):
    found={};total=0
    for member in archive:
        name=member.name
        while name.startswith('./'):name=name[2:]
        name=name.rstrip('/')
        if name in ('','.'):continue
        relative_parts(name)
        if name in found:raise ValueError('Duplicate packet tar member')
        if member.size<0:raise ValueError('Negative packet tar member size')
        total+=member.size
        if len(found)>=maximum_members or total>maximum_bytes:
            raise ValueError('Offline tar inventory/expansion limit')
        found[name]=member
    return found


def read_member(archive,index,name,cap):
    member=index.get(name)
    if member is None or not member.isreg() or member.size>cap:
        raise ValueError('Missing/nonregular/oversized offline source: '+name)
    with archive.extractfile(member) as stream:data=stream.read(cap+1)
    if len(data)!=member.size or len(data)>cap:raise ValueError('Offline source length mismatch')
    return data


def installed_origins(lock):
    from license_gate import packages
    from fetch_base_sources import ORIGINS
    origins={}
    for name,license_,origin,commit in packages(lock):
        if origin not in ORIGINS:continue
        if origin in origins and origins[origin]!=commit:raise ValueError('Ambiguous installed source origin')
        origins[origin]=commit
    if set(origins)!=set(ORIGINS):raise ValueError('Installed copyleft origin set changed')
    return origins


def restore_base_sources(lock_path,out,packet):
    from fetch_base_sources import parse,CAP
    lock=json.loads(operator_path(lock_path,must_exist=True).read_text())
    expected=json.loads((HERE/'base-source-manifest.json').read_text())['packages']
    if {p['origin']:p['aports_commit'] for p in expected}!=installed_origins(lock):
        raise ValueError('Offline source commits differ from installed APK origins')
    out=operator_path(out)
    if out.exists():raise ValueError('New offline source destination required')
    # Stage and verify everything before exposing the bundle. Failures leave no partial output.
    with tempfile.TemporaryDirectory(prefix='.source-verify-',dir=out.parent) as tmp:
        stage=Path(tmp)/'bundle';stage.mkdir()
        with material(packet,'corresponding-source.tar') as (stream,packet_lock):
            with tarfile.open(fileobj=stream,mode='r:') as archive:
                index=members(archive)
                for p in expected:
                    origin=p['origin'];relative_parts(origin)
                    base='sources/'+origin+'/'
                    ab=read_member(archive,index,base+'APKBUILD',CAP)
                    if hashlib.sha512(ab).hexdigest()!=p['apkbuild_sha512']:
                        raise ValueError('Offline APKBUILD digest mismatch: '+origin)
                    entries,sums=parse(ab.decode());pins={f['file']:f for f in p['files']}
                    names=[name or loc.rsplit('/',1)[-1] for name,loc in entries]
                    if len(names)!=len(set(names)) or set(names)!=set(pins):
                        raise ValueError('Offline APKBUILD source inventory mismatch')
                    dest=stage/'sources'/origin;dest.mkdir(parents=True)
                    (dest/'APKBUILD').write_bytes(ab)
                    for (alias,loc),name in zip(entries,names):
                        if len(relative_parts(name))!=1:raise ValueError('Unsafe source filename')
                        f=pins[name];data=read_member(archive,index,base+name,CAP)
                        provenance=loc if '://' in loc else 'aports@'+p['aports_commit']
                        if (sums.get(name)!=f['sha512'] or f['origin']!=provenance
                                or len(data)!=f['bytes'] or hashlib.sha512(data).hexdigest()!=f['sha512']):
                            raise ValueError('Offline source integrity/provenance mismatch: '+origin+'/'+name)
                        (dest/name).write_bytes(data)
        receipt={'requests':0,'packages':expected,'source_packet_sha256':packet_lock['files']['corresponding-source.tar']['sha256']}
        (stage/'SOURCES.json').write_text(json.dumps(receipt,indent=1,sort_keys=True)+'\n')
        shutil.copyfile(HERE/'NOTICE.txt',stage/'NOTICE.txt')
        stage.rename(out)
    return receipt


def upstream_install(packet,commit):
    if not re.fullmatch('[0-9a-f]{40}',commit):raise ValueError('Invalid signed upstream commit')
    with material(packet,'argocd.tar') as (stream,lock):
        if lock['argo_commit']!=commit:raise ValueError('Signed publisher commit differs from packet lock')
        with tempfile.TemporaryDirectory(prefix='offline-argo-git-') as tmp:
            gitdir=Path(tmp)/'git';gitdir.mkdir();(gitdir/'HEAD').write_text('ref: refs/heads/offline\n')
            (gitdir/'objects').mkdir();(gitdir/'refs').mkdir()
            with tarfile.open(fileobj=stream,mode='r:') as archive:
                index=members(archive,maximum_members=200000,maximum_bytes=lock['files']['argocd.tar']['bytes'])
                for name,member in index.items():
                    # Never materialize config, hooks, replace refs, worktree files or executable attributes.
                    rel=name.removeprefix('.git/')
                    allowed=(name=='.git/packed-refs' or name=='.git/refs/tags/v3.6.3'
                             or re.fullmatch(r'\.git/objects/(?:[0-9a-f]{2}/[0-9a-f]{38}|pack/pack-[0-9a-f]{40}\.(?:idx|pack))',name))
                    if not allowed:continue
                    data=read_member(archive,index,name,lock['files']['argocd.tar']['bytes'])
                    dest=gitdir/rel;dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
            env={k:v for k,v in os.environ.items() if not k.startswith('GIT_')}
            env.update(GIT_CONFIG_NOSYSTEM='1',GIT_CONFIG_GLOBAL='/dev/null',GIT_NO_REPLACE_OBJECTS='1',GIT_OPTIONAL_LOCKS='0')
            def git(*args):
                return subprocess.check_output(['git','--git-dir',str(gitdir),'-c','core.hooksPath=/dev/null','-c','core.fsmonitor=false',*args],env=env,timeout=30)
            if git('rev-parse','--verify','refs/tags/v3.6.3').decode().strip()!=commit:
                raise ValueError('Offline upstream tag does not resolve to signed commit')
            blob=git('rev-parse',commit+':manifests/install.yaml').decode().strip()
            if not re.fullmatch('[0-9a-f]{40}',blob):raise ValueError('Invalid offline Git blob')
            size=int(git('cat-file','-s',blob))
            if not 0<size<=8_000_000:raise ValueError('Offline install manifest size cap')
            raw=git('cat-file','blob',blob)
            if len(raw)!=size or hashlib.sha1(b'blob %d\0'%len(raw)+raw,usedforsecurity=False).hexdigest()!=blob:
                raise ValueError('Offline Git blob integrity mismatch')
            return raw,blob,lock['files']['argocd.tar']['sha256']


def valkey_inputs(packet,lock):
    """Reuse only byte-identical Valkey materials already present in the approved packet."""
    with material(packet,'alpine-base.tar') as (stream,packet_lock):
        layer=stream.read()
    if hashlib.sha256(layer).hexdigest()!=lock['base']['layer_sha256']:
        raise ValueError('Offline base layer differs from Valkey pin')
    cached={}
    for apk in lock['apks']:
        names=sorted(name for name,pin in packet_lock['files'].items()
                     if name.endswith('.apk') and pin['sha256']==apk['sha256'] and pin['bytes']==apk['bytes'])
        if names:
            with material(packet,names[0]) as (stream,_):cached[apk['id']]=stream.read()
    return layer,cached
