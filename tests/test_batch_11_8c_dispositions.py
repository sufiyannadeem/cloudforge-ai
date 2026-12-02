"""Signed policy integration; all identities/evidence here are synthetic only."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import subprocess

import pytest
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa

ROOT=Path(__file__).resolve().parents[1]
B=runpy.run_path(str(ROOT/'tests/test_batch_11_8b_readiness.py'))
M=runpy.run_path(str(ROOT/'scripts/review-scanner-dispositions.py'))
A=B['A'];RAW=B['RAW'];CATALOG=ROOT/'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json'


def fixture(tmp_path,monkeypatch):
    factory=runpy.run_path(str(ROOT/'tests/synthetic_dispositions.py'))['fixture']
    catalog,working=factory(ROOT,tmp_path)
    monkeypatch.setitem(fixture.__globals__,'CATALOG',catalog)
    monkeypatch.setitem(fixture.__globals__,'WORKING_REPORT',working)
    monkeypatch.setattr(M['time'],'time',lambda:1000)
    verifier,intent,envelope=B['raw_fixture'](tmp_path)
    def key(name):
        private=rsa.generate_private_key(public_exponent=65537,key_size=2048);path=tmp_path/name
        path.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        def sign(value):return private.sign(A['canonical'](value),padding.PKCS1v15(),hashes.SHA256()).hex()
        return path,sign
    authority,authority_sign=key('test-authority.pem');reviewer,sign=key('test-reviewer.pem')
    digest=lambda data:hashlib.sha256(data).hexdigest()
    trust=dict(authority_key=str(authority),authority_key_sha256=digest(authority.read_bytes()),reviewer_key=str(reviewer),
        requester_id=1,source_sha=intent['source'],policy={'identity_issuer':'synthetic-idp','scope_sha256':intent['scope_sha256']},catalog_sha256=digest(CATALOG.read_bytes()))
    enrollment=dict(issuer='synthetic-idp',subject='synthetic-independent-reviewer',reviewer_id=2,
        public_key_sha256=digest(reviewer.read_bytes()),scope_sha256=intent['scope_sha256'],role='independent-reviewer',issued_at=900,expires_at=1100,independence_checked=True)
    evidence={}
    for name in ['rotation','revocation','session_invalidation','all_consumer_inventory','legacy_rejection','replacement_positive']:
        path=tmp_path/(name+'.json');path.write_text('{"synthetic_test_only":true}')
        evidence[name]={'path':str(path),'sha256':digest(path.read_bytes())}
    receipt=dict(purpose='historical-credential-remediation',reviewer_id=2,requester_id=1,catalog_sha256=trust['catalog_sha256'],
        source_sha=intent['source'],scope_sha256=intent['scope_sha256'],issued_at=900,expires_at=1100,receipt_id='synthetic-closure',finding_ids=['GL-1','GL-2','GL-3','GL-4'],evidence=evidence)
    closure={'enrollment':enrollment,'enrollment_signature':authority_sign(enrollment),'receipt':receipt,'signature':sign(receipt)}
    paths={}
    for name,source in [('history_gitleaks','history-gitleaks.redacted.json'),('working_gitleaks','working-gitleaks.redacted.json')]:
        path=tmp_path/envelope['index']['reports'][name]['path'];path.write_bytes((WORKING_REPORT if name=='working_gitleaks' else ROOT/'deploy/readiness/phase3a'/source).read_bytes());paths[name]=path
        envelope['index']['reports'][name].update(sha256=digest(path.read_bytes()),exit_code=1)
    p=dict(id='synthetic-disposition-policy',purpose='historical-credential-dispositions',reviewer_id=2,requester_id=1,
        **{k:intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256']},catalog_sha256=trust['catalog_sha256'],
        raw_report_sha256={k:digest(v.read_bytes()) for k,v in paths.items()},allowed_ids=['GL-1','GL-2','GL-3','GL-4','GL-5','GL-6','PF-1','PF-2'],issued_at=900,expires_at=1100)
    policy={'statement':p,'signature':sign(p),'enrollment':enrollment,'enrollment_signature':authority_sign(enrollment)}
    source_map={}
    for e in json.loads(CATALOG.read_bytes())['verified_nonsecret_evidence'].values():
        identity=(e.get('commit') or 'worktree')+':'+e['path']
        if identity in source_map:continue
        path=tmp_path/('source-'+str(len(source_map)))
        path.write_bytes(subprocess.check_output(['git','show',e['commit']+':'+e['path']],cwd=ROOT) if e.get('commit') else (ROOT/e['path']).read_bytes())
        source_map[identity]=str(path)
    rev={'checked_at':1000,'source':intent['source'],'scope_sha256':intent['scope_sha256'],'approval_ids':[],'reviewers':[]}
    gate=M['HistoricalDispositionGate'](CATALOG,policy,closure,trust,lambda:rev,source_map)
    verifier.dispositions=gate
    def bind():
        policy['signature']=sign(p);closure['signature']=sign(receipt)
        envelope['index'].update(credential_disposition_policy_sha256=gate.policy_sha256,credential_closure_sha256=gate.closure_sha256)
    bind()
    return verifier,gate,intent,envelope,policy,closure,rev,paths,bind


def test_authenticated_policy_preserves_raw_failures_and_default_gate_stays_closed(tmp_path,monkeypatch):
    v,g,i,e,p,c,rev,paths,bind=fixture(tmp_path,monkeypatch)
    before={k:x.read_bytes() for k,x in paths.items()}
    assert v.verify(e,i)
    assert all(e['index']['reports'][k]['exit_code']==1 for k in paths)
    assert before=={k:x.read_bytes() for k,x in paths.items()}
    default=RAW['RawSecurityEvidence'](v.root,v.hosted,v.expected)
    with pytest.raises(ValueError):default.verify(e,i)


@pytest.mark.parametrize('attack',['forged','self','new','rotation','revoked','stale','scope','ksv','source','exit','binding'])
def test_no_blanket_disposition_or_fabricated_remediation(tmp_path,monkeypatch,attack):
    v,g,i,e,p,c,rev,paths,bind=fixture(tmp_path,monkeypatch)
    if attack=='self':p['statement']['reviewer_id']=1
    elif attack=='new':
        path=paths['history_gitleaks'];data=json.loads(path.read_bytes());data.append({'RuleID':'new-secret'})
        path.write_text(json.dumps(data));h=hashlib.sha256(path.read_bytes()).hexdigest()
        p['statement']['raw_report_sha256']['history_gitleaks']=h;e['index']['reports']['history_gitleaks']['sha256']=h
    elif attack=='rotation':c['receipt']['evidence'].pop('rotation')
    elif attack=='revoked':rev['approval_ids']=[p['statement']['id']]
    elif attack=='stale':rev['checked_at']=1
    elif attack=='scope':p['statement']['scope_sha256']='0'*64
    elif attack=='ksv':p['statement']['allowed_ids'].append('KSV-0056')
    elif attack=='source':Path(next(iter(g.source_evidence.values()))).write_text('changed')
    elif attack=='exit':e['index']['reports']['history_gitleaks']['exit_code']=2
    bind()
    if attack=='forged':p['signature']='00'*256
    if attack=='binding':e['index']['credential_disposition_policy_sha256']='0'*64
    with pytest.raises((ValueError,KeyError)):v.verify(e,i)
