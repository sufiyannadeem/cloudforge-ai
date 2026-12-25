"""Static/classifier regressions plus explicit native server tests for owner execution.

Python checks never establish Kubernetes CEL enforcement. No live test runs implicitly.
"""
import ast,copy,hashlib,json,runpy,subprocess,sys,tempfile
from pathlib import Path
from types import SimpleNamespace
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
RENDER=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))
LIVE=runpy.run_path(str(ROOT/'scripts/verify-tenant-acceptance.py'))
EXPECTED=runpy.run_path(str(ROOT/'tests/test_tenant_expected_denials.py'))

BASELINE_REVISION='434e4b437e448befa5d9d3f5ba76881c8e60a253'
BASELINE_FIXTURE=ROOT/'tests/fixtures/tenant-isolation-baseline-434e4b43.json'
BASELINE_FIXTURE_SHA256='ff94acce517cc326e8f27f7658c00fad5eb75aae1ba1a671008f7405dd348ff7'
BASELINE_RENDER_SHA256='c78493a6902727687fd498e94146b586cc91205ec0591b5b356da7481705955f'
BASELINE_VERIFY_SHA256='6c8830b59175a26c326f2375e7f308a713963e43a978b56805e99decd17ff99c'
BASELINE_CASES_AST_SHA256='5ada52d451881ba2ba5e389f1d01eb6250ad316a5a1a22e7584f24cd7bee11ff'


def baseline_434e4b43():
    raw=BASELINE_FIXTURE.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==BASELINE_FIXTURE_SHA256
    data=json.loads(raw.decode('utf-8'))
    assert data['base_revision']==BASELINE_REVISION
    assert data['render_sha256']==BASELINE_RENDER_SHA256
    assert data['verify_sha256']==BASELINE_VERIFY_SHA256
    assert data['cases_ast_sha256']==BASELINE_CASES_AST_SHA256
    has_git=subprocess.run(['git','-C',str(ROOT),'cat-file','-e',BASELINE_REVISION+'^{commit}'],capture_output=True,check=False)
    if has_git.returncode==0:
        render_bytes=subprocess.check_output(['git','-C',str(ROOT),'show',BASELINE_REVISION+':scripts/render-tenant-isolation.py'])
        verify_bytes=subprocess.check_output(['git','-C',str(ROOT),'show',BASELINE_REVISION+':scripts/verify-tenant-acceptance.py'])
        secure_bytes=subprocess.check_output(['git','-C',str(ROOT),'show',BASELINE_REVISION+':scripts/secure_paths.py'])
        assert hashlib.sha256(render_bytes).hexdigest()==BASELINE_RENDER_SHA256
        assert hashlib.sha256(verify_bytes).hexdigest()==BASELINE_VERIFY_SHA256
        with tempfile.TemporaryDirectory() as td:
            td_p=Path(td)
            (td_p/'secure_paths.py').write_bytes(secure_bytes)
            (td_p/'render-tenant-isolation.py').write_bytes(render_bytes)
            sys.path.insert(0,str(td_p))
            try:
                git_policies=runpy.run_path(str(td_p/'render-tenant-isolation.py'))['policies']()
            finally:
                sys.path.remove(str(td_p))
        assert git_policies==data['policies']
        cases_fn=next(n for n in ast.parse(verify_bytes.decode('utf-8')).body if isinstance(n,ast.FunctionDef) and n.name=='cases')
        assert hashlib.sha256(ast.dump(cases_fn).encode('utf-8')).hexdigest()==BASELINE_CASES_AST_SHA256
    return data


def namespace_regressions(base):
    result=[('valid-namespace',copy.deepcopy(base),None)]
    def add(name,change,message):
        item=copy.deepcopy(base);change(item['metadata']);result.append((name,item,message))
    add('absent-labels',lambda m:m.pop('labels'),EXPECTED['OVERLAPPING_EXPECTATIONS'][('cloudforge-tenant-namespaces','absent-labels')])
    for mode in ['enforce','audit','warn']:
        key='pod-security.kubernetes.io/'+mode
        add('missing-'+mode,lambda m,k=key:m['labels'].pop(k),'tenant-restricted-namespace')
        add('missing-'+mode+'-version',lambda m,k=key+'-version':m['labels'].pop(k),'tenant-restricted-namespace')
        add('wrong-'+mode,lambda m,k=key:m['labels'].update({k:'baseline'}),'tenant-restricted-namespace')
        add('wrong-'+mode+'-version',lambda m,k=key+'-version':m['labels'].update({k:'v1.34'}),'tenant-restricted-namespace')
    for key in ['cloudforge.ai/tenant','cloudforge.ai/project-id']:
        add('missing-'+key.split('/')[-1],lambda m,k=key:m['labels'].pop(k),'tenant-namespace-binding')
    add('wrong-tenant',lambda m:m['labels'].update({'cloudforge.ai/tenant':'false'}),'tenant-namespace-binding')
    add('project-mismatch',lambda m:m['labels'].update({'cloudforge.ai/project-id':'22222222-2222-4222-8222-222222222222' if m['name']!='cf-22222222-2222-4222-8222-222222222222' else '11111111-1111-4111-8111-111111111111'}),'tenant-namespace-binding')
    return result


def verify_native_namespace_regressions(gate,base):
    for name,item,message in namespace_regressions(base):
        record={'phase':'namespace-cel-regression','case':name,'namespace':base['metadata']['name'],'status':'FAIL'}
        gate.diagnostics.append(record)
        response=gate.kubectl(['replace','--dry-run=server','-f','-','-o','json'],item,ok=False)
        if message is None:
            if response.returncode:raise ValueError('Valid namespace regression rejected')
            value=json.loads(response.stdout)
            if value.get('kind')!='Namespace' or value.get('metadata',{}).get('name')!=base['metadata']['name'] or value['metadata'].get('uid')!=base['metadata'].get('uid'):raise ValueError('Namespace regression positive readback mismatch')
        else:
            allowed=EXPECTED['expected_messages'](name,'cloudforge-tenant-namespaces',message)
            record['expected_messages']=sorted(allowed);record['expectation_kind']='multi-rule' if len(allowed)>1 else 'single-rule'
            record['matched_message']=EXPECTED['require_expected_denial'](gate,response,name,'cloudforge-tenant-namespaces',message)
        record['status']='PASS'


def valid_namespace():
    project='11111111-1111-4111-8111-111111111111'
    labels={'cloudforge.ai/tenant':'true','cloudforge.ai/project-id':project}
    for mode in ['enforce','audit','warn']:
        labels['pod-security.kubernetes.io/'+mode]='restricted'
        labels['pod-security.kubernetes.io/'+mode+'-version']='v1.35'
    return {'apiVersion':'v1','kind':'Namespace','metadata':{'name':'cf-'+project,'labels':labels}}


@pytest.mark.parametrize('index',range(18))
def test_namespace_regression_vectors_cover_required_inputs_without_mutating_baseline(index):
    base=valid_namespace();before=copy.deepcopy(base);vectors=namespace_regressions(base)
    assert len(vectors)==18 and len({x[0] for x in vectors})==18 and base==before
    name,item,message=vectors[index]
    assert item['metadata']['name']==base['metadata']['name']
    assert (message is None)==(index==0)
    assert item==base if index==0 else item!=base


def test_presence_guards_preserve_existing_constraints_and_all_five_policies():
    original=baseline_434e4b43()['policies']
    revised=RENDER['policies']()
    assert original!=revised
    assert [p['metadata']['name'] for p in original]==[p['metadata']['name'] for p in revised]
    count=0
    for old,new in zip(original,revised):
        if old['kind']=='ValidatingAdmissionPolicyBinding':assert old==new;continue
        count+=1
        assert new['spec']['failurePolicy']=='Fail'
        for key in ['matchConstraints','matchConditions']:
            assert old['spec'].get(key)==new['spec'].get(key)
        before={v['name']:v['expression'] for v in old['spec'].get('variables',[])}
        after={v['name']:v['expression'] for v in new['spec'].get('variables',[])}
        assert set(before)==set(after)
        for name in ['p','c']:
            if name in before:assert before[name]==after[name]
        assert [v['message'] for v in old['spec']['validations']]==[v['message'] for v in new['spec']['validations']]
        # No threshold/value changes; native server probes establish semantic behavior.
        for value in ["'restricted'","'v1.35'","'ClusterIP'","'RuntimeDefault'","'64Mi'","'256Mi'","'1Gi'"]:
            for before_rule,after_rule in zip(old['spec']['validations'],new['spec']['validations']):
                if value in before_rule['expression']:assert value in after_rule['expression']
    assert count==5


def test_namespace_keys_guarded_before_value_access():
    rules={v['message']:v['expression'] for p in RENDER['policies']() if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}
    binding=rules['tenant-namespace-binding'];restricted=rules['tenant-restricted-namespace']
    for key in ['cloudforge.ai/tenant','cloudforge.ai/project-id']:
        assert binding.index("'"+key+"' in object.metadata.labels")<binding.index("object.metadata.labels['"+key+"']")
    assert "has(object.metadata.labels)" in restricted
    for suffix in ["('pod-security.kubernetes.io/' + mode)","('pod-security.kubernetes.io/' + mode + '-version')"]:
        assert suffix+' in object.metadata.labels' in restricted
    assert "== 'restricted'" in restricted and "== 'v1.35'" in restricted


def test_other_optional_field_guards_are_local_to_each_validation():
    rules={v['message']:v['expression'] for p in RENDER['policies']() if p['kind']=='ValidatingAdmissionPolicy' for v in p['spec']['validations']}
    for message,guard in [
        ('tenant-pod-security','has(variables.p.securityContext.seccompProfile.type)'),
        ('tenant-container-security','has(c.securityContext.capabilities.drop)'),
        ('tenant-maximum-container-resources',".all(k, k in c.resources.limits)"),
        ('tenant-service-identity',"'app.kubernetes.io/name' in object.metadata.labels"),
        ('tenant-service-selector-immutable',"'cloudforge.ai/project-id' in oldObject.spec.selector"),
        ('tenant-service-controller-hash','has(oldObject.spec.selector)'),
        ('tenant-service-port-contract','has(object.spec.ports)'),
    ]:assert guard in rules[message]


@pytest.mark.parametrize('error',["no such key: pod-security.kubernetes.io/enforce","no such field: securityContext","expression 'tenant-restricted-namespace' resulted in error: broken",'evaluation error','no matching overload','cost budget exceeded'])
def test_cel_errors_never_count_even_with_expected_message(error):
    response=SimpleNamespace(returncode=1,stderr="The namespaces \"cf-test\" is invalid: : ValidatingAdmissionPolicy 'cloudforge-tenant-namespaces' with binding 'cloudforge-tenant-namespaces' denied request: tenant-restricted-namespace, "+error)
    with pytest.raises(ValueError):LIVE['LiveGate']('unit').admission_denial(response,'tenant-restricted-namespace','cloudforge-tenant-namespaces')


def test_exact_policy_semantic_denial_is_required():
    text="The namespaces \"cf-test\" is invalid: : ValidatingAdmissionPolicy 'cloudforge-tenant-namespaces' with binding 'cloudforge-tenant-namespaces' denied request: tenant-restricted-namespace"
    gate=LIVE['LiveGate']('unit');gate.admission_denial(SimpleNamespace(returncode=1,stderr=text),'tenant-restricted-namespace','cloudforge-tenant-namespaces')
    for bad in [text.replace('cloudforge-tenant-namespaces','cloudforge-tenant-services'),text.replace('tenant-restricted-namespace','tenant-namespace-binding'),"Warning: "+text+"\nError from server (Forbidden): quota denied"]:
        with pytest.raises(ValueError):gate.admission_denial(SimpleNamespace(returncode=1,stderr=bad),'tenant-restricted-namespace','cloudforge-tenant-namespaces')


def test_existing_36_fixture_generator_is_identical():
    baseline=baseline_434e4b43()
    cases_fn=next(n for n in ast.parse((ROOT/'scripts/verify-tenant-acceptance.py').read_text()).body if isinstance(n,ast.FunctionDef) and n.name=='cases')
    assert hashlib.sha256(ast.dump(cases_fn).encode('utf-8')).hexdigest()==baseline['cases_ast_sha256']
