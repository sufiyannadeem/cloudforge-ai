"""Static/security-fixture regressions. Never claims CEL/CNI enforcement."""
import copy
import json
import os
from pathlib import Path
import runpy
import subprocess
import yaml
import pytest

ROOT=Path(__file__).resolve().parents[1]
RENDER=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
PROJECT='11111111-1111-4111-8111-111111111111'


def config():
    return {'project_id':PROJECT,'rollouts':True,'cluster_networks':{'pods':['10.240.0.0/16'],'services':['10.96.0.0/16']},
            'probe_image':'example.invalid/probe@sha256:'+'a'*64,
            'ingress':[{'namespace':'ingress-system','labels':{'app':'reviewed-ingress'}}],
            'monitoring':[{'namespace':'monitoring','labels':{'app':'prometheus'}}],
            'egress':[{'peer':{'cidr':'10.2.3.4/32'},'port':443}]}


def test_rendered_namespace_isolation_and_minimal_rbac():
    docs=RENDER['render'](config());by_kind={}
    for item in docs:by_kind.setdefault(item['kind'],[]).append(item)
    ns=by_kind['Namespace'][0]
    assert ns['metadata']['name']=='cf-'+PROJECT
    assert all(ns['metadata']['labels']['pod-security.kubernetes.io/'+mode]=='restricted' for mode in ['enforce','audit','warn'])
    assert all(not x['automountServiceAccountToken'] for x in by_kind['ServiceAccount'])
    quota=by_kind['ResourceQuota'][0]['spec']['hard']
    assert quota['services.nodeports']==quota['services.loadbalancers']=='0'
    assert 'requests.ephemeral-storage' in quota
    roles=by_kind['Role']
    for role in roles:
        for rule in role['rules']:
            assert not set(rule['verbs']) & {'*','delete','update','escalate','bind','impersonate'}
            assert not set(rule['resources']) & {'*','secrets','pods/exec','networkpolicies','serviceaccounts'}
    service_rule=next(r for role in roles for r in role['rules'] if r['resources']==['services'])
    assert service_rule['verbs']==['get']
    assert next(r for role in roles for r in role['rules'] if r['resources']==['rollouts/status'])['verbs']==['patch']
    assert yaml.safe_load((ROOT/'deploy/kubernetes/trivy-rbac-exceptions.yaml').read_text())['misconfigurations']==[]


def test_admission_is_fail_closed_and_cannot_be_disabled_by_labels():
    docs=RENDER['policies']()
    policies=[x for x in docs if x['kind']=='ValidatingAdmissionPolicy']
    assert len(policies)==5
    for p in policies:
        assert p['spec']['failurePolicy']=='Fail'
        assert 'namespaceSelector' not in p['spec']['matchConstraints']
        assert 'objectSelector' not in p['spec']['matchConstraints']
        assert 'cf-' in p['spec']['matchConditions'][0]['expression']
    assert all(x['spec']['validationActions']==['Deny'] for x in docs if x['kind']=='ValidatingAdmissionPolicyBinding')
    checks={v['message']:v['expression'] for p in policies for v in p['spec']['validations']}
    for message in ['tenant-approved-service-account','tenant-no-host-access','tenant-container-security','tenant-only-bounded-tmp-volume','tenant-project-binding','tenant-internal-service-only','tenant-service-project-selector','tenant-restricted-namespace']:
        assert message in checks
    assert "readOnlyRootFilesystem == true" in checks['tenant-container-security']
    assert 'hostPath' not in checks['tenant-only-bounded-tmp-volume'] # closed single emptyDir allowlist
    assert 'emptyDir' in checks['tenant-only-bounded-tmp-volume']
    assert 'cloudforge.ai/project-id' in checks['tenant-service-project-selector']


@pytest.mark.parametrize('peer',[{'cidr':'0.0.0.0/0'},{'cidr':'10.0.0.0/8'},{'cidr':'169.254.169.254/32'},{'cidr':'fd00:ec2::254/128'},{'cidr':'10.240.1.2/32'},{'cidr':'10.96.0.1/32'},{'namespace':'cloudforge','labels':{'app':'postgres'}},{'namespace':'cf-foreign','labels':{'app':'app'}},{'namespace':'cloudforge','labels':{}}])
def test_reject_broad_metadata_cross_tenant_and_empty_peer(peer):
    value=config();value['egress']=[{'peer':peer,'port':443}]
    with pytest.raises(ValueError):RENDER['render'](value)


@pytest.mark.parametrize('field,value',[('project_id','../escape'),('project_id','00000000-0000-0000-0000-000000000000'),('ingress',[]),('monitoring',[]),('rollouts','true')])
def test_missing_or_unsafe_project_boundaries_fail(field,value):
    c=config();c[field]=value
    with pytest.raises((ValueError,KeyError,TypeError)):RENDER['render'](c)


def test_default_deny_and_dns_do_not_allow_other_namespaces():
    docs=RENDER['render'](config());policies=[x for x in docs if x['kind']=='NetworkPolicy']
    deny=next(x for x in policies if x['metadata']['name']=='tenant-default-deny')
    assert deny['spec']=={'podSelector':{},'policyTypes':['Ingress','Egress']}
    allow=next(x for x in policies if x['metadata']['name']=='tenant-required-traffic')['spec']
    dns=allow['egress'][0]
    assert dns['to'][0]['namespaceSelector']['matchLabels']['kubernetes.io/metadata.name']=='kube-system'
    assert {p['protocol'] for p in dns['ports']}=={'TCP','UDP'}
    for policy in policies:
        assert 'namespaceSelector: {}' not in yaml.safe_dump(policy)


def test_live_cases_include_positive_and_adversarial_workloads_and_services():
    cases=LIVE['cases'](config());names={name for name,_,_ in cases}
    assert {'root','privileged','escalation','host-path','host-network','host-pid','host-ipc','foreign-account','token','secret-env','foreign-project','unbounded-volume','writable-root','NodePort','LoadBalancer','ExternalName','external-ip','foreign-service-selector','rollout-positive','rollout-writable-root'}<=names
    for name,item,allowed in cases:
        assert item['metadata']['namespace']=='cf-'+PROJECT
        if allowed and item['kind']=='Pod':
            assert item['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem'] is True
    disabled=config();disabled['rollouts']=False
    assert not any(item['kind']=='Rollout' for _,item,_ in LIVE['cases'](disabled))


def test_live_gate_requires_explicit_context_and_does_not_run_by_default():
    r=subprocess.run(['python3',str(ROOT/'scripts/verify-tenant-acceptance.py'),str(ROOT/'deploy/kubernetes/tenant-isolation/inputs.example.json')],capture_output=True,text=True,timeout=5)
    assert r.returncode!=0 and 'BLOCKED' in r.stderr


def test_dryrun_does_not_treat_api_errors_as_admission_denials():
    gate=LIVE['LiveGate']('not-used')
    for code,message in [(0,''),(1,'not found'),(1,'connection refused')]:
        gate.kubectl=lambda *a,**k:type('Response',(),{'returncode':code,'stderr':message,'stdout':''})()
        with pytest.raises(ValueError):gate.dryrun({},False)
    gate.kubectl=lambda *a,**k:type('Response',(),{'returncode':1,'stderr':"Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-services' with binding 'cloudforge-tenant-services' denied request: tenant-internal-service-only"})()
    gate.dryrun({},False)


def test_actual_generated_all_strategy_manifests(tmp_path):
    import shutil
    go = shutil.which('go')
    assert go, 'Go toolchain is required for tenant isolation verification'
    env=dict(os.environ,GOTOOLCHAIN='go1.26.11',CLOUDFORGE_TENANT_RENDER_DIR=str(tmp_path))
    subprocess.run([str(go),'-C',str(ROOT/'services/deployment-service'),'test','./internal/executor','-run','^TestTenantSecurityAllStrategies$','-count=1'],env=env,check=True,capture_output=True,timeout=60)
    for name in ['rolling','canary','blue-green']:
        docs=list(yaml.safe_load_all((tmp_path/(name+'.yaml')).read_text()))
        assert len(docs)==1
        assert all(d['kind']!='Service' for d in docs)
        workload=docs[0];spec=workload['spec']['template']['spec']
        assert spec['serviceAccountName']=='cloudforge-tenant' and spec['automountServiceAccountToken'] is False
        assert spec['securityContext']['runAsUser']==10001
        assert spec['volumes']==[{'name':'tmp','emptyDir':{'medium':'Memory','sizeLimit':'64Mi'}}]
        container=spec['containers'][0]
        assert container['securityContext']['readOnlyRootFilesystem'] is True
        assert container['securityContext']['capabilities']=={'drop':['ALL']}
        assert container['resources']['limits']['ephemeral-storage']=='128Mi'
        for item in docs[1:]:
            assert item['spec']['ports']==[{'name':'http','port':8080,'targetPort':8080,'protocol':'TCP'}]
            assert item['spec']['selector']['cloudforge.ai/project-id']==PROJECT
            assert item['metadata']['labels']['cloudforge.ai/project-id']==PROJECT
            assert item['metadata']['labels']['app.kubernetes.io/name']==item['spec']['selector']['app.kubernetes.io/name']

@pytest.mark.parametrize('code,message',[(0,''),(1,'Connection refused'),(1,'python3 missing')])
def test_network_denial_requires_timeout_not_dead_target(code,message):
    gate=LIVE['LiveGate']('unused')
    gate.kubectl=lambda *a,**k:type('Response',(),{'returncode':code,'stderr':message,'stdout':''})()
    with pytest.raises(ValueError):gate.tcp({'namespace':'fixture','pod':'fixture'},'10.0.0.1',8080,False)


def test_live_check_is_mandatory_final_acceptance_and_native_schemas_include_tenant():
    checklist=(ROOT/'deploy/RELEASE_CHECKLIST.md').read_text()
    assert 'Mandatory tenant acceptance' in checklist and 'scripts/verify-tenant-acceptance.py' in checklist
    source=(ROOT/'scripts/verify-consolidated-release.py').read_text()
    assert 'tenant_yaml' in source and 'tests/fixtures/tenant-isolation-inputs.json' in source
