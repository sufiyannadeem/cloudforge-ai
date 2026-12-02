"""Offline security negatives; synthetic signatures never represent owner evidence."""
import hashlib
import json
from pathlib import Path
import runpy
import stat
import tempfile

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT = Path(__file__).resolve().parents[1]
GEN = runpy.run_path(str(ROOT/'scripts/generate-auth-secrets.py'))
REVIEW = runpy.run_path(str(ROOT/'scripts/review-scanner-dispositions.py'))
CATALOG = ROOT/'deploy/readiness/phase3a/finding-dispositions.PROPOSED.json'
REPORTS = [ROOT/'deploy/readiness/phase3a'/n for n in ('history-gitleaks.redacted.json', 'working-gitleaks.redacted.json')]


def test_generator_contract_permissions_and_no_overwrite(capsys):
    with tempfile.TemporaryDirectory() as base:
        target = Path(base)/'rotation'
        GEN['generate'](target)
        assert stat.S_IMODE(target.stat().st_mode) == 0o700
        file = target/'credentials.json'
        assert stat.S_IMODE(file.stat().st_mode) == 0o600
        doc = json.loads(file.read_bytes())
        assert len(doc['items']) == 7
        values = [next(iter(d['stringData'].values())) for d in doc['items']]
        assert len(set(values)) == 7 and all(len(v) == 64 for v in values)
        assert {d['metadata']['name'] for d in doc['items']} == {
            *(f'cloudforge-frontend-{p}' for p in GEN['PAIRS']),
            'cloudforge-aiops-deployment', 'cloudforge-frontend-credentials'}
        prior = file.read_bytes()
        with pytest.raises(FileExistsError): GEN['generate'](target)
        assert file.read_bytes() == prior
        assert capsys.readouterr().out == ''


def test_generator_rejects_public_parent_symlink_and_repo(tmp_path):
    parent = tmp_path/'public'; parent.mkdir(mode=0o755)
    parent.chmod(0o755)
    with pytest.raises(ValueError): GEN['generate'](parent/'secrets')
    link = tmp_path/'link'; link.symlink_to(parent, target_is_directory=True)
    with pytest.raises(ValueError): GEN['generate'](link/'secrets')
    repo = tmp_path/'repo'; repo.mkdir(mode=0o700); (repo/'.git').mkdir(); (repo/'.git'/'HEAD').write_text('ref: refs/heads/test')
    with pytest.raises(ValueError): GEN['generate'](repo/'secrets')


def test_only_verified_false_positives_reviewable_and_no_execution():
    result = REVIEW['evaluate'](REPORTS, CATALOG)
    assert not result['review_complete'] and not result['execution_allowed']
    assert not result['gate_integration_enabled']
    assert {r['id'] for r in result['findings'] if r['status']=='DENIED'} == {'GL-1','GL-2','GL-3','GL-4'}
    assert {r['id'] for r in result['findings'] if r['status']=='VERIFIED_NONSECRET_REVIEW_ONLY'} == {'GL-5','GL-6','PF-1','PF-2'}


def test_new_altered_duplicate_missing_and_unsupported_findings_deny(tmp_path):
    data = json.loads(REPORTS[0].read_bytes())
    for changed in [data+[{'RuleID':'new'}], data+[data[0]], data[1:], [{**data[0], 'StartLine':999}]+data[1:]]:
        path=tmp_path/'scan.json'; path.write_text(json.dumps(changed))
        result=REVIEW['evaluate']([path,REPORTS[1]],CATALOG)
        assert not result['review_complete']
    path.write_text(json.dumps({'Results':[{'Misconfigurations':[{'ID':'KSV-0056'}]}]}))
    with pytest.raises(ValueError): REVIEW['evaluate']([path],CATALOG)


def signed_fixture(tmp_path):
    approval = runpy.run_path(str(ROOT/'services/security-runtime/approval_service.py'))
    canonical = approval['canonical']
    def key(name):
        private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
        path=tmp_path/name
        path.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
        return private,path
    authority,ak=key('authority.pem'); reviewer,rk=key('reviewer.pem')
    def sign(key,value):return key.sign(canonical(value),padding.PKCS1v15(),hashes.SHA256()).hex()
    policy={'identity_issuer':'synthetic-test-only','scope_sha256':'a'*64}
    enrollment={'issuer':policy['identity_issuer'],'subject':'synthetic-independent-test-reviewer','reviewer_id':2,
                'public_key_sha256':hashlib.sha256(rk.read_bytes()).hexdigest(),'scope_sha256':'a'*64,
                'role':'independent-reviewer','issued_at':900,'expires_at':1100,'independence_checked':True}
    evidence={}
    for name in ['rotation','revocation','session_invalidation','all_consumer_inventory','legacy_rejection','replacement_positive']:
        path=tmp_path/(name+'.json');path.write_text('{"synthetic_test_only":true}')
        evidence[name]={'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    receipt={'purpose':'historical-credential-remediation','reviewer_id':2,'requester_id':1,
             'catalog_sha256':hashlib.sha256(CATALOG.read_bytes()).hexdigest(),'source_sha':'b'*40,
             'scope_sha256':'a'*64,'issued_at':900,'expires_at':1100,'receipt_id':'synthetic-only',
             'finding_ids':['GL-1','GL-2','GL-3','GL-4'],'evidence':evidence}
    bundle={'enrollment':enrollment,'enrollment_signature':sign(authority,enrollment),'receipt':receipt,'signature':sign(reviewer,receipt)}
    trust={'authority_key':str(ak),'authority_key_sha256':hashlib.sha256(ak.read_bytes()).hexdigest(),
           'reviewer_key':str(rk),'policy':policy,'requester_id':1,'source_sha':'b'*40,
           'revoked_reviewers':[],'revoked_receipts':[],'revocation_checked_at':995}
    return bundle,trust


def test_authenticated_synthetic_receipt_never_authorizes_execution(tmp_path):
    bundle,trust=signed_fixture(tmp_path)
    result=REVIEW['evaluate'](REPORTS,CATALOG,bundle,trust,now=1000)
    assert result['review_complete'] and not result['execution_allowed']
    assert 'BLOCKED' in result['ksv_status']


@pytest.mark.parametrize('attack',['self','revoked','stale','pin','signature','expiry','source','evidence','no-trust'])
def test_remediation_attacks_deny(tmp_path,attack):
    bundle,trust=signed_fixture(tmp_path)
    if attack=='self':trust['requester_id']=2
    elif attack=='revoked':trust['revoked_reviewers']=[2]
    elif attack=='stale':trust['revocation_checked_at']=1
    elif attack=='pin':trust['authority_key_sha256']='0'*64
    elif attack=='signature':bundle['signature']='00'*256
    elif attack=='expiry':bundle['receipt']['expires_at']=999
    elif attack=='source':trust['source_sha']='c'*40
    elif attack=='evidence':Path(bundle['receipt']['evidence']['rotation']['path']).write_text('changed')
    elif attack=='no-trust':trust=None
    with pytest.raises(ValueError): REVIEW['evaluate'](REPORTS,CATALOG,bundle,trust,now=1000)


def test_duplicate_json_fields_and_changed_nonsecret_evidence_deny(tmp_path):
    path=tmp_path/'scan.json';path.write_text('[{"RuleID":"hidden","RuleID":"generic-api-key"}]')
    with pytest.raises(ValueError): REVIEW['evaluate']([path],CATALOG)
    catalog=json.loads(CATALOG.read_bytes())
    catalog['verified_nonsecret_evidence']['PF-1']['sha256']='0'*64
    policy=tmp_path/'policy.json';policy.write_text(json.dumps(catalog))
    result=REVIEW['evaluate'](REPORTS,policy)
    assert next(x for x in result['findings'] if x['id']=='PF-1')['status']=='DENIED'


@pytest.fixture(autouse=True)
def synthetic_working_inputs(tmp_path,monkeypatch):
    global CATALOG
    factory=runpy.run_path(str(ROOT/'tests/synthetic_dispositions.py'))['fixture']
    catalog,working=factory(ROOT,tmp_path)
    monkeypatch.setitem(globals(),'CATALOG',catalog)
    monkeypatch.setitem(globals(),'REPORTS',[REPORTS[0],working])
