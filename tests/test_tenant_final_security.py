"""No live requests: verify the acceptance gate cannot invent enforcement proof."""
import copy
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
import sys
sys.path.insert(0, str(ROOT / 'scripts'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
RENDER=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))

@pytest.mark.parametrize('allowed,outcome',[(False,'timeout'),(True,'connected')])
def test_structured_socket_success_is_bound_to_nonce_and_target(allowed,outcome):
    gate=LIVE['LiveGate']('unused')
    def response(args,**kwargs):
        return SimpleNamespace(returncode=0,stderr='',stdout=json.dumps({'host':args[-3],'port':int(args[-2]),'nonce':args[-1],'outcome':outcome}))
    gate.kubectl=response
    gate.tcp({'namespace':'test','pod':'test'},'10.0.0.1',8080,allowed)

@pytest.mark.parametrize('failure',['api-timeout','exec-timeout','unreachable','refused','bad-json','stale-nonce','wrong-target','wrong-port','extra-data'])
def test_network_errors_or_stale_results_never_count_as_denial(failure):
    gate=LIVE['LiveGate']('unused')
    def response(args,**kwargs):
        value={'host':args[-3],'port':int(args[-2]),'nonce':args[-1],'outcome':'timeout'}
        code=0;stderr=''
        if failure in ['api-timeout','exec-timeout']:code=1;stderr='request timed out'
        if failure in ['unreachable','refused']:value['outcome']='error'
        if failure=='stale-nonce':value['nonce']='stale'
        if failure=='wrong-target':value['host']='other'
        if failure=='wrong-port':value['port']=443
        if failure=='extra-data':value['extra']='untrusted'
        return SimpleNamespace(returncode=code,stderr=stderr,stdout='not JSON' if failure=='bad-json' else json.dumps(value))
    gate.kubectl=response
    with pytest.raises(ValueError):gate.tcp({'namespace':'test','pod':'test'},'10.0.0.1',8080,False)

@pytest.mark.parametrize('message',[
    'Warning: cloudforge-tenant-workloads\nError from server (Forbidden): RBAC denied',
    'Error from server (Forbidden): exceeded quota',
    'Error: request timed out mentioning cloudforge-tenant-workloads',
    'Error from server (NotFound): cloudforge-tenant-services not found',
])
def test_generic_api_warning_or_quota_is_not_admission_proof(message):
    with pytest.raises(ValueError):LIVE['LiveGate']('unused').admission_denial(SimpleNamespace(returncode=1,stderr=message))


def test_witness_must_succeed_before_and_after_denial():
    gate=LIVE['LiveGate']('unused');calls=[]
    gate.tcp=lambda *args:calls.append(args)
    gate.denied_path('tenant','witness','10.0.0.1',8080)
    assert calls==[('witness','10.0.0.1',8080,True),('tenant','10.0.0.1',8080,False),('witness','10.0.0.1',8080,True)]


def test_quota_requires_reported_status_and_upgrade_headroom():
    per={'pods':'1','requests.cpu':'100m','limits.cpu':'500m','requests.memory':'128Mi','limits.memory':'512Mi','requests.ephemeral-storage':'16Mi','limits.ephemeral-storage':'128Mi'}
    hard={'pods':'12','requests.cpu':'2','limits.cpu':'6','requests.memory':'2Gi','limits.memory':'6Gi','requests.ephemeral-storage':'512Mi','limits.ephemeral-storage':'2Gi'}
    quota={'spec':{'hard':hard},'status':{'hard':hard.copy(),'used':{k:'0' for k in per}}}
    LIVE['require_headroom']({'additional_peak_pods':4},quota)
    for change in ['missing','stale','exhausted']:
        bad=copy.deepcopy(quota)
        if change=='missing':bad['status']['used'].pop('pods')
        if change=='stale':bad['status']['hard']['pods']='100'
        if change=='exhausted':bad['status']['used']['pods']='9'
        with pytest.raises((ValueError,KeyError)):LIVE['require_headroom']({'additional_peak_pods':4},bad)


def test_eks_requires_strict_enabled_primary_interface_policy():
    ds={'metadata':{'generation':1},'status':{'observedGeneration':1,'desiredNumberScheduled':1,'updatedNumberScheduled':1,'numberReady':1,'numberAvailable':1},'spec':{'template':{'spec':{'containers':[
        {'name':'aws-node','env':[{'name':'VPC_CNI_VERSION','value':'v1.21.0'},{'name':'NETWORK_POLICY_ENFORCING_MODE','value':'strict'}]},
        {'name':'aws-eks-nodeagent','args':['--enable-network-policy=true']},
    ]}}}}
    LIVE['require_eks_backend']({'network_backend':'eks-vpc-cni'},ds)
    stale=copy.deepcopy(ds);stale['status']['updatedNumberScheduled']=0
    with pytest.raises(ValueError):LIVE['require_eks_backend']({'network_backend':'eks-vpc-cni'},stale)
    bad=copy.deepcopy(ds);bad['spec']['template']['spec']['containers'][0]['env'][1]['value']='standard'
    with pytest.raises(ValueError):LIVE['require_eks_backend']({'network_backend':'eks-vpc-cni'},bad)
    with pytest.raises(ValueError):LIVE['require_eks_service_ports']([{'spec':{'ports':[{'port':80,'targetPort':8080}]}}])
    LIVE['require_eks_service_ports']([{'spec':{'ports':[{'port':8080,'targetPort':8080}]}}])


def test_cel_scheduling_and_service_constraints_are_explicit():
    policies=RENDER['policies']();rules={v['message']:v['expression'] for p in policies if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}
    pod=next(p for p in policies if p['metadata']['name']=='cloudforge-tenant-pods')
    node=next(v['expression'] for v in pod['spec']['validations'] if v['message']=='tenant-no-host-access')
    assert "request.operation == 'UPDATE'" in node
    assert 'variables.p.nodeName == oldObject.spec.nodeName' in node
    for template in [p for p in policies if p['kind']=='ValidatingAdmissionPolicy' and p['metadata']['name'] in {'cloudforge-tenant-workloads','cloudforge-tenant-cronjobs'}]:
        assert all('oldObject.spec.nodeName' not in v['expression'] for v in template['spec']['validations'])
    assert 'tenant-service-identity' in rules and 'oldObject' in rules['tenant-service-selector-immutable']
    assert 'oldObject.spec.selector' in rules['tenant-service-controller-hash']
    assert 'request.userInfo.username' not in rules['tenant-service-controller-hash']
    assert 'oldObject.metadata.labels' in rules['tenant-service-environment-immutable']
    assert "k8s.v1.cni.cncf.io/" in rules['tenant-primary-interface-only']

@pytest.mark.parametrize('failure',['none','identity','cluster','transport'])
def test_runtime_deployer_identity_and_cluster_are_not_assumed(failure):
    image='example.invalid/deployer@sha256:'+'a'*64
    config={'deployer_probe':{'namespace':'cloudforge','pod':'deployer'},'deployer_image':image,'live_probes':{'service':'app'}}
    class Gate:
        def read(self,kind,name,namespace):
            if kind=='pod':return {'spec':{'containers':[{'name':'deployment-service','image':image}]}}
            return {'metadata':{'uid':'audited-service-uid'}}
        def kubectl(self,args):
            if failure=='transport':raise ValueError('API failed')
            if 'whoami' in args:
                return SimpleNamespace(stdout=json.dumps({'status':{'userInfo':{'username':'wrong' if failure=='identity' else 'system:serviceaccount:cloudforge:cloudforge-deployment-service'}}}))
            return SimpleNamespace(stdout=json.dumps({'metadata':{'uid':'other' if failure=='cluster' else 'audited-service-uid'}}))
    if failure=='none':LIVE['require_runtime_deployer'](Gate(),config,'cf-project')
    else:
        with pytest.raises(ValueError):LIVE['require_runtime_deployer'](Gate(),config,'cf-project')

@pytest.mark.parametrize('code,out,err',[(0,'no',''),(1,'no','Error from server: timed out'),(1,'',''),(0,'yes','')])
def test_rbac_transport_errors_never_manufacture_denial(code,out,err):
    gate=LIVE['LiveGate']('unused');gate.kubectl=lambda *a,**k:SimpleNamespace(returncode=code,stdout=out,stderr=err)
    with pytest.raises(ValueError):gate.denied_permission('principal','patch','services','namespace')


def test_positive_dryrun_requires_a_real_matching_object():
    gate=LIVE['LiveGate']('unused')
    item={'kind':'Pod','metadata':{'name':'fixture','namespace':'cf-project'}}
    for value in [{},{'kind':'Service','metadata':item['metadata']},{'kind':'Pod','metadata':{'name':'other','namespace':'cf-project'}}]:
        gate.kubectl=lambda *a,**k:SimpleNamespace(returncode=0,stdout=json.dumps(value))
        with pytest.raises(ValueError):gate.dryrun(item,True)


def test_declared_networks_must_cover_actual_live_allocations():
    config={'cluster_networks':{'pods':['10.240.0.0/16'],'services':['10.96.0.0/16']}}
    pods={'items':[{'spec':{},'status':{'podIP':'10.240.1.1'}},{'spec':{'hostNetwork':True},'status':{'podIP':'192.168.1.1'}}]}
    services={'items':[{'spec':{'clusterIP':'10.96.0.1'}},{'spec':{'clusterIP':'None'}}]}
    LIVE['require_network_inventory'](config,pods,services)
    bad=copy.deepcopy(pods);bad['items'][0]['status']['podIP']='10.0.0.1'
    with pytest.raises(ValueError):LIVE['require_network_inventory'](config,bad,services)
    bad=copy.deepcopy(services);bad['items'][0]['spec']['clusterIP']='10.0.0.1'
    with pytest.raises(ValueError):LIVE['require_network_inventory'](config,pods,bad)


def test_tenant_service_migration_is_consistent_with_network_and_live_contract():
    rules={v['message']:v['expression'] for p in RENDER['policies']() if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}
    assert "p.port == 8080 && p.targetPort == 8080" in rules['tenant-service-port-contract']
    config={'project_id':'11111111-1111-4111-8111-111111111111','probe_image':'example.invalid/probe@sha256:'+'a'*64}
    cases=LIVE['cases'](config)
    service=next(item for name,item,allowed in cases if name=='clusterip' and allowed)
    assert service['spec']['ports'][0]['port']==service['spec']['ports'][0]['targetPort']==8080
    assert next(allowed for name,item,allowed in cases if name=='legacy-service-port') is False
    source=(ROOT/'scripts/verify-tenant-acceptance.py').read_text()
    assert "service['spec']['clusterIP'],8080,True" in source
    baseline=RENDER['render']({'project_id':config['project_id'],'cluster_networks':{'pods':['10.240.0.0/16'],'services':['10.96.0.0/16']},'ingress':[{'namespace':'ingress-system','labels':{'app':'ingress'}}],'monitoring':[{'namespace':'monitoring','labels':{'app':'prometheus'}}]})
    allowed=next(item['spec'] for item in baseline if item['kind']=='NetworkPolicy' and item['metadata']['name']=='tenant-required-traffic')
    assert all(port['port']==8080 for rule in allowed['ingress'] for port in rule['ports'])
    assert allowed['egress'][1]['ports']==[{'protocol':'TCP','port':8080}]
