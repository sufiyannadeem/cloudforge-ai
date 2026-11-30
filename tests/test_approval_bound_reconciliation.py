"""Offline foundation tests; synthetic approvals/observation are not live proof."""
import copy
import hashlib
import json
from pathlib import Path
import runpy
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT=Path(__file__).resolve().parents[1]
A=runpy.run_path(str(ROOT/'services/security-runtime/approval_service.py'))
R=runpy.run_path(str(ROOT/'services/security-runtime/release_reconciliation.py'))
PROJECT='11111111-1111-1111-1111-111111111111'
PRINCIPAL='system:serviceaccount:argocd:argocd-application-controller'

class Witness:
    def __init__(self):self.head=(0,'0'*64);self.crash=False
    def read(self):return self.head
    def compare_and_swap(self,old,new):
        if old!=self.head:raise ValueError('conflict')
        self.head=new
        if self.crash:raise RuntimeError('crash after witness persisted')


def fixture(tmp_path):
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    public=tmp_path/'reviewer.pem'
    public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    witness=Witness();journal=A['WitnessedJournal'](tmp_path/'release.db',witness)
    rev={'checked_at':int(time.time()),'scope_sha256':'a'*64,'source':'b'*40,'intent_ids':[],'approval_ids':[],'reviewers':[]}
    objects={}
    def authenticate(intent,sig,authorization):
        # Real crypto, synthetic test reviewer. This is NOT the hosted-gate adapter.
        if authorization!={'synthetic_test_only':True}:raise ValueError('test scope')
        A['DURABLE']['verify_signature'](A['canonical'](intent),sig,public)
    store=R['Reconciler'](journal,authenticate,lambda:copy.deepcopy(rev),
        lambda namespace,resource,sub:copy.deepcopy(objects.get(resource['name'])), 'synthetic-cluster')
    namespace='cf-'+PROJECT
    service={'apiVersion':'v1','kind':'Service','metadata':{'name':'app','namespace':namespace},
             'spec':{'type':'ClusterIP','selector':{'app':'app'},'ports':[{'port':8080,'targetPort':8080}]}}
    intent={'id':'release-1','project':PROJECT,'namespace':namespace,'cluster_uid':'synthetic-cluster',
            'sequence':1,'previous_intent':None,'approval_id':'approval-1','approver':2,'source':'b'*40,
            'repository':'owner/repo','workflow':'release.yml','run_id':1,'run_attempt':1,'scope_sha256':'a'*64,
            'release_contract_sha256':'c'*64,'image_digests':['sha256:'+'d'*64],
            'issued_at':int(time.time())-1,'expires_at':int(time.time())+300,'rollback_target':None,
            'resources':{'svc':{'group':'','version':'v1','resource':'services','name':'app','uid':None}},
            'transitions':[{'id':'create','resource':'svc','principal':PRINCIPAL,'operation':'CREATE','subresource':'',
                            'before':None,'after':service,'requires':[]}]}
    def sign(value):return key.sign(A['canonical'](value),padding.PKCS1v15(),hashes.SHA256())
    return store,intent,sign,rev,objects,witness


def request(intent,t=None,old=None,new=None):
    t=t or intent['transitions'][0];resource=intent['resources'][t['resource']]
    return {'uid':'api-request','operation':t['operation'],'namespace':intent['namespace'],'name':resource['name'],
            'resource':{k:resource[k] for k in ['group','version','resource']},'subResource':t['subresource'],
            'userInfo':{'username':t['principal']},'oldObject':copy.deepcopy(old if old is not None else t['before']),
            'object':copy.deepcopy(new if new is not None else t['after'])}


def register(store,intent,sign):return store.register(intent,sign(intent),{'synthetic_test_only':True})

def persisted(obj,version='1'):
    obj=copy.deepcopy(obj);obj['metadata'].update(uid='observed-uid',resourceVersion=version);return obj


def test_create_admission_is_readonly_observation_and_restart_are_idempotent(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    register(store,intent,sign);head=w.head
    assert register(store,intent,sign)==R['digest'](intent) and w.head==head
    for _ in range(2):assert store.check(PROJECT,'create',request(intent))['allowed']
    assert w.head==head
    with pytest.raises(ValueError):store.observe(PROJECT,'create')
    objects['app']=persisted(intent['transitions'][0]['after'])
    assert store.observe(PROJECT,'create')=='observed'
    assert store.observe(PROJECT,'create')=='already-observed'
    restarted=R['Reconciler'](store.journal,store.authenticate,store.revocations,store.read_object,store.cluster_uid)
    assert restarted.observe(PROJECT,'create')=='already-observed'
    with pytest.raises(ValueError):restarted.check(PROJECT,'create',request(intent))


@pytest.mark.parametrize('attack',['principal','namespace','name','resource','subresource','operation','manifest','cluster','signature','stale','revoked','expired'])
def test_adversarial_admission_and_registration(tmp_path,attack):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    if attack=='cluster':
        intent['cluster_uid']='other'
        with pytest.raises(ValueError):register(store,intent,sign)
        return
    if attack=='signature':
        with pytest.raises(ValueError):store.register(intent,b'bad',{'synthetic_test_only':True})
        return
    register(store,intent,sign);req=request(intent)
    if attack=='principal':req['userInfo']['username']='system:serviceaccount:cloudforge:cloudforge-deployment-service'
    elif attack=='namespace':req['namespace']='cf-22222222-2222-2222-2222-222222222222'
    elif attack=='name':req['name']='victim'
    elif attack=='resource':req['resource']['resource']='secrets'
    elif attack=='subresource':req['subResource']='status'
    elif attack=='operation':req['operation']='DELETE'
    elif attack=='manifest':req['object']['spec']['type']='NodePort'
    elif attack=='stale':rev['checked_at']=1
    elif attack=='revoked':rev['approval_ids']=[intent['approval_id']]
    elif attack=='expired':rev['checked_at']=int(time.time())+1
    head=w.head
    review=store.review(PROJECT,'create',{'apiVersion':'admission.k8s.io/v1','kind':'AdmissionReview','request':req})
    assert not review['response']['allowed'] and w.head==head


def test_update_delete_preconditions_and_persisted_dependencies(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    before=intent['transitions'][0]['after'];after=copy.deepcopy(before);after['spec']['selector']['revision']='approved'
    intent['transitions'] += [dict(id='promote',resource='svc',principal='system:serviceaccount:argo-rollouts:argo-rollouts',
        operation='UPDATE',subresource='',before=before,after=after,requires=['create']),
        dict(id='delete',resource='svc',principal=PRINCIPAL,operation='DELETE',subresource='',before=after,after=None,requires=['promote'])]
    register(store,intent,sign)
    with pytest.raises(ValueError):store.check(PROJECT,'promote',request(intent,intent['transitions'][1]))
    objects['app']=persisted(before);store.observe(PROJECT,'create')
    req=request(intent,intent['transitions'][1],persisted(before),persisted(after))
    assert store.check(PROJECT,'promote',req)['allowed']
    bad=copy.deepcopy(req);bad['object']['metadata']['uid']='different'
    with pytest.raises(ValueError):store.check(PROJECT,'promote',bad)
    bad=copy.deepcopy(req);bad['oldObject']['metadata']['resourceVersion']='stale'
    with pytest.raises(ValueError):store.check(PROJECT,'promote',bad)
    with pytest.raises(ValueError):store.observe(PROJECT,'promote')
    objects['app']=persisted(after,'2');store.observe(PROJECT,'promote')
    req=request(intent,intent['transitions'][2],old=persisted(after,'2'))
    with pytest.raises(KeyError):store.check(PROJECT,'delete',req)
    req['options']={'preconditions':{'uid':'observed-uid','resourceVersion':'2'},'propagationPolicy':'Foreground'}
    assert store.check(PROJECT,'delete',req)['allowed']
    with pytest.raises(ValueError):store.observe(PROJECT,'delete')
    objects.pop('app');assert store.observe(PROJECT,'delete')=='observed'


def test_rollback_replay_and_concurrent_registration(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path);register(store,intent,sign)
    head=R['digest'](intent)
    newer=copy.deepcopy(intent);newer.update(id='release-2',approval_id='approval-2',sequence=2,previous_intent=head,rollback_target=head)
    def race(index):
        candidate=copy.deepcopy(newer);candidate['id']+='-'+str(index);candidate['approval_id']+='-'+str(index)
        try:register(store,candidate,sign);return True
        except ValueError:return False
    with ThreadPoolExecutor(2) as pool:assert sum(pool.map(race,[1,2]))==1
    with pytest.raises(ValueError):register(store,intent,sign)


def test_journal_tamper_restore_and_crash_after_witness_fail_closed(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path);register(store,intent,sign)
    backup=tmp_path/'backup.db'
    with sqlite3.connect(store.journal.database) as source,sqlite3.connect(backup) as dest:source.backup(dest)
    objects['app']=persisted(intent['transitions'][0]['after']);store.observe(PROJECT,'create')
    old=A['WitnessedJournal'](backup,w)
    with pytest.raises(ValueError):old.snapshot()
    with sqlite3.connect(store.journal.database) as db:db.execute('UPDATE events SET body=? WHERE sequence=1',(b'{}',))
    with pytest.raises(ValueError):store.check(PROJECT,'create',request(intent))
    crashdir=tmp_path/'crash';crashdir.mkdir();other,proposal,sig,_,_,witness=fixture(crashdir);witness.crash=True
    with pytest.raises(RuntimeError):register(other,proposal,sig)
    with pytest.raises(ValueError):other.snapshot()


def test_protected_resources_unknown_images_and_controller_exemption_deny(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    bad=copy.deepcopy(intent);bad['resources']['svc']['resource']='roles'
    with pytest.raises(ValueError):register(store,bad,sign)
    bad=copy.deepcopy(intent);bad['transitions'][0]['after']['spec']['image']='repo/app:latest'
    with pytest.raises(ValueError):register(store,bad,sign)
    register(store,intent,sign);req=request(intent);req['userInfo']['username']='system:kube-controller-manager'
    assert not store.review(PROJECT,'create',{'apiVersion':'admission.k8s.io/v1','kind':'AdmissionReview','request':req})['response']['allowed']


def test_existing_boundary_binds_contract_and_never_consumes_approval(tmp_path):
    import base64
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    public=tmp_path/'enrolled.pem';public.write_bytes(key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    def signature(value):return key.sign(A['canonical'](value),padding.PKCS1v15(),hashes.SHA256())
    intent['approval_id']='approval-test-00000001'
    expected={'purpose':'restricted-acceptance','source':intent['source'],'artifact_sha256':R['digest'](intent),
        'scope_sha256':intent['scope_sha256'],'run_id':1,'run_attempt':1,'requester':1,
        'repository':intent['repository'],'workflow':intent['workflow']}
    controller=A['AUTH']['DurableApprovalController'](tmp_path/'approvals.db',{2:public},
        {'repository':intent['repository'],'workflow':intent['workflow'],
         'protected_scopes':[(intent['scope_sha256'],'restricted-acceptance')]})
    class Gates:
        reject=False
        def verify(self,*args):
            if self.reject:raise ValueError('mandatory gate failed')
            return 'synthetic-gate-only'
    gates=Gates()
    boundary=A['Boundary'](controller,store.journal,gates,{'expected_release':expected,'cluster_uid':'synthetic-cluster'},
        {2:{'expires_at':int(time.time())+300,'scope_sha256':intent['scope_sha256']}})
    contract={'sha256':intent['release_contract_sha256'],'source':intent['source'],'repository':intent['repository'],
              'image_digests':sorted(intent['image_digests'])}
    adapter=boundary.offline_reconciler(store.journal,lambda:copy.deepcopy(rev),store.read_object,lambda i:copy.deepcopy(contract))
    receipt={**expected,'id':intent['approval_id'],'approver':2,'issued_at':int(time.time())-1,'expires_at':int(time.time())+200}
    auth={'receipt':receipt,'signature':base64.b64encode(signature(receipt)).decode(),'gate_statement':{},'gate_bundle':''}
    adapter.register(intent,signature(intent),auth)
    assert adapter.check(PROJECT,'create',request(intent))['allowed']
    with controller.connect() as db:assert db.execute('SELECT count(*) FROM approvals').fetchone()[0]==0
    gates.reject=True
    with pytest.raises(ValueError):adapter.check(PROJECT,'create',request(intent))
    gates.reject=False;contract['sha256']='0'*64
    with pytest.raises(ValueError):adapter.check(PROJECT,'create',request(intent))


def test_derived_objects_and_status_require_exact_signed_transition(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    obj={'apiVersion':'apps/v1','kind':'ReplicaSet','metadata':{'name':'app-revision','namespace':intent['namespace'],
        'ownerReferences':[{'apiVersion':'argoproj.io/v1alpha1','kind':'Rollout','name':'app','uid':'approved-parent','controller':True}]},
        'spec':{'replicas':1,'template':{'spec':{'containers':[{'name':'app','image':'repo/app@sha256:'+'d'*64}]}}}}
    intent['resources']={'child':{'group':'apps','version':'v1','resource':'replicasets','name':'app-revision','uid':None}}
    t=intent['transitions'][0];t.update(resource='child',principal='system:serviceaccount:argo-rollouts:argo-rollouts',after=obj)
    status=copy.deepcopy(obj);status['status']={'readyReplicas':1}
    intent['transitions'].append(dict(id='status',resource='child',principal='system:serviceaccount:argo-rollouts:argo-rollouts',
        operation='UPDATE',subresource='status',before=obj,after=status,requires=['create']))
    register(store,intent,sign)
    req=request(intent);assert store.check(PROJECT,'create',req)['allowed']
    bad=copy.deepcopy(req);bad['object']['metadata']['ownerReferences'][0]['uid']='victim'
    with pytest.raises(ValueError):store.check(PROJECT,'create',bad)
    objects['app-revision']=persisted(obj);store.observe(PROJECT,'create')
    req=request(intent,intent['transitions'][1],persisted(obj),persisted(status))
    assert store.check(PROJECT,'status',req)['allowed']
    req['object']['spec']['replicas']=99
    with pytest.raises(ValueError):store.check(PROJECT,'status',req)


def test_expired_intent_and_revoked_intent_or_reviewer_deny(tmp_path):
    store,intent,sign,rev,objects,w=fixture(tmp_path)
    expired=copy.deepcopy(intent);expired.update(issued_at=int(time.time())-100,expires_at=int(time.time())-1)
    with pytest.raises(ValueError):register(store,expired,sign)
    register(store,intent,sign)
    for key,value in [('intent_ids',intent['id']),('reviewers',intent['approver'])]:
        rev[key]=[value]
        with pytest.raises(ValueError):store.check(PROJECT,'create',request(intent))
        rev[key]=[]
    req=request(intent);req['requestResource']={'group':'','version':'v1','resource':'secrets'}
    with pytest.raises(ValueError):store.check(PROJECT,'create',req)
