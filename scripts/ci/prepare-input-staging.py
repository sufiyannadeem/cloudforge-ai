#!/usr/bin/env python3
"""Offline staging plans and raw hash receipts. Never fetch, install, approve or unlock."""
import argparse
import gzip
import io
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import tarfile

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[2] / "scripts"))
from secure_paths import operator_path
from secure_paths import read_operator_bytes


ROOT=Path(__file__).resolve().parents[2]
C=runpy.run_path(str(ROOT/'scripts/ci/controller-acquisition.py'))
MAX_OBJECT=C['MAX_OBJECT'];MAX_TOTAL=C['MAX_TOTAL'];MAX_RECORDS=C['MAX_RECORDS']
BATCH=500*1024*1024

def digest(raw):return hashlib.sha256(raw).hexdigest()
def read(path):return C['strict_json'](Path(path).read_bytes())
def write(path,value):
    target = operator_path(path)
    raw = (json.dumps(value, indent=2) + '\n').encode()
    flags = (
        os.O_WRONLY | os.O_CREAT | os.O_EXCL |
        os.O_NOFOLLOW | os.O_NONBLOCK |
        getattr(os, 'O_CLOEXEC', 0)
    )
    fd = os.open(target, flags, 0o600)
    with os.fdopen(fd, 'wb') as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    return digest(raw)

def validate(plan):
    if (plan['purpose']!='apk-bootstrap-staging-only' or plan['execution_allowed']is not False
            or plan['publisher_authenticated']is not False or plan['approval_required']is not True
            or not re.fullmatch('[0-9a-f]{64}',plan['parent_sha256'])
            or type(plan['byte_cap'])is not int or not 0<plan['byte_cap']<=MAX_TOTAL
            or type(plan['wall_seconds'])is not int or not 0<plan['wall_seconds']<=600
            or not 1<=len(plan['objects'])<=MAX_RECORDS):raise ValueError('Bounded unapproved staging plan required')
    seen=set();total=0
    for r in plan['objects']:
        filename=r['filename']
        if (not re.fullmatch(r'[A-Za-z0-9+_.-]+\.apk',filename) or filename.startswith('.')
                or filename!=r['name']+'-'+r['version']+'.apk' or filename in seen
                or r['repository']not in {'main','community'}
                or r['architecture']not in {'x86_64','noarch'} or r['sha256']is not None
                or not re.fullmatch(r'Q1[A-Za-z0-9+/]{27}=',r['index_checksum'])
                or type(r['bytes'])is not int or not 0<r['bytes']<=MAX_OBJECT
                or r['url']!='https://dl-cdn.alpinelinux.org/alpine/v3.24/'+r['repository']+'/x86_64/'+filename):
            raise ValueError('Ambiguous APK identity, URL, checksum or size')
        total+=r['bytes'];seen.add(filename)
    if total!=plan['expected_bytes'] or total>plan['byte_cap']:raise ValueError('Stage byte budget exceeded')
    return total

def plans(source):
    raw=read_operator_bytes(source);data=C['strict_json'](raw);groups=[];current=[];total=0
    for package in data['redis_build']['package_inventory']['packages']:
        r={k:package[k]for k in ['name','version','architecture','repository','bytes','url','index_checksum','sha256']}
        r['filename']=r['name']+'-'+r['version']+'.apk'
        if current and (total+r['bytes']>BATCH or len(current)==MAX_RECORDS):groups.append(current);current=[];total=0
        current.append(r);total+=r['bytes']
    if current:groups.append(current)
    result=[]
    for i,objects in enumerate(groups,1):
        plan={'schema_version':1,'stage':f'apk-{i:02d}','purpose':'apk-bootstrap-staging-only',
              'execution_allowed':False,'publisher_authenticated':False,'approval_required':True,
              'parent_sha256':digest(raw),'byte_cap':BATCH,'wall_seconds':600,
              'expected_bytes':sum(x['bytes']for x in objects),'objects':objects}
        validate(plan);result.append(plan)
    return result

def index_check(plan,index):
    validate(plan)
    if Path(index).stat().st_size>8*1024*1024:raise ValueError('Index bound')
    # Read data only; never extract paths, APK scripts or package contents.
    with gzip.open(index,'rb') as compressed:
        raw=compressed.read(16*1024*1024+1)
    if len(raw)>16*1024*1024:raise ValueError('Expanded index bound')
    with tarfile.open(fileobj=io.BytesIO(raw),mode='r:') as archive:
        members=[m for m in archive.getmembers()if m.name=='APKINDEX']
        if len(members)!=1 or not members[0].isfile()or members[0].size>16*1024*1024:raise ValueError('Native v2 APKINDEX output required')
        text=archive.extractfile(members[0]).read().decode()
    actual={}
    for block in text.split('\n\n'):
        if not block.strip():continue
        record={}
        for line in block.splitlines():
            key,value=line.split(':',1)
            if key in record:raise ValueError('Duplicate native package metadata')
            record[key]=value
        key=(record['P'],record['V'],record['A'])
        if key in actual:raise ValueError('Duplicate native package identity')
        actual[key]=(record['C'],int(record['S']))
    expected={(r['name'],r['version'],r['architecture']):(r['index_checksum'],r['bytes'])for r in plan['objects']}
    if actual!=expected:raise ValueError('Native package metadata differs from signed snapshot')

def receipt(plan,directory,index):
    index_check(plan,index);directory=operator_path(directory)
    if directory.is_symlink()or not directory.is_dir():raise ValueError('Private regular staging directory required')
    allowed={r['filename']for r in plan['objects']}
    if {p.name for p in directory.iterdir()}!=allowed:raise ValueError('Unexpected or missing staged files')
    objects=[]
    for r in plan['objects']:
        path=directory/r['filename']
        if path.is_symlink()or not path.is_file()or path.stat().st_size!=r['bytes']:raise ValueError('Staged APK size/type mismatch')
        objects.append({**r,'sha256':digest(read_operator_bytes(path))})
    return {'schema_version':1,'kind':'raw-derived-pins-not-approval','execution_allowed':False,
            'publisher_authenticated':False,'native_index_sha256':digest(read_operator_bytes(index)),'objects':objects,
            'required':'Separate authentic signature-verification/tool/trust evidence and approval. No executable lock update.'}

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='mode',required=True)
    p=sub.add_parser('plan');p.add_argument('--source',default=str(ROOT/'deploy/readiness/batch-11-8d-inputs.json'), type=operator_path);p.add_argument('--output',required=True, type=operator_path)
    p=sub.add_parser('list');p.add_argument('--plan',required=True, type=operator_path)
    p=sub.add_parser('hash-apks');p.add_argument('--plan',required=True, type=operator_path);p.add_argument('--directory',required=True, type=operator_path);p.add_argument('--native-index',required=True, type=operator_path);p.add_argument('--output',required=True, type=operator_path)
    args=parser.parse_args()
    try:
        if args.mode=='plan':
            output=operator_path(args.output);output.mkdir(mode=0o700,parents=False,exist_ok=False)
            for plan in plans(args.source):
                target=output/(plan['stage']+'.json');sha=write(target,plan)
                print(f"{target} sha256={sha} objects={len(plan['objects'])} bytes={plan['expected_bytes']}")
        else:
            raw=read_operator_bytes(args.plan);plan=C['strict_json'](raw);validate(plan)
            if args.mode=='list':
                for r in plan['objects']:print('\t'.join([r['filename'],str(r['bytes']),r['url']]))
            else:
                result=receipt(plan,args.directory,args.native_index);result['staging_plan_sha256']=digest(raw);write(args.output,result)
    except (ValueError,KeyError,TypeError,OSError,tarfile.TarError) as error:parser.exit(1,f'Staging preparation denied: {error}\n')
