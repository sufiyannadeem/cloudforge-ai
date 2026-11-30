"""Offline fixtures only; no payload fetching or real verifier execution."""
import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import tarfile

import pytest

ROOT=Path(__file__).resolve().parents[1]
M=runpy.run_path(str(ROOT/'scripts/ci/prepare-input-staging.py'))

def fixture_plan():
    obj={'name':'fixture','version':'1-r0','architecture':'x86_64','repository':'main','bytes':3,
         'filename':'fixture-1-r0.apk','sha256':None,'index_checksum':'Q1'+'A'*27+'=',
         'url':'https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/fixture-1-r0.apk'}
    return {'purpose':'apk-bootstrap-staging-only','execution_allowed':False,'publisher_authenticated':False,
            'approval_required':True,'parent_sha256':'a'*64,'byte_cap':1024,'wall_seconds':600,'expected_bytes':3,'objects':[obj]}

def native_index(path,record):
    raw=('P:'+record['name']+'\nV:'+record['version']+'\nA:'+record['architecture']+'\nC:'+record['index_checksum']+'\nS:'+str(record['bytes'])+'\n\n').encode()
    with tarfile.open(path,'w:gz')as archive:
        info=tarfile.TarInfo('APKINDEX');info.size=len(raw);archive.addfile(info,io.BytesIO(raw))

@pytest.mark.parametrize('attack',['url','traversal','budget','object','count','approved','digest','identity','duplicate'])
def test_unbounded_or_misbound_plan_denied(attack):
    p=fixture_plan();r=p['objects'][0]
    if attack=='url':r['url']=r['url'].replace('dl-cdn.alpinelinux.org','evil.invalid')
    elif attack=='traversal':r['filename']='../payload.apk'
    elif attack=='budget':p['byte_cap']=M['MAX_TOTAL']+1
    elif attack=='object':r['bytes']=M['MAX_OBJECT']+1;p['expected_bytes']=r['bytes']
    elif attack=='count':p['objects']*=257;p['expected_bytes']=771
    elif attack=='approved':p['execution_allowed']=True
    elif attack=='digest':r['sha256']='b'*64
    elif attack=='identity':r['version']='2-r0'
    elif attack=='duplicate':p['objects'].append(copy.deepcopy(r));p['expected_bytes']=6
    with pytest.raises(ValueError):M['validate'](p)

def test_native_wrong_identity_or_snapshot_checksum_denied(tmp_path):
    p=fixture_plan();r=copy.deepcopy(p['objects'][0]);r['index_checksum']='Q1'+'B'*27+'='
    native_index(tmp_path/'index',r)
    with pytest.raises(ValueError):M['index_check'](p,tmp_path/'index')

def test_hash_receipt_is_not_authentication_and_rejects_missing_extra_symlink_size(tmp_path):
    p=fixture_plan();native_index(tmp_path/'index',p['objects'][0]);directory=tmp_path/'files';directory.mkdir();payload=directory/'fixture-1-r0.apk'
    payload.write_bytes(b'APK');out=M['receipt'](p,directory,tmp_path/'index')
    assert out['objects'][0]['sha256']==hashlib.sha256(b'APK').hexdigest()
    assert out['publisher_authenticated']is False and out['execution_allowed']is False
    payload.write_bytes(b'BAD')
    assert M['receipt'](p,directory,tmp_path/'index')['objects'][0]['sha256']!=out['objects'][0]['sha256']
    # Same-size bytes are raw pins only, never a substitute for native signature proof.
    payload.write_bytes(b'long')
    with pytest.raises(ValueError):M['receipt'](p,directory,tmp_path/'index')
    payload.unlink();payload.symlink_to(tmp_path/'index')
    with pytest.raises(ValueError):M['receipt'](p,directory,tmp_path/'index')
    payload.unlink()
    with pytest.raises(ValueError):M['receipt'](p,directory,tmp_path/'index')
    payload.write_bytes(b'APK');(directory/'extra').write_bytes(b'x')
    with pytest.raises(ValueError):M['receipt'](p,directory,tmp_path/'index')

def test_large_input_is_split_without_raising_any_limit(tmp_path):
    packages=[]
    for name in ['one','two','three']:
        r=fixture_plan()['objects'][0];r.update(name=name,bytes=250*1024*1024,url=f'https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/{name}-1-r0.apk');packages.append(r)
    source=tmp_path/'source';source.write_text(json.dumps({'redis_build':{'package_inventory':{'packages':packages}}}))
    plans=M['plans'](source)
    assert [len(p['objects'])for p in plans]==[2,1]
    assert all(M['validate'](p)<=M['MAX_TOTAL']for p in plans)
    assert all(p['approval_required'] and not p['execution_allowed']for p in plans)


def test_noarch_requires_explicit_plan_and_exact_native_metadata(tmp_path):
    p=fixture_plan();record=copy.deepcopy(p['objects'][0]);record['architecture']='noarch';native_index(tmp_path/'index',record)
    with pytest.raises(ValueError):M['index_check'](p,tmp_path/'index')
    p['objects'][0]['architecture']='noarch'
    M['index_check'](p,tmp_path/'index')
    p['objects'][0]['architecture']='aarch64'
    with pytest.raises(ValueError):M['validate'](p)
