"""Offline reference/shape checks, not a substitute for native Kubernetes admission."""
import copy,ipaddress,json,re,runpy,sys
from pathlib import Path
from types import SimpleNamespace
import pytest
from jsonschema import Draft7Validator
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
VECTORS=runpy.run_path(str(ROOT/'tests/test_tenant_cel_equivalence.py'))
EXPECTED=runpy.run_path(str(ROOT/'tests/test_tenant_expected_denials.py'))
DNS=re.compile(r'[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?\Z')
RETAINED_117_STDERR='The Deployment "cloudforge-admission-fixture" is invalid: spec.template.spec.containers[0].volumeMounts[0].name: Not found: "tmp"\n'


def schema_consistency(item,rollout_schema=None):
    """Check every generated kind and relationship. Do not default/mutate requests."""
    issues=[];kind=item.get('kind');metadata=item.get('metadata',{});spec=item.get('spec',{})
    versions={'Namespace':'v1','Pod':'v1','Service':'v1','Deployment':'apps/v1','ReplicaSet':'apps/v1','Rollout':'argoproj.io/v1alpha1'}
    if kind not in versions or item.get('apiVersion')!=versions.get(kind):issues.append('unsupported/mismatched kind/version')
    for key in ['name']+([] if kind=='Namespace' else ['namespace']):
        value=metadata.get(key)
        if not isinstance(value,str) or not DNS.fullmatch(value) or len(value)>253:issues.append('invalid metadata '+key)
    if 'labels' in metadata and (not isinstance(metadata['labels'],dict) or not all(isinstance(k,str) and isinstance(v,str) for k,v in metadata['labels'].items())):issues.append('invalid metadata label types')
    pod=None
    if kind=='Pod':pod=spec
    if kind in ['Deployment','ReplicaSet','Rollout']:
        template=spec.get('template',{});pod=template.get('spec',{})
        if kind in ['Deployment','ReplicaSet']:
            selector=spec.get('selector',{}).get('matchLabels',{})
            labels=template.get('metadata',{}).get('labels',{})
            if not selector or not all(labels.get(k)==v for k,v in selector.items()):issues.append('controller selector does not match template labels')
        if kind=='Rollout':
            if rollout_schema is None:issues.append('pinned Rollout structural schema not provided')
            else:
                issues.extend('Rollout schema: '+error.message for error in Draft7Validator(rollout_schema).iter_errors(item))
    if pod is not None:
        containers=pod.get('containers',[])
        if not isinstance(containers,list) or not containers:issues.append('missing containers');containers=[]
        all_containers=containers+pod.get('initContainers',[])+pod.get('ephemeralContainers',[])
        names=[x.get('name') for x in all_containers]
        if len(names)!=len(set(names)) or any(not isinstance(n,str) or not DNS.fullmatch(n) for n in names):issues.append('invalid/duplicate container names')
        volumes=pod.get('volumes',[]);volume_names=[v.get('name') for v in volumes]
        if len(volume_names)!=len(set(volume_names)):issues.append('duplicate volume names')
        for volume in volumes:
            if len([k for k in volume if k!='name'])!=1:issues.append('volume must have one source')
        for container in all_containers:
            mounts=container.get('volumeMounts',[])
            paths=[m.get('mountPath') for m in mounts]
            if len(paths)!=len(set(paths)):issues.append('duplicate mount paths')
            for mount in mounts:
                if mount.get('name') not in volume_names:issues.append('dangling volumeMount: '+str(mount.get('name')))
                if not isinstance(mount.get('mountPath'),str) or not mount['mountPath'].startswith('/'):issues.append('invalid mountPath')
            resources=container.get('resources',{})
            for key,request in resources.get('requests',{}).items():
                if key in resources.get('limits',{}) and LIVE['quantity'](request)>LIVE['quantity'](resources['limits'][key]):issues.append('request exceeds limit')
            context=container.get('securityContext',{})
            for field in ['runAsNonRoot','privileged','allowPrivilegeEscalation','readOnlyRootFilesystem']:
                if field in context and not isinstance(context[field],bool):issues.append('invalid security flag type')
            for field in ['runAsUser','runAsGroup']:
                if field in context and (not isinstance(context[field],int) or context[field]<0):issues.append('invalid security identity type/range')
            for field,allowed in [('appArmorProfile',{'RuntimeDefault','Localhost','Unconfined'}),('seccompProfile',{'RuntimeDefault','Localhost','Unconfined'})]:
                if field in context and context[field].get('type') not in allowed:issues.append('invalid security profile type')
        if kind in ['Deployment','ReplicaSet'] and pod.get('ephemeralContainers'):issues.append('controller template ephemeral containers forbidden')
    if kind=='Service':
        service_type=spec.get('type','ClusterIP')
        if service_type not in {'ClusterIP','NodePort','LoadBalancer','ExternalName'}:issues.append('invalid Service type')
        if service_type=='ExternalName' and (not isinstance(spec.get('externalName'),str) or not DNS.fullmatch(spec['externalName'])):issues.append('invalid externalName')
        for address in spec.get('externalIPs',[]):
            try:ipaddress.ip_address(address)
            except ValueError:issues.append('invalid externalIP')
        for port in spec.get('ports',[]):
            if not isinstance(port.get('port'),int) or not 1<=port['port']<=65535:issues.append('invalid Service port')
            target=port.get('targetPort',port.get('port'))
            if isinstance(target,int) and not 1<=target<=65535:issues.append('invalid targetPort')
            if port.get('protocol','TCP') not in {'TCP','UDP','SCTP'}:issues.append('invalid Service protocol')
            if service_type=='ClusterIP' and port.get('nodePort',0)!=0:issues.append('ClusterIP has allocated nodePort')
    return issues


def fixtures():
    config={'project_id':'11111111-1111-4111-8111-111111111111','probe_image':'example.invalid/probe@sha256:'+'a'*64,'rollouts':True,'environment':'integration'}
    service=next(x for n,x,_ in LIVE['cases'](config) if n=='clusterip')
    return {n:(x,m,p,op) for n,x,m,p,op in VECTORS['omission_vectors'](config,service)}


def test_missing_volume_has_no_dangling_mount_and_requires_only_audited_volume_or_mount_denial():
    item,message,policy,operation=fixtures()['missing-required-volume']
    pod=item['spec']['template']['spec']
    assert 'volumes' not in pod and all('volumeMounts' not in c for c in pod['containers'])
    assert schema_consistency(item)==[]
    assert EXPECTED['expected_messages']('missing-required-volume',policy,message)==frozenset({'tenant-only-bounded-tmp-volume','tenant-only-tmp-mount'})
    for semantic in message:
        text="Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-workloads' with binding 'cloudforge-tenant-workloads' denied request: "+semantic
        assert EXPECTED['require_expected_denial'](LIVE['LiveGate']('unit'),SimpleNamespace(returncode=1,stderr=text),'missing-required-volume',policy,message)==semantic


def test_metadata_negative_preserves_actual_absence_and_same_workload_policy():
    item,message,policy,operation=fixtures()['missing-template-metadata']
    assert item['kind']=='Rollout' and item['apiVersion']=='argoproj.io/v1alpha1'
    assert 'metadata' not in item['spec']['template']
    assert message=='tenant-project-binding' and policy=='cloudforge-tenant-workloads' and operation=='create'
    assert item['spec']['strategy']=={'canary':{'steps':[{'setWeight':20},{'pause':{}}]}}


def test_checker_catches_original_dangling_mount_and_deployment_selector_defects():
    volume,_,_,_=fixtures()['missing-required-volume'];volume=copy.deepcopy(volume)
    volume['spec']['template']['spec']['containers'][0]['volumeMounts']=[{'name':'tmp','mountPath':'/tmp'}]
    assert 'dangling volumeMount: tmp' in schema_consistency(volume)
    metadata,_,_,_=fixtures()['missing-template-metadata'];metadata=copy.deepcopy(metadata)
    metadata['kind']='Deployment';metadata['apiVersion']='apps/v1';metadata['spec'].pop('strategy')
    assert 'controller selector does not match template labels' in schema_consistency(metadata)


def test_original_volume_schema_error_and_unrelated_or_wrong_association_never_pass():
    _,message,policy,_=fixtures()['missing-required-volume'];gate=LIVE['LiveGate']('unit')
    errors=[
      RETAINED_117_STDERR,
      "Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-workloads' with binding 'unknown' denied request: tenant-only-bounded-tmp-volume",
      "Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-services' with binding 'cloudforge-tenant-services' denied request: tenant-only-tmp-mount",
      "Error from server (Forbidden): ValidatingAdmissionPolicy 'cloudforge-tenant-workloads' with binding 'cloudforge-tenant-workloads' denied request: tenant-container-security",
      "Error from server (Forbidden): expression 'tenant-only-bounded-tmp-volume' resulted in error: no such key: volumes",
    ]
    for text in errors:
        with pytest.raises(ValueError):EXPECTED['require_expected_denial'](gate,SimpleNamespace(returncode=1,stderr=text),'missing-required-volume',policy,message)


def test_defaulting_positives_and_original_fixture_count_remain_intact():
    vectors=fixtures()
    for name in ['omit-service-type','omit-service-targetPort','omit-service-protocol','omit-service-nodePort']:
        assert vectors[name][1] is None and schema_consistency(vectors[name][0])==[]
    assert len(vectors)==33
