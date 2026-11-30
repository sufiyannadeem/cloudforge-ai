"""Adversarial foundation checks; synthetic authorities are not live evidence."""
import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import time
import urllib.error

import pytest
import yaml
from cryptography.hazmat.primitives import hashes,serialization
from cryptography.hazmat.primitives.asymmetric import padding,rsa

ROOT=Path(__file__).resolve().parents[1]
AD=runpy.run_path(str(ROOT/'services/security-runtime/reconciliation_adapters.py'))
PF=runpy.run_path(str(ROOT/'services/security-runtime/portfolio_reconciliation.py'))
RAW=runpy.run_path(str(ROOT/'services/security-runtime/raw_security_evidence.py'))
BASE=runpy.run_path(str(ROOT/'tests/test_approval_bound_reconciliation.py'))
A=BASE['A'];R=BASE['R'];PROJECT=BASE['PROJECT']


def signing(tmp_path,name):
    private=rsa.generate_private_key(public_exponent=65537,key_size=2048);public=tmp_path/name
    public.write_bytes(private.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    def sign(value):return private.sign(A['canonical'](value),padding.PKCS1v15(),hashes.SHA256()).hex()
    return public,sign


def test_signed_revocation_refresh_separate_from_admission_and_rollback(tmp_path):
    store,intent,_,_,_,w=BASE['fixture'](tmp_path);key,sign=signing(tmp_path,'authority.pem');clock=[1000]
    provider=AD['SignedRevocations'](store.journal,key,hashlib.sha256(key.read_bytes()).hexdigest(),'synthetic-authority','a'*64,'b'*40,lambda:clock[0])
    statement=dict(purpose='release-revocations',issuer='synthetic-authority',sequence=1,previous_sha256=None,
        scope_sha256='a'*64,source='b'*40,checked_at=999,expires_at=1029,intent_ids=[],approval_ids=[],reviewers=[])
    envelope={'statement':statement,'signature':sign(statement)}
    with pytest.raises(ValueError):provider.read()
    assert provider.refresh(envelope)=='refreshed';head=w.head
    assert provider.read()['checked_at']==999 and w.head==head
    assert provider.refresh(envelope)=='unchanged' and w.head==head
    bad=copy.deepcopy(statement);bad['sequence']=2;bad['previous_sha256']=hashlib.sha256(A['canonical'](statement)).hexdigest();bad['reviewers']=[1]
    assert provider.refresh({'statement':bad,'signature':sign(bad)})=='refreshed'
    with pytest.raises(ValueError):provider.refresh(envelope)
    removed=copy.deepcopy(bad);removed.update(sequence=3,previous_sha256=hashlib.sha256(A['canonical'](bad)).hexdigest(),reviewers=[])
    with pytest.raises(ValueError):provider.refresh({'statement':removed,'signature':sign(removed)})
    forged=copy.deepcopy(bad);forged['source']='c'*40
    with pytest.raises(ValueError):provider.refresh({'statement':forged,'signature':sign(bad)})
    clock[0]=1030
    with pytest.raises(ValueError):provider.read()


def reader_fixture():
    identity=('cf-'+PROJECT,'','v1','services','app')
    resource={'group':'','version':'v1','resource':'services','name':'app','uid':'object-uid'}
    obj={'apiVersion':'v1','kind':'Service','metadata':{'name':'app','namespace':identity[0],'uid':'object-uid','resourceVersion':'1'},'spec':{}}
    data={'/api/v1/namespaces/kube-system':{'kind':'Namespace','metadata':{'name':'kube-system','uid':'cluster-uid'}},
          '/api/v1/namespaces/'+identity[0]+'/services/app':obj}
    allowed={identity:{'uid':'object-uid','kind':'Service','apiVersion':'v1','owner_uids':[]}}
    reader=AD['IndependentAPIReader'](lambda p:copy.deepcopy(data[p]),'cluster-uid',allowed)
    return reader,data,identity,resource,obj


def test_independent_get_identity_scope_cluster_and_absence():
    reader,data,identity,resource,obj=reader_fixture()
    assert reader(identity[0],resource,'')==obj
    with pytest.raises(ValueError):reader('cf-other',resource,'')
    data['/api/v1/namespaces/kube-system']['metadata']['uid']='other'
    with pytest.raises(ValueError):reader(identity[0],resource,'')
    data['/api/v1/namespaces/kube-system']['metadata']['uid']='cluster-uid'
    path='/api/v1/namespaces/'+identity[0]+'/services/app'
    data[path]['metadata']['ownerReferences']=[{'uid':'victim'}]
    with pytest.raises(ValueError):reader(identity[0],resource,'')
    data[path]=None;assert reader(identity[0],resource,'') is None


def test_inconsistent_subresource_cannot_advance_observation():
    reader,data,identity,resource,obj=reader_fixture();path='/api/v1/namespaces/'+identity[0]+'/services/app'
    data[path+'/status']=copy.deepcopy(obj);data[path+'/status']['metadata']['resourceVersion']='2'
    with pytest.raises(ValueError):reader(identity[0],resource,'status')


@pytest.mark.parametrize('endpoint',['http://api.invalid','https://user:secret@api.invalid','https://api.invalid/path','https://api.invalid?token=secret'])
def test_api_transport_rejects_unprotected_endpoints_without_reading_token(endpoint,tmp_path):
    with pytest.raises(ValueError):AD['HTTPSAPITransport'](endpoint,tmp_path/'missing-ca',tmp_path/'missing-token')


def test_api_transport_only_authoritative404_and_no_credentials_at_construction(tmp_path,monkeypatch):
    token=tmp_path/'token';transport=AD['HTTPSAPITransport']('https://api.invalid',tmp_path/'ca',token)
    assert not token.exists();token.write_text('synthetic-test-only-token')
    class Context:minimum_version=None
    monkeypatch.setattr(AD['ssl'],'create_default_context',lambda **kw:Context())
    class Opener:
        status=404;body={'kind':'Status','reason':'NotFound','code':404}
        def open(self,req,**kwargs):
            assert req.get_method()=='GET' and req.get_header('Authorization')=='Bearer synthetic-test-only-token'
            raise urllib.error.HTTPError(req.full_url,self.status,'synthetic',{},io.BytesIO(json.dumps(self.body).encode()))
    opener=Opener();monkeypatch.setattr(AD['urllib'].request,'build_opener',lambda *args:opener)
    assert transport('/api/v1/namespaces/cf-test/services/app') is None
    opener.body={}
    with pytest.raises(ValueError):transport('/api/v1/namespaces/cf-test/services/app')
    opener.status=403
    with pytest.raises(ValueError):transport('/api/v1/namespaces/cf-test/services/app')


def test_admission_peer_identity_exact_targets_and_no_state_changes(tmp_path):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path);BASE['register'](store,intent,sign)
    adapter=AD['AuthenticatedAdmission'](store,{'apiserver.test'}, {intent['namespace']:PROJECT})
    review={'apiVersion':'admission.k8s.io/v1','kind':'AdmissionReview','request':BASE['request'](intent)}
    raw=A['canonical'](review);head=w.head
    assert adapter.handle({'apiserver.test'},raw)['response']['allowed'] and w.head==head
    assert not adapter.handle({'forged.test'},raw)['response']['allowed']
    review['request']['namespace']='cloudforge'
    assert not adapter.handle({'apiserver.test'},A['canonical'](review))['response']['allowed']
    assert not adapter.handle({'apiserver.test'},b'{"request":{},"request":{}}')['response']['allowed']
    assert w.head==head


def portfolio_fixture(tmp_path):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path)
    intent.update(approver=1,approval_id='portfolio-approval-0001')
    expected=dict(purpose='solo-portfolio-demo',source=intent['source'],artifact_sha256=R['digest'](intent),
        scope_sha256=intent['scope_sha256'],run_id=1,run_attempt=1,requester=1,repository=intent['repository'],workflow=intent['workflow'])
    controller=A['AUTH']['DurableApprovalController'](tmp_path/'portfolio.db',{1:tmp_path/'reviewer.pem'},
        {'repository':intent['repository'],'workflow':intent['workflow'],'protected_scopes':[(intent['scope_sha256'],'solo-portfolio-demo')]})
    authority,enroll_sign=signing(tmp_path,'owner-authority.pem');now=int(time.time())
    conditions=dict(project=PROJECT,namespace=intent['namespace'],synthetic_data=True,customer_credentials=False,
        external_ai=False,protected_reserve_usd='50.00',not_before=now-10,expires_at=now+1000,
        allowed_image_digests=intent['image_digests'],teardown_scope_sha256='d'*64)
    policy=dict(expected_release=expected,owner_id=1,conditions=conditions,cluster_uid='synthetic-cluster',
        enrollment_authority_key=str(authority),enrollment_authority_sha256=hashlib.sha256(authority.read_bytes()).hexdigest(),
        owner_issuer='synthetic-owner-idp',owner_subject='synthetic-owner')
    enrollment=dict(role='portfolio-owner',purpose='solo-portfolio-demo',issuer=policy['owner_issuer'],subject=policy['owner_subject'],
        owner_id=1,scope_sha256=intent['scope_sha256'],source=intent['source'],restrictions_sha256=hashlib.sha256(A['canonical'](conditions)).hexdigest(),
        public_key_sha256=hashlib.sha256((tmp_path/'reviewer.pem').read_bytes()).hexdigest(),issued_at=now-1,expires_at=now+500)
    env={'statement':enrollment,'signature':enroll_sign(enrollment)}
    class Gates:
        deny=False
        def verify(self,*a):
            if self.deny:raise ValueError('Failed mandatory gate')
            return 'synthetic-only'
    gates=Gates()
    def security(value,i):
        if value!={'synthetic_test_only':True}:raise ValueError('No raw security evidence')
    def contract(i):return {k:i[k] for k in ['repository','source']}|{'sha256':i['release_contract_sha256'],'image_digests':sorted(i['image_digests'])}
    def teardown(i):return {'scope_sha256':conditions['teardown_scope_sha256'],'project':PROJECT,'namespace':intent['namespace'],'expires_at':conditions['expires_at']}
    boundary=PF['PortfolioBoundary'](controller,gates,policy,lambda:env,contract,teardown,security)
    receipt={**expected,'id':intent['approval_id'],'approver':1,'issued_at':now-1,'expires_at':now+200}
    request=dict(receipt=receipt,signature=base64.b64encode(sign(receipt)).decode(),gate_statement={},gate_bundle='',security_evidence={'synthetic_test_only':True})
    return boundary,store,intent,sign,rev,request,env,gates


def test_separate_owner_portfolio_does_not_enable_enterprise_self_approval(tmp_path):
    b,store,intent,sign,rev,req,env,gates=portfolio_fixture(tmp_path)
    r=b.offline_reconciler(store.journal,lambda:rev,store.read_object)
    r.register(intent,sign(intent),req)
    assert r.check(PROJECT,'create',BASE['request'](intent))['allowed']
    with b.controller.connect() as db:assert db.execute('SELECT count(*) FROM approvals').fetchone()[0]==0
    enterprise=A['Boundary'](b.controller,store.journal,gates,b.policy,{1:{'scope_sha256':intent['scope_sha256'],'expires_at':int(time.time())+500}})
    e=enterprise.offline_reconciler(store.journal,lambda:rev,store.read_object,b.contract_verifier)
    with pytest.raises(ValueError):e.register(intent,sign(intent),req)


@pytest.mark.parametrize('attack',['production','source','project','expired','forged','gate','raw','teardown','restriction'])
def test_portfolio_fail_closed_boundaries(tmp_path,attack):
    b,store,intent,sign,rev,req,env,gates=portfolio_fixture(tmp_path)
    if attack=='production':b.policy['expected_release']['purpose']='production'
    elif attack=='source':intent['source']='c'*40
    elif attack=='project':intent['project']='22222222-2222-2222-2222-222222222222'
    elif attack=='expired':b.policy['conditions']['expires_at']=1
    elif attack=='forged':env['signature']='00'*256
    elif attack=='gate':gates.deny=True
    elif attack=='raw':req['security_evidence']={}
    elif attack=='teardown':b.teardown_verifier=lambda i:{}
    elif attack=='restriction':b.policy['conditions']['external_ai']=True
    with pytest.raises(ValueError):b.authenticate(intent,sign(intent),req)


def raw_fixture(tmp_path):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path)
    class Hosted:
        def verify(self,statement,bundle,expected):
            assert expected['artifact_sha256']==hashlib.sha256(A['canonical'](statement['index'])).hexdigest()
            if bundle!=b'synthetic-only':raise ValueError('Unverified hosted evidence')
    names=['history_gitleaks','working_gitleaks','iac_trivy','rendered_trivy','image_trivy','sbom','signatures','provenance','release_contract','hosted_verification']
    reports={}
    for name in names:
        obj=[] if name.endswith('gitleaks') else {'SchemaVersion':2,'ArtifactName':'synthetic-fixture','ArtifactType':'synthetic-only','Results':[]} if name.endswith('trivy') else {'synthetic_only':True}
        path=tmp_path/(name+'.json');raw=A['canonical'](obj);path.write_bytes(raw)
        reports[name]={'path':path.name,'sha256':hashlib.sha256(raw).hexdigest(),'exit_code':0}
    intent['release_contract_sha256']=reports['release_contract']['sha256']
    index={k:intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256','release_contract_sha256']};index['reports']=reports
    envelope={'index':index,'bundle':b'synthetic-only','statement':{'index':index,'issued_at':int(time.time())-1,'expires_at':int(time.time())+60}}
    verifier=RAW['RawSecurityEvidence'](tmp_path,Hosted(),{k:intent[k] for k in ['source','repository','workflow','run_id','run_attempt','scope_sha256']})
    return verifier,intent,envelope


@pytest.mark.parametrize('attack',['history','low','exit','missing','tamper','signature','contract','exception'])
def test_raw_gate_evidence_cannot_be_overridden(tmp_path,attack):
    v,intent,envelope=raw_fixture(tmp_path)
    assert v.verify(envelope,intent)
    reports=envelope['index']['reports']
    if attack in ['history','low','exception']:
        name='history_gitleaks' if attack=='history' else 'rendered_trivy'
        obj=[{'RuleID':'real-finding'}] if attack=='history' else {'SchemaVersion':2,'ArtifactName':'fixture','ArtifactType':'fixture','Results':[{'Target':'fixture','Class':'config','Misconfigurations':[{'Severity':'LOW'}]}]}
        if attack=='exception':obj['Results']=[{'Target':'fixture','Class':'config','MisconfSummary':{'Exceptions':1}}]
        raw=A['canonical'](obj);(tmp_path/reports[name]['path']).write_bytes(raw);reports[name]['sha256']=hashlib.sha256(raw).hexdigest()
    elif attack=='exit':reports['image_trivy']['exit_code']=1
    elif attack=='missing':reports.pop('signatures')
    elif attack=='tamper':(tmp_path/reports['provenance']['path']).write_text('{}')
    elif attack=='signature':envelope['bundle']=b'forged'
    elif attack=='contract':intent['release_contract_sha256']='0'*64;envelope['index']['release_contract_sha256']='0'*64
    elif attack=='exception':raise AssertionError()
    with pytest.raises(ValueError):v.verify(envelope,intent)


def test_consolidated_workflow_no_longer_acquires_custom_controller_inputs():
    workflow=yaml.safe_load((ROOT/'.github/workflows/consolidated-release-verification.yml').read_text())
    assert 'controller-quarantine' not in workflow['jobs']
    assert 'controller-quarantine' not in workflow['jobs']['integration-verification']['needs']


def test_analysisrun_requires_known_parent_and_protected_provider_no_controller_exemption(tmp_path):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path)
    parent={'group':'argoproj.io','version':'v1alpha1','resource':'rollouts','name':'app','uid':'known-parent'}
    child={'group':'argoproj.io','version':'v1alpha1','resource':'analysisruns','name':'app-analysis-1','uid':None}
    endpoint='https://prometheus.monitoring.svc.cluster.local:8443'
    obj={'apiVersion':'argoproj.io/v1alpha1','kind':'AnalysisRun','metadata':{'namespace':intent['namespace'],'name':child['name'],
        'ownerReferences':[{'apiVersion':'argoproj.io/v1alpha1','kind':'Rollout','name':'app','uid':'known-parent','controller':True}]},
        'spec':{'metrics':[{'name':'health','provider':{'prometheus':{'address':endpoint,'query':'up'}}}]}}
    intent['resources']={'parent':parent,'child':child};t=intent['transitions'][0]
    t.update(resource='child',after=obj,principal='system:serviceaccount:argo-rollouts:argo-rollouts')
    with pytest.raises(ValueError):BASE['register'](store,intent,sign)
    r=R['Reconciler'](store.journal,store.authenticate,store.revocations,store.read_object,store.cluster_uid,[endpoint])
    BASE['register'](r,intent,sign);req=BASE['request'](intent)
    assert r.check(PROJECT,'create',req)['allowed']
    req['object']['spec']['metrics'][0]['provider']={'job':{'spec':{}}}
    with pytest.raises(ValueError):r.check(PROJECT,'create',req)
    other=copy.deepcopy(intent);other['transitions'][0]['after']['metadata']['ownerReferences'][0]['uid']='victim'
    with pytest.raises(ValueError):r.validate(other)
    other=copy.deepcopy(intent);other['transitions'][0]['subresource']='scale'
    with pytest.raises(ValueError):r.validate(other)


def test_portfolio_uses_existing_scope_set_representation_and_no_purpose_expansion(tmp_path):
    b,store,intent,sign,rev,request,enrollment,gates=portfolio_fixture(tmp_path)
    assert b.controller.policy['protected_scopes']=={(intent['scope_sha256'],'solo-portfolio-demo')}
    b.authenticate(intent,sign(intent),request)
    b.controller.policy['protected_scopes'].add((intent['scope_sha256'],'production'))
    with pytest.raises(ValueError):PF['PortfolioBoundary'](b.controller,gates,b.policy,b.enrollment_reader,b.contract_verifier,b.teardown_verifier,b.security_verifier)


def test_analysisrun_cannot_disable_tls_or_embed_authentication_material(tmp_path):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path)
    resource={'group':'argoproj.io','version':'v1alpha1','resource':'analysisruns','name':'analysis','uid':None}
    parent={'group':'argoproj.io','version':'v1alpha1','resource':'rollouts','name':'app','uid':'known-parent'}
    endpoint='https://prometheus.monitoring.svc.cluster.local:8443'
    obj={'apiVersion':'argoproj.io/v1alpha1','kind':'AnalysisRun','metadata':{'namespace':intent['namespace'],'name':'analysis',
        'ownerReferences':[{'apiVersion':'argoproj.io/v1alpha1','kind':'Rollout','name':'app','uid':'known-parent','controller':True}]},
        'spec':{'metrics':[{'name':'health','provider':{'prometheus':{'address':endpoint,'query':'up','insecure':True}}}]}}
    intent['resources']={'child':resource,'parent':parent};intent['transitions'][0].update(resource='child',after=obj)
    r=R['Reconciler'](store.journal,store.authenticate,store.revocations,store.read_object,store.cluster_uid,[endpoint])
    with pytest.raises(ValueError):r.validate(intent)
    provider=obj['spec']['metrics'][0]['provider']['prometheus'];provider['insecure']=False
    provider['headers']=[{'key':'Authorization','value':'synthetic-not-a-real-secret'}]
    with pytest.raises(ValueError):r.validate(intent)


@pytest.mark.parametrize('profile,native,allowed',[
    ('hosted','success',True), ('dedicated','success',True), ('hosted','failure',False),
])
def test_workflow_aggregate_execution_preserves_every_active_gate(monkeypatch,capsys,profile,native,allowed):
    workflow=yaml.safe_load((ROOT/'.github/workflows/consolidated-release-verification.yml').read_text())
    run=workflow['jobs']['integration-verification']['steps'][0]['run'];lines=run.strip().splitlines()
    assert lines[0]=="python3 - <<'PY'" and lines[-1]=='PY'
    states={'plan':{'result':'success'},'native':{'result':native},
        'postgres-hosted':{'result':'success' if profile=='hosted' else 'skipped'},
        'postgres-dedicated':{'result':'success' if profile=='dedicated' else 'skipped'}}
    monkeypatch.setenv('PROFILE',profile);monkeypatch.setenv('RESULTS',json.dumps(states))
    body='\n'.join(lines[1:-1])
    if allowed:exec(compile(body,'workflow-aggregate-test','exec'),{})
    else:
        with pytest.raises(AssertionError):exec(compile(body,'workflow-aggregate-test','exec'),{})
    capsys.readouterr()


@pytest.mark.parametrize('verifier',[None,lambda:None])
def test_real_reservation_boundary_requires_raw_evidence_before_any_ledger_effect(tmp_path,verifier):
    store,intent,sign,rev,objects,w=BASE['fixture'](tmp_path)
    class Controller:
        calls=[]
        def authenticated(self,*args):return b'synthetic-signature-already-checked'
        def register(self,*args):self.calls.append('register')
        def consume(self,*args):self.calls.append('consume')
    class Gates:
        def verify(self,*args):return 'synthetic-hosted-gate'
    controller=Controller();scope='a'*64
    boundary=A['Boundary'](controller,store.journal,Gates(),
        {'submitter_peer_names':['submitter.test'],'expected_release':{'requester':1,'scope_sha256':scope}},
        {2:{'scope_sha256':scope,'expires_at':int(time.time())+60}},verifier)
    request={'receipt':{'id':'approval-synthetic-only','approver':2},'signature':'','gate_statement':{'expires_at':int(time.time())+60},'gate_bundle':''}
    head=w.head
    with pytest.raises(ValueError):boundary.submit('submitter.test',request)
    assert not controller.calls and w.head==head


def test_raw_evidence_expiry_after_validation_is_not_accepted(tmp_path,monkeypatch):
    verifier,intent,envelope=raw_fixture(tmp_path)
    deadline=envelope['statement']['expires_at']
    monkeypatch.setattr(RAW['time'],'time',lambda:deadline)
    with pytest.raises(ValueError,match='expired'):verifier.verify(envelope,intent)
