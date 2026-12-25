"""Unit regressions only; these never establish live Kubernetes acceptance."""
import copy
import json
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
HOSTED=runpy.run_path(str(ROOT/'scripts/ci/hosted_k8s_acceptance.py'))
CFG=json.loads((ROOT/'tests/fixtures/tenant-isolation-inputs.json').read_text())
CFG.pop('purpose',None)
CFG['environment']='integration'
CFG['probe_image']='example.invalid/unit-only@sha256:'+'a'*64


def readiness_gate(mode='ready'):
    gate=LIVE['LiveGate']('unit-only')
    namespace=next(x for x in LIVE['TENANT']['render'](CFG) if x['kind']=='Namespace')
    def read(kind,name):
        if kind=='namespace':return copy.deepcopy(namespace)
        return {'metadata':{'generation':1},'status':{'observedGeneration':1,'typeChecking':{'expressionWarnings':[]}}}
    gate.read=read
    def kubectl(args,item,**kwargs):
        kind=item['kind'];spec=item.get('spec',{})
        if kind=='Pod':bad='nodeName' in spec;policy='pods';message='tenant-no-host-access'
        elif kind in ['Deployment','CronJob']:
            template=spec['jobTemplate']['spec']['template'] if kind=='CronJob' else spec['template']
            bad=not template['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem']
            policy='cronjobs' if kind=='CronJob' else 'workloads';message='tenant-container-security'
        elif kind=='Service':bad=spec['selector']['cloudforge.ai/project-id']=='foreign';policy='services';message='tenant-service-project-selector'
        else:bad='pod-security.kubernetes.io/enforce' not in item['metadata']['labels'];policy='namespaces';message='tenant-restricted-namespace'
        if bad and mode!='accepted':
            stderr=("Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-"+policy+"' with binding 'cloudforge-tenant-"+policy+"' denied request: "+message)
            if mode=='quota':stderr='Error from server (Forbidden): exceeded quota'
            if mode=='wrong-policy':stderr=stderr.replace('cloudforge-tenant-'+policy,'cloudforge-tenant-other')
            if mode=='wrong-message':stderr=stderr.replace(message,'tenant-unknown')
            return SimpleNamespace(returncode=1,stderr=stderr,stdout='')
        if not bad and mode=='positive-fails':return SimpleNamespace(returncode=1,stderr='forbidden',stdout='')
        return SimpleNamespace(returncode=0,stderr='',stdout=json.dumps(item))
    gate.kubectl=kubectl
    return gate


def test_all_five_policy_controls_with_positive_pairs():
    gate=readiness_gate();gate.admission_ready(CFG)
    assert gate.diagnostics[-1]['pending']==[]


@pytest.mark.parametrize('mode',['quota','wrong-policy','wrong-message','positive-fails'])
def test_unrelated_errors_never_establish_readiness(mode):
    with pytest.raises(ValueError):readiness_gate(mode).admission_ready(CFG)


def test_accepted_control_reaches_bounded_deadline(monkeypatch):
    gate=readiness_gate('accepted')
    ticks=iter([0]+[0]*6+[100])
    monkeypatch.setattr(LIVE['time'],'monotonic',lambda:next(ticks))
    with pytest.raises(ValueError,match='timed out'):gate.admission_ready(CFG)
    assert gate.diagnostics[-1]['pending']==['pods','workloads','cronjobs','services','namespaces']


def test_fixture_failure_is_named_redacted_and_never_retried():
    gate=LIVE['LiveGate']('unit-only');calls=[]
    def fail(*args):calls.append(args);raise ValueError('sensitive=never-retain')
    gate.dryrun=fail
    with pytest.raises(ValueError,match='Tenant fixture failed: direct-node-assignment'):
        gate.named_fixture('direct-node-assignment',LIVE['cases'](CFG)[1][1],False)
    assert len(calls)==1
    assert 'sensitive' not in json.dumps(gate.diagnostics)
    assert gate.diagnostics[-1]['status']=='FAIL'


def test_preserves_all_existing_fixture_names():
    fixtures=LIVE['cases'](CFG)
    assert len(fixtures)==36
    assert len({name for name,_,_ in fixtures})==36


def test_network_checks_execute_both_directions_and_positive_witnesses():
    class Gate:
        diagnostics=[]
        def kubectl(self,*a,**k):pass
        def read(self,*a):return {'status':{'podIP':'10.0.0.1'}}
        def tcp(self,*args):calls.append(('positive',args[-1]))
        def denied_path(self,*args):calls.append(('denial',args[0]['namespace'],args[1]['namespace']))
    calls=[]
    second=copy.deepcopy(CFG);second['project_id']='22222222-2222-4222-8222-222222222222'
    HOSTED['verify_tenant_network'](Gate(),[CFG,second],CFG['probe_image'],LIVE['pod'])
    assert len([v for v in calls if v[0]=='positive'])==4
    denials=[v for v in calls if v[0]=='denial']
    assert len(denials)==2 and denials[0][1:]==denials[1][:0:-1]


def test_receipt_rejects_spec_only_network_evidence():
    with pytest.raises(ValueError,match='Tenant isolation'):
        HOSTED['build_acceptance_summary'](release_info={},controller_info={},argocd_k8s_result={},
            tenant_checks={'status':'PASS','network_policies_verified':True},capability_checks={},gitops_evidence={})


def test_readiness_converges_only_on_specific_denials(monkeypatch):
    gate=readiness_gate('accepted');ready=readiness_gate().kubectl
    class Poll:
        def wait(self,seconds):gate.kubectl=ready
    monkeypatch.setitem(LIVE['LiveGate'].admission_ready.__globals__,'Event',Poll)
    gate.admission_ready(CFG)
    rounds=[v for v in gate.diagnostics if v['phase']=='admission-readiness']
    assert len(rounds)==2 and rounds[0]['pending'] and rounds[1]['pending']==[]


def test_typecheck_warnings_block_before_any_controls():
    gate=readiness_gate();original=gate.read
    def read(kind,name):
        result=original(kind,name)
        if kind!='namespace':result['status']['typeChecking']['expressionWarnings']=['warning']
        return result
    gate.read=read
    with pytest.raises(ValueError,match='type-check warning'):gate.admission_ready(CFG)


def test_unexpected_acceptance_has_safe_reason():
    gate=LIVE['LiveGate']('unit-only')
    gate.kubectl=lambda *a,**k:SimpleNamespace(returncode=0,stdout='{}',stderr='')
    with pytest.raises(ValueError,match='unexpected-acceptance'):
        gate.named_fixture('direct-node-assignment',LIVE['cases'](CFG)[1][1],False)
    assert gate.diagnostics[-1]['reason']=='unexpected-acceptance'


def test_network_transport_failure_propagates_without_pass():
    class Gate:
        diagnostics=[]
        def kubectl(self,*a,**k):pass
        def read(self,*a):return {'status':{'podIP':'10.0.0.1'}}
        def tcp(self,*args):raise ValueError('exec transport failed')
    second=copy.deepcopy(CFG);second['project_id']='22222222-2222-4222-8222-222222222222'
    gate=Gate()
    with pytest.raises(ValueError,match='exec transport failed'):
        HOSTED['verify_tenant_network'](gate,[CFG,second],CFG['probe_image'],LIVE['pod'])
    assert not any(v.get('status')=='PASS' for v in gate.diagnostics)


def test_warning_cannot_impersonate_expected_readiness_policy():
    gate=LIVE['LiveGate']('unit-only')
    response=SimpleNamespace(returncode=1,stderr=(
        "Warning: ValidatingAdmissionPolicy 'cloudforge-tenant-pods' denied request: tenant-no-host-access\n"
        "Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-other' with binding 'other' denied request: tenant-no-host-access"))
    with pytest.raises(ValueError,match='No genuine'):
        gate.admission_denial(response,'tenant-no-host-access','cloudforge-tenant-pods')
