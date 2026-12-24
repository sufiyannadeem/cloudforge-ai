"""Branch/invariant tests and explicit native omission vectors; no live calls implicitly."""
import copy,json,runpy,sys
from pathlib import Path
from types import SimpleNamespace
import pytest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
RENDER=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
EXPECTED=runpy.run_path(str(ROOT/'tests/test_tenant_expected_denials.py'))


def omission_vectors(config,live_service):
    cases={name:item for name,item,_ in LIVE['cases'](config)}
    deployment=copy.deepcopy(cases['deployment-positive']);pod=deployment['spec']['template']['spec'];container=pod['containers'][0]
    pod.update(hostNetwork=False,hostPID=False,hostIPC=False,initContainers=[],ephemeralContainers=[])
    pod['securityContext'].update(appArmorProfile={'type':'RuntimeDefault'},supplementalGroups=[])
    container['securityContext'].update(procMount='Default',appArmorProfile={'type':'RuntimeDefault'})
    container['securityContext']['capabilities']['add']=[]
    container.update(env=[],ports=[],volumeDevices=[])
    container['volumeMounts'][0]['mountPropagation']='None'
    deployment['spec']['template']['metadata']['annotations']={'review.cloudforge.ai/omission':'positive'}
    result=[]
    def add(name,base,change,message=None,policy='cloudforge-tenant-workloads',operation='create'):
        item=copy.deepcopy(base);change(item);result.append((name,item,message,policy,operation))
    for field in ['hostNetwork','hostPID','hostIPC','initContainers','ephemeralContainers']:
        add('omit-'+field,deployment,lambda o,f=field:o['spec']['template']['spec'].pop(f))
    for field in ['appArmorProfile','supplementalGroups']:
        add('omit-pod-'+field,deployment,lambda o,f=field:o['spec']['template']['spec']['securityContext'].pop(f))
    for field in ['privileged','procMount','appArmorProfile']:
        add('omit-container-'+field,deployment,lambda o,f=field:o['spec']['template']['spec']['containers'][0]['securityContext'].pop(f))
    add('omit-added-capabilities',deployment,lambda o:o['spec']['template']['spec']['containers'][0]['securityContext']['capabilities'].pop('add'))
    for field in ['env','ports','volumeDevices']:
        add('omit-container-'+field,deployment,lambda o,f=field:o['spec']['template']['spec']['containers'][0].pop(f))
    add('omit-mount-propagation',deployment,lambda o:o['spec']['template']['spec']['containers'][0]['volumeMounts'][0].pop('mountPropagation'))
    add('omit-template-annotations',deployment,lambda o:o['spec']['template']['metadata'].pop('annotations'))
    def omit_volume_and_mounts(obj):
        spec=obj['spec']['template']['spec']
        spec.pop('volumes')
        for container in spec['containers']+spec.get('initContainers',[]):
            container.pop('volumeMounts',None)
    # PodTemplate metadata is optional in the existing pinned Rollout CRD. Native
    # Deployment selectors require matching template labels, so use this same-policy
    # workload to test genuinely absent metadata without an API selector failure.
    missing_metadata=copy.deepcopy(deployment)
    missing_metadata['apiVersion']='argoproj.io/v1alpha1';missing_metadata['kind']='Rollout'
    missing_metadata['spec']['strategy']=copy.deepcopy(cases['rollout-positive']['spec']['strategy'])
    missing_metadata['spec']['template'].pop('metadata')
    for name,change,message in [
        ('missing-required-volume',omit_volume_and_mounts,EXPECTED['OVERLAPPING_EXPECTATIONS'][('cloudforge-tenant-workloads','missing-required-volume')]),
        ('missing-required-mount',lambda o:o['spec']['template']['spec']['containers'][0].pop('volumeMounts'),'tenant-only-tmp-mount'),
        ('missing-pod-security-context',lambda o:o['spec']['template']['spec'].pop('securityContext'),'tenant-pod-security'),
        ('missing-container-security-context',lambda o:o['spec']['template']['spec']['containers'][0].pop('securityContext'),'tenant-container-security'),
        ('malformed-dropped-capabilities',lambda o:o['spec']['template']['spec']['containers'][0]['securityContext']['capabilities'].update(drop=[]),'tenant-container-security'),
        ('wrong-container-apparmor',lambda o:o['spec']['template']['spec']['containers'][0]['securityContext']['appArmorProfile'].update(type='Unconfined'),'tenant-container-security'),
        ('wrong-pod-apparmor',lambda o:o['spec']['template']['spec']['securityContext']['appArmorProfile'].update(type='Unconfined'),'tenant-no-sysctls-or-extra-groups'),
    ]:add(name,deployment,change,message)
    # Keep its original index/name: only its schema-valid workload body changes.
    result.insert(next(i for i,x in enumerate(result) if x[0]=='malformed-dropped-capabilities'),('missing-template-metadata',missing_metadata,'tenant-project-binding','cloudforge-tenant-workloads','create'))
    service=copy.deepcopy(cases['clusterip']);service['spec']['externalIPs']=[];service['spec']['ports'][0]['nodePort']=0
    for field in ['type','externalIPs']:
        add('omit-service-'+field,service,lambda o,f=field:o['spec'].pop(f),policy='cloudforge-tenant-services')
    for field in ['targetPort','protocol','nodePort']:
        add('omit-service-'+field,service,lambda o,f=field:o['spec']['ports'][0].pop(f),policy='cloudforge-tenant-services')
    add('missing-service-selector',service,lambda o:o['spec'].pop('selector'),EXPECTED['OVERLAPPING_EXPECTATIONS'][('cloudforge-tenant-services','missing-service-selector')],'cloudforge-tenant-services')
    add('missing-service-identity-labels',service,lambda o:o['metadata'].pop('labels'),EXPECTED['OVERLAPPING_EXPECTATIONS'][('cloudforge-tenant-services','missing-service-identity-labels')],'cloudforge-tenant-services')
    add('update-without-controller-hash',live_service,lambda o:o['spec']['selector'].pop('rollouts-pod-template-hash',None),policy='cloudforge-tenant-services',operation='replace')
    add('update-adds-controller-hash',live_service,lambda o:o['spec']['selector'].update({'rollouts-pod-template-hash':'unapproved-hash'}),'tenant-service-controller-hash','cloudforge-tenant-services','replace')
    return result


def verify_native_omissions(gate,config):
    namespace='cf-'+config['project_id'];service=gate.read('service','app-'+config['project_id'][:8],namespace)
    for name,item,message,policy,operation in omission_vectors(config,service):
        record={'phase':'cel-omission-regression','case':name,'namespace':namespace,'status':'FAIL','expected':'allow' if message is None else sorted(EXPECTED['expected_messages'](name,policy,message))}
        gate.diagnostics.append(record)
        response=gate.kubectl([operation,'--dry-run=server','-f','-','-o','json'],item,ok=False)
        if message is None:
            if response.returncode:raise ValueError('Valid optional omission rejected: '+name)
            value=json.loads(response.stdout)
            if value.get('kind')!=item['kind'] or value.get('metadata',{}).get('name')!=item['metadata']['name'] or value['metadata'].get('namespace')!=namespace:raise ValueError('Omission positive readback mismatch')
        else:
            allowed=EXPECTED['expected_messages'](name,policy,message)
            record['expectation_kind']='multi-rule' if len(allowed)>1 else 'single-rule'
            record['matched_message']=EXPECTED['require_expected_denial'](gate,response,name,policy,message)
        record['status']='PASS'


def rules():return {v['message']:v['expression'] for p in RENDER['policies']() if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}


def test_mandatory_volume_and_mount_presence_were_already_required():
    baseline=runpy.run_path(str(ROOT/'tests/test_tenant_cel_safety.py'))['baseline_434e4b43']()
    old={v['message']:v['expression'] for p in baseline['policies'] if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}
    current=rules()
    assert old!=current
    for key,fragment in [('tenant-only-bounded-tmp-volume','has(variables.p.volumes) && size(variables.p.volumes) == 1'),('tenant-only-tmp-mount','has(c.volumeMounts) && size(c.volumeMounts) == 1')]:
        assert fragment in old[key] and fragment in current[key]
    assert '!has(variables.p.volumes) ||' not in current['tenant-only-bounded-tmp-volume']
    assert '!has(c.volumeMounts) ||' not in current['tenant-only-tmp-mount']


def test_optional_branches_are_not_promoted_to_global_requirements():
    values=rules()
    for message,prefix in [('tenant-container-security',"!has(c.securityContext.appArmorProfile) || (has(c.securityContext.appArmorProfile.type) &&"),('tenant-no-sysctls-or-extra-groups',"!has(variables.p.securityContext.appArmorProfile) || (has(variables.p.securityContext.appArmorProfile.type) &&")]:assert prefix in values[message]
    assert values['tenant-service-selector-immutable'].startswith('oldObject == null || (has(object.spec.selector)')
    assert values['tenant-service-controller-hash'].startswith('oldObject == null || (has(object.spec.selector)')
    for key in ['tenant-internal-service-only','tenant-service-port-contract']:
        assert 'has(object.spec.type)' not in values[key] and 'has(p.targetPort)' not in values[key] and 'has(p.protocol)' not in values[key]
    for policy in RENDER['policies']():
        if policy['kind']=='ValidatingAdmissionPolicy' and 'variables' in policy['spec']:
            var={v['name']:v['expression'] for v in policy['spec']['variables']}
            for name in ['a','labels']:assert '? ' in var[name] and ': {}' in var[name]
            assert all(not v['expression'].startswith('has(object.spec.template.metadata) &&') for v in policy['spec']['validations'])


def error(policy='cloudforge-tenant-namespaces',binding=None,message='tenant-restricted-namespace'):
    return 'Error from server (Forbidden): ValidatingAdmissionPolicy \"'+policy+'\" with binding \"'+(binding or policy)+'\" denied request: '+message


@pytest.mark.parametrize('policy,binding,message',[
 ('cloudforge-tenant-namespaces','unknown-binding','tenant-restricted-namespace'),
 ('cloudforge-tenant-namespaces','cloudforge-tenant-services','tenant-restricted-namespace'),
 ('cloudforge-tenant-namespaces','cloudforge-tenant-namespaces','tenant-service-identity'),
 ('cloudforge-tenant-services','cloudforge-tenant-namespaces','tenant-service-identity'),
])
def test_policy_binding_message_associations_are_exact(policy,binding,message):
    with pytest.raises(ValueError):LIVE['LiveGate']('unit').admission_denial(SimpleNamespace(returncode=1,stderr=error(policy,binding,message)))


@pytest.mark.parametrize('layout',[
 'Error from server (Forbidden): quota rejected\nWarning: {claim}',
 'Error from server (Forbidden): quota rejected\n  Warning: {claim}\n  {claim}',
 'Warning: {claim}\nError from server (Forbidden): quota rejected',
])
def test_warnings_before_after_or_continuing_actual_error_are_not_evidence(layout):
    claim=error().split(': ',1)[1]
    with pytest.raises(ValueError):LIVE['LiveGate']('unit').admission_denial(SimpleNamespace(returncode=1,stderr=layout.format(claim=claim)))


def test_valid_association_and_error_after_warning_work():
    gate=LIVE['LiveGate']('unit');claim=error()
    gate.admission_denial(SimpleNamespace(returncode=1,stderr=claim),'tenant-restricted-namespace','cloudforge-tenant-namespaces')
    gate.admission_denial(SimpleNamespace(returncode=1,stderr='Warning: irrelevant\n'+claim),'tenant-restricted-namespace','cloudforge-tenant-namespaces')
    for rc in [0,2,130,-9]:
        with pytest.raises(ValueError):gate.admission_denial(SimpleNamespace(returncode=rc,stderr=claim))


def test_parser_preserves_only_genuine_restricted_psa_fallback():
    gate=LIVE['LiveGate']('unit')
    good='Error from server (Forbidden): pods \"test\" is forbidden: violates PodSecurity \"restricted:v1.35\": privileged'
    gate.admission_denial(SimpleNamespace(returncode=1,stderr=good))
    for bad in ['Error from server (Forbidden): arbitrary violates PodSecurity text', 'Error from server (Forbidden): quota failed\nWarning: '+good]:
        with pytest.raises(ValueError):gate.admission_denial(SimpleNamespace(returncode=1,stderr=bad))


def test_native_vector_inventory_has_positive_omissions_and_negative_malformed_fields():
    config={'project_id':'11111111-1111-4111-8111-111111111111','probe_image':'example.invalid/probe@sha256:'+'a'*64,'rollouts':True,'environment':'integration'}
    fixture=next(item for name,item,_ in LIVE['cases'](config) if name=='clusterip')
    before=copy.deepcopy(fixture);vectors=omission_vectors(config,fixture)
    assert fixture==before and len({x[0] for x in vectors})==len(vectors)
    allow={name for name,_,message,_,_ in vectors if message is None};deny={name for name,_,message,_,_ in vectors if message is not None}
    assert {'omit-template-annotations','omit-container-privileged','omit-service-type','omit-service-targetPort','omit-service-protocol','update-without-controller-hash'}<=allow
    assert {'missing-required-volume','missing-required-mount','missing-template-metadata','missing-container-security-context','update-adds-controller-hash'}<=deny
    assert len(allow)==22 and len(deny)==11
