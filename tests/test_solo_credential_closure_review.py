"""Synthetic adapter/owner-key fixtures only. Never actual credential closure."""
import copy
import hashlib
from pathlib import Path
import runpy

import pytest
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa

ROOT=Path(__file__).resolve().parents[1]
M=runpy.run_path(str(ROOT/'scripts/review-solo-credential-closure.py'))
F=runpy.run_path(str(ROOT/'tests/test_batch_11_8c_dispositions.py'))

def fixture(tmp_path,monkeypatch):
    _,enterprise,intent,_,_,_,rev,reports,_=F['fixture'](tmp_path,monkeypatch)
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048);key=tmp_path/'synthetic-owner.pem'
    key.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    sha=lambda data:hashlib.sha256(data).hexdigest()
    conditions=dict(project='fixture',namespace='cf-fixture',synthetic_data=True,customer_credentials=False,external_ai=False,
        protected_reserve_usd='50.00',not_before=900,expires_at=1100,allowed_image_digests=['sha256:'+'b'*64],teardown_scope_sha256='c'*64)
    policy=dict(id='synthetic-solo-policy',mode='solo-portfolio-credential-closure',activation_enabled=False,owner_id=1,
        issuer='synthetic-owner-idp',subject='synthetic-owner',owner_key_sha256=sha(key.read_bytes()),source_sha=intent['source'],
        scope_sha256=intent['scope_sha256'],catalog_sha256=sha(enterprise.catalog.read_bytes()),expected_consumers=['frontend','api'],account_inventory_sha256='f'*64,conditions=conditions)
    kinds=M['KINDS'];paths={k:tmp_path/(k+'.json')for k in kinds}
    evidence={k:{'path':p.name,'sha256':sha(p.read_bytes())}for k,p in paths.items()}
    statement=dict(purpose='solo-portfolio-credential-closure',authority_kind='owner-attestation',independent_review=False,owner_id=1,
        issuer=policy['issuer'],subject=policy['subject'],source_sha=intent['source'],scope_sha256=intent['scope_sha256'],
        project='fixture',namespace='cf-fixture',restrictions_sha256=sha(M['D']['canonical'](conditions)),catalog_sha256=policy['catalog_sha256'],
        raw_report_sha256={k:sha(v.read_bytes())for k,v in reports.items()},finding_ids=sorted(M['IDS']),reuse='UNKNOWN',
        receipt_id='synthetic-owner-closure',issued_at=950,expires_at=1050,sequence=1,previous_sha256='d'*64,evidence=evidence)
    envelope={'statement':statement,'signature':'','owner_enrollment':{'synthetic_fixture':True}}
    def sign():envelope['signature']=private.sign(M['D']['canonical'](statement),padding.PKCS1v15(),hashes.SHA256()).hex()
    sign();head={'sequence':0,'sha256':'d'*64}
    proof=dict(source_sha=intent['source'],scope_sha256=intent['scope_sha256'],project='fixture',namespace='cf-fixture',
        evidence_sha256={k:v['sha256']for k,v in evidence.items()},consumer_ids=['api','frontend'],completed={k:['api','frontend']for k in kinds},
        unknown_consumers=[],cross_project_or_pair_reuse=False,used_synthetic_authentication=False,raw_evidence_preserved=True,
        credential_categories=sorted(M['CREDENTIALS']),account_inventory_sha256='f'*64,all_accounts_invalidated=True,session_revocation_failures=[],
        teardown_scope_sha256='c'*64,checked_at=1000)
    enrolled=dict(owner_id=1,issuer=policy['issuer'],subject=policy['subject'],public_key_sha256=policy['owner_key_sha256'],
        role='portfolio-owner',purpose='solo-portfolio-demo',source=intent['source'],scope_sha256=intent['scope_sha256'],restrictions_sha256=statement['restrictions_sha256'])
    review=M['SoloCredentialClosureReview'](policy,tmp_path,key,enterprise.catalog,lambda:rev,lambda:head,lambda paths,p:proof,lambda e,p:enrolled)
    return review,envelope,reports,enterprise.source_evidence,proof,head,rev,sign

def test_owner_review_is_explicitly_not_independent_or_active(tmp_path,monkeypatch):
    v,e,reports,sources,proof,head,rev,sign=fixture(tmp_path,monkeypatch)
    result=v.verify(e,reports,sources)
    assert result['review_complete'] and result['authority_kind']=='owner-attestation'
    assert result['independent_review']is False and result['execution_allowed']is False and result['gate_integration_enabled']is False
    assert head=={'sequence':0,'sha256':'d'*64}
    # Enterprise verifier continues to reject this owner-only envelope.
    with pytest.raises((KeyError,ValueError)):F['M']['verify_closure'](e,{},e['statement']['catalog_sha256'],1000)

@pytest.mark.parametrize('attack',['missing-adapter','enrollment','forged','independent','enterprise','cross-project','expiry','rotation','consumer','simulated-auth','shared','stale-test','tamper','revoked','stale-revocation','replay','new-finding','ksv','category','sessions','during-verification','enrollment-expires'])
def test_no_owner_signature_substitute_for_real_security_closure(tmp_path,monkeypatch,attack):
    v,e,reports,sources,proof,head,rev,sign=fixture(tmp_path,monkeypatch);r=e['statement']
    if attack=='missing-adapter':v.verify_evidence=None
    elif attack=='enrollment':v.verify_enrollment=lambda e,p:{}
    elif attack=='forged':e['signature']='00';sign=lambda:None
    elif attack=='independent':r['independent_review']=True
    elif attack=='enterprise':r['purpose']='historical-credential-remediation'
    elif attack=='cross-project':r['project']='other'
    elif attack=='expiry':r['expires_at']=999
    elif attack=='rotation':r['evidence'].pop('rotation')
    elif attack=='consumer':proof['completed']['legacy_rejection']=['api']
    elif attack=='simulated-auth':proof['used_synthetic_authentication']=True
    elif attack=='shared':proof['cross_project_or_pair_reuse']=True
    elif attack=='stale-test':proof['checked_at']=600
    elif attack=='tamper':(v.root/'rotation.json').write_text('changed')
    elif attack=='revoked':rev['approval_ids']=[r['receipt_id']]
    elif attack=='stale-revocation':rev['checked_at']=969
    elif attack=='replay':head.update(sequence=1,sha256='e'*64)
    elif attack=='new-finding':
        path=reports['history_gitleaks'];import json
        data=json.loads(path.read_bytes());data.append({'RuleID':'undispositioned'});path.write_text(json.dumps(data));r['raw_report_sha256']['history_gitleaks']=hashlib.sha256(path.read_bytes()).hexdigest()
    elif attack=='ksv':r['finding_ids'].append('KSV-0056')
    elif attack=='category':proof['credential_categories'].pop()
    elif attack=='sessions':proof['all_accounts_invalidated']=False
    elif attack=='enrollment-expires':
        old=v.verify_enrollment;calls=[]
        def expires(e,p):
            calls.append(1)
            return old(e,p) if len(calls)==1 else {}
        v.verify_enrollment=expires
    elif attack=='during-verification':
        def mutate(paths,p):
            paths['rotation'].write_text('changed during authenticated probe')
            return proof
        v.verify_evidence=mutate
    sign()
    with pytest.raises(ValueError):v.verify(e,reports,sources)

def test_policy_cannot_expand_beyond_four_day_synthetic_scope(tmp_path,monkeypatch):
    v,e,reports,sources,proof,head,rev,sign=fixture(tmp_path,monkeypatch)
    for field,value in [('synthetic_data',False),('customer_credentials',True),('protected_reserve_usd','0'),('expires_at',900+345601)]:
        p=copy.deepcopy(v.policy);p['conditions'][field]=value
        with pytest.raises(ValueError):M['SoloCredentialClosureReview'](p,v.root,v.key,v.catalog)
