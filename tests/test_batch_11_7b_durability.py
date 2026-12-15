import concurrent.futures
import json
from pathlib import Path
import runpy
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]
oci = runpy.run_path(str(ROOT/'scripts/durable-release.py'))
auth = runpy.run_path(str(ROOT/'scripts/release-authorization.py'))


@pytest.fixture
def keys(tmp_path):
    private, public = tmp_path/'private.pem', tmp_path/'public.pem'
    subprocess.run(['openssl','genpkey','-algorithm','RSA','-pkeyopt','rsa_keygen_bits:2048','-out',str(private)],check=True,capture_output=True)
    subprocess.run(['openssl','pkey','-in',str(private),'-pubout','-out',str(public)],check=True,capture_output=True)
    def sign(data):
        return subprocess.run(['openssl','dgst','-sha256','-sign',str(private)],input=data,capture_output=True,check=True).stdout
    return public, sign


def test_clean_restore_and_tampering(tmp_path, keys):
    public, sign = keys
    store = oci['Layout'](tmp_path/'registry-copy')
    binding = dict(repository='owner/repo',source='a'*40,workflow='release.yml',run_id=1,run_attempt=1,signer='pinned-identity')
    descriptor = store.package(binding,{kind:kind.encode() for kind in oci['KINDS']})
    manifest = store.get(descriptor); signature = sign(manifest)
    store.restore(descriptor,binding,signature,public,tmp_path/'clean-machine')
    assert (tmp_path/'clean-machine/scanner').read_bytes() == b'scanner'
    with pytest.raises(ValueError):
        store.restore(descriptor,{**binding,'source':'b'*40},signature,public,tmp_path/'wrong-source')
    with pytest.raises(ValueError):
        store.restore(descriptor,binding,b'forged',public,tmp_path/'forged')
    layer=json.loads(manifest)['layers'][0]
    (store.root/'blobs/sha256'/layer['digest'][7:]).write_bytes(b'tampered')
    with pytest.raises(ValueError):
        store.restore(descriptor,binding,signature,public,tmp_path/'tampered')
    assert not (tmp_path/'tampered').exists()
    with pytest.raises(ValueError):store.get(dict(digest='sha256:../../escape',size=1))


def controller(tmp_path, keys):
    public, sign = keys
    expected=dict(repository='owner/repo',workflow='release.yml',purpose='production',source='a'*40,artifact_sha256='b'*64,scope_sha256='c'*64,run_id=42,run_attempt=1,requester=1)
    receipt=dict(expected,id='approval-12345678',approver=2,issued_at=100,expires_at=200)
    policy={'repository':'owner/repo','workflow':'release.yml','protected_scopes':{('c'*64,'production')}}
    instance=auth['DurableApprovalController'](tmp_path/'approvals.db',{2:public},policy,clock=lambda:150)
    return instance,expected,receipt,sign(oci['canonical'](receipt))


def test_concurrency_restart_replay_revocation(tmp_path,keys):
    c,e,r,s=controller(tmp_path,keys);c.register(r,s,e)
    def consume(_):
        try:return c.consume(r,s,e)
        except ValueError:return None
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        assert list(pool.map(consume,range(16))).count(r['id'])==1
    restarted,_,_,_=controller(tmp_path,keys)
    with pytest.raises(ValueError):restarted.consume(r,s,e)
    restarted.revoke(r['id'])
    with pytest.raises(ValueError):restarted.register(r,s,e)
    with pytest.raises(ValueError):auth['authorize_execution'](r)


@pytest.mark.parametrize('field,value',[('approver',1),('source','d'*40),('expires_at',140),('scope_sha256','d'*64)])
def test_authenticated_negative(tmp_path,keys,field,value):
    c,e,r,s=controller(tmp_path,keys)
    r[field]=value
    with pytest.raises(ValueError):c.register(r,s,e)


def test_five_day_budget():
    m=runpy.run_path(str(ROOT/'scripts/portfolio-plan.py'))
    result=m['evaluate'](json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_text()))
    assert result['initial_planning_days']==4 and result['planned_lifetime_hours']==108
    planned=next(s for s in result['scenarios'] if s['period']=='108h-planned')
    five=next(s for s in result['scenarios'] if s['period']=='5-day')
    assert planned['combined_preserves_reserve'] and five['expected_preserves_reserve']
    assert result['allowance_usd']=='144.53'


def test_revoked_before_registration_and_signed_scope_changes(tmp_path,keys):
    c,e,r,s=controller(tmp_path,keys)
    c.revoke(r['id'])
    with pytest.raises(ValueError):c.register(r,s,e)
    public,sign=keys
    changed={**r,'id':'approval-87654321','approver':1}
    with pytest.raises(ValueError):c.register(changed,sign(oci['canonical'](changed)),e)
    changed={**r,'id':'approval-87654321','scope_sha256':'d'*64}
    with pytest.raises(ValueError):c.register(changed,sign(oci['canonical'](changed)),{**e,'scope_sha256':'d'*64})
    changed={**r,'id':'approval-87654321','expires_at':140}
    with pytest.raises(ValueError):c.register(changed,sign(oci['canonical'](changed)),e)


def test_registry_origin_and_digest_boundaries():
    for origin in ['http://registry.example','https://user:secret@registry.example','https://registry.example/path']:
        with pytest.raises(ValueError):oci['RegistryReader'](origin,'owner/repo')
    reader=oci['RegistryReader']('https://registry.example','owner/repo')
    with pytest.raises(ValueError):reader.fetch({'digest':'latest','size':1})


def test_rollback_retains_old_digest(tmp_path,keys):
    public,sign=keys;store=oci['Layout'](tmp_path/'store')
    binding=dict(repository='owner/repo',source='a'*40,workflow='release.yml',run_id=1,run_attempt=1,signer='pinned')
    first=store.package(binding,{k:b'old' for k in oci['KINDS']})
    signature=sign(store.get(first))
    store.package({**binding,'source':'b'*40},{k:b'new' for k in oci['KINDS']})
    # Mutable index cannot redirect digest-based rollback; blobs have no automatic GC.
    store.restore(first,binding,signature,public,tmp_path/'rollback')
    assert (tmp_path/'rollback/semantic').read_bytes()==b'old'


def test_precommit_crash_rolls_back_without_reusing_committed_id(tmp_path,keys):
    c,e,r,s=controller(tmp_path,keys);c.register(r,s,e)
    db=c.connect();db.execute('BEGIN IMMEDIATE')
    db.execute("UPDATE approvals SET state='consumed' WHERE id=?",(r['id'],))
    db.close() # SQLite rolls back an uncommitted interrupted transaction.
    restarted,_,_,_=controller(tmp_path,keys)
    assert restarted.consume(r,s,e)==r['id']
    with pytest.raises(ValueError):restarted.consume(r,s,e)


def test_registry_wrong_digest_rejected_offline(monkeypatch):
    import urllib.request
    class Response:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,size):return b'evil'
    class Opener:
        def open(self,request,timeout):
            assert request.full_url.startswith('https://registry.example/v2/owner/repo/blobs/sha256:')
            return Response()
    monkeypatch.setattr(urllib.request,'build_opener',lambda *args:Opener())
    reader=oci['RegistryReader']('https://registry.example','owner/repo')
    with pytest.raises(ValueError):reader.fetch({'digest':oci['digest'](b'good'),'size':4})


@pytest.mark.parametrize('commit',[False,True])
def test_actual_process_crash_recovery(tmp_path,keys,commit):
    import sys
    c,e,r,s=controller(tmp_path,keys);c.register(r,s,e)
    program="""import sqlite3,sys,os
c=sqlite3.connect(sys.argv[1]);c.execute('PRAGMA synchronous=FULL');c.execute('BEGIN IMMEDIATE')
c.execute("UPDATE approvals SET state='consumed' WHERE id=?",(sys.argv[2],))
if sys.argv[3]=='True':c.commit()
os._exit(17)
"""
    crashed=subprocess.run([sys.executable,'-c',program,c.database,r['id'],str(commit)])
    assert crashed.returncode==17
    recovered,_,_,_=controller(tmp_path,keys)
    if commit:
        with pytest.raises(ValueError):recovered.consume(r,s,e)
    else:
        assert recovered.consume(r,s,e)==r['id']
