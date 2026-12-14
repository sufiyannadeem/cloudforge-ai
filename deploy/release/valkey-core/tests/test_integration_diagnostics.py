"""Diagnostics tests only; mocked cluster responses are not integration evidence."""
import json, subprocess, sys
from pathlib import Path
from types import SimpleNamespace
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import argocd_k8s_integration as K

def test_classification_never_returns_raw_text():
    token='SENSITIVE'
    text='permission denied '+token+' certificate /secret/path\nAUTH '+token
    assert K.diagnostic_signals(text)==['permission_denied','certificate_error']
    assert token not in json.dumps(K.diagnostic_signals(text))
    assert K.diagnostic_signals('x'*8192+'permission denied')==[]
    assert K.diagnostic_signals('{"level":"info","msg":"Initialized TLS certificate"}')==[]

def test_real_subprocess_error_is_classified_without_disclosing_payload():
    with pytest.raises(RuntimeError) as e:
        K.sh('python3','-c',"import sys;sys.stderr.write('permission denied SECRET');sys.exit(1)")
    assert K.diagnostic_signals(str(e.value))==['permission_denied']

def test_projected_pods_events_and_logs(monkeypatch):
    secret='SENSITIVE'
    pod={'metadata':{'name':'argocd-redis-test','labels':{'app.kubernetes.io/name':'argocd-redis'},'annotations':{'secret':secret}},
         'spec':{'env':secret},'status':{'phase':'Running','conditions':[{'type':'Ready','status':'False','message':secret}],
            'containerStatuses':[{'ready':False,'restartCount':2,'state':{'waiting':{'reason':'CrashLoopBackOff','message':secret}}}]}}
    events={'items':[{'involvedObject':{'name':'argocd-redis-test'},'reason':'Unhealthy','message':'probe failed '+secret}]}
    calls=[]
    def kc(*args,**kwargs):
        calls.append((args,kwargs))
        if 'pods' in args: raw=json.dumps({'items':[pod]})
        elif 'events' in args:raw=json.dumps(events)
        else:raw='permission denied '+secret
        return SimpleNamespace(returncode=0,stdout=raw,stderr='')
    monkeypatch.setattr(K,'kc',kc)
    result=K.failure_diagnostics()
    assert secret not in json.dumps(result)
    assert result['pods'][0]['containers'][0]['reason']=='CrashLoopBackOff'
    assert result['events'][0]['signals']==['probe_failed']
    assert result['logs'][0]['signals']==['permission_denied']
    assert result['init_logs']==[]
    assert all(kwargs['timeout']==5 for _,kwargs in calls)
    assert any('--limit-bytes=8192' in args for args,_ in calls)

def test_init_container_diagnostics_and_previous_logs(monkeypatch):
    secret='SECRET_TOKEN'
    pod={
        'metadata':{'name':'argocd-repo-server-test','labels':{'app.kubernetes.io/name':'argocd-repo-server'}},
        'status':{
            'phase':'Pending',
            'conditions':[{'type':'Ready','status':'False'}],
            'initContainerStatuses':[{
                'name':'copyutil','ready':False,'restartCount':5,
                'state':{'waiting':{'reason':'CrashLoopBackOff','message':secret}},
                'lastState':{'terminated':{'reason':'OOMKilled','exitCode':137,'message':secret}},
            }],
            'containerStatuses':[{
                'name':'argocd-repo-server','ready':False,'restartCount':0,
                'state':{'waiting':{'reason':'PodInitializing'}},
            }],
        },
    }
    calls=[]
    def kc(*args,**kwargs):
        calls.append(args)
        if 'pods' in args:return SimpleNamespace(returncode=0,stdout=json.dumps({'items':[pod]}),stderr='')
        if 'events' in args:return SimpleNamespace(returncode=0,stdout=json.dumps({'items':[]}),stderr='')
        if 'applications' in args:return SimpleNamespace(returncode=0,stdout=json.dumps({'items':[]}),stderr='')
        if '--previous' in args and 'copyutil' in args:
            return SimpleNamespace(returncode=0,stdout='out of memory '+secret,stderr='')
        if '-c' in args and 'copyutil' in args:
            return SimpleNamespace(returncode=0,stdout='permission denied '+secret,stderr='')
        return SimpleNamespace(returncode=1,stdout='',stderr='NotFound '+secret)
    monkeypatch.setattr(K,'kc',kc)
    result=K.failure_diagnostics()
    assert secret not in json.dumps(result)
    init_entry=result['pods'][0]['containers'][0]
    assert init_entry['init'] is True
    assert init_entry['name']=='copyutil'
    assert init_entry['reason']=='CrashLoopBackOff'
    assert init_entry['last_reason']=='OOMKilled'
    assert init_entry['last_exit_code']==137
    assert result['init_logs']==[
        {'component':'argocd-repo-server','container':'copyutil','previous':False,'available':True,'signals':['permission_denied']},
        {'component':'argocd-repo-server','container':'copyutil','previous':True,'available':True,'signals':['out_of_memory']},
    ]

def test_diagnostic_transport_failure_is_bounded_and_sanitized(monkeypatch):
    def fail(*args,**kwargs):raise subprocess.TimeoutExpired('SECRET',5)
    monkeypatch.setattr(K,'kc',fail)
    result=K.failure_diagnostics()
    assert result['collection_errors']==[{'unavailable':True}]*3
    assert 'SECRET' not in json.dumps(result)

@pytest.mark.parametrize('cleanup_fails',[False,True])
@pytest.mark.parametrize('write_fails',[False,True])
def test_phase_and_result_survive_cleanup_failure(monkeypatch,tmp_path,cleanup_fails,write_fails):
    # Hosted environment/authentication/cluster are mocked solely for failure injection.
    monkeypatch.setenv('GITHUB_ACTIONS','true');monkeypatch.setenv('RUNNER_ENVIRONMENT','github-hosted')
    monkeypatch.setenv('ARGO_INPUTS',str(tmp_path));monkeypatch.setenv('RUNNER_TEMP',str(tmp_path))
    monkeypatch.setattr(K,'operator_path',lambda p:Path(p))
    monkeypatch.setattr(K,'authenticate_node',lambda _:None)
    monkeypatch.setitem(K.INPUT_REVIEW,'TOOLS',{})
    monkeypatch.setattr(K,'pki',lambda _: {})
    monkeypatch.setattr(K,'failure_diagnostics',lambda:{'pods':[]})
    node=K.load_node();calls=[]
    def sh(*args,**kwargs):
        calls.append(args)
        if args[0]=='docker':raise RuntimeError('permission denied SECRET')
        if 'delete' in args and cleanup_fails:raise subprocess.TimeoutExpired('SECRET',60)
        return SimpleNamespace(stdout='',stderr='',returncode=0)
    monkeypatch.setattr(K,'sh',sh)
    monkeypatch.setattr(K,'kc',lambda *a,**k:SimpleNamespace(stdout=json.dumps({'serverVersion':{'gitVersion':'v'+node['version']}})))
    out=tmp_path/'result.json'
    if write_fails:
        original=Path.write_text
        def write(path,*a,**k):
            if path==out:raise OSError('output unavailable SECRET')
            return original(path,*a,**k)
        monkeypatch.setattr(Path,'write_text',write)
        with pytest.raises(subprocess.TimeoutExpired if cleanup_fails else OSError):K.run(out,'v','a')
        assert any('delete' in args for args in calls)
        return
    if cleanup_fails:
        with pytest.raises(subprocess.TimeoutExpired):K.run(out,'v','a')
    else:assert K.run(out,'v','a')==1
    result=json.loads(out.read_text())
    assert result['status']=='FAIL'
    assert result['evidence']['failure_phase']=='inspect_argocd_image'
    assert result['evidence']['error_type']=='RuntimeError'
    assert result['evidence']['error_signals']==['permission_denied']
    assert 'SECRET' not in out.read_text()
    assert len(result['missing'])==17
    assert result['checks']['node_version_verified'] is True

def test_workflow_always_retains_integration_result():
    root=Path(K.__file__).resolve().parents[3]
    import yaml
    workflow=yaml.safe_load((root/'.github/workflows/release-controllers.yml').read_text())
    steps=workflow['jobs']['controllers']['steps'] if 'controllers' in workflow['jobs'] else next(j['steps'] for j in workflow['jobs'].values() if any('controller-scan-diagnostics' in s.get('run','') for s in j.get('steps',[])))
    step=next(s for s in steps if '"$out/argocd-k8s-integration.json"' in s.get('run',''))
    assert step['if']=='always()'

def test_wait_retains_only_sanitized_last_error(monkeypatch):
    clock=iter([0,0,2])
    monkeypatch.setattr(K.time,'time',lambda:next(clock))
    monkeypatch.setattr(K.time,'sleep',lambda _:None)
    def fail():raise ValueError('permission denied SECRET')
    with pytest.raises(RuntimeError) as e:K.wait(fail,1,'valkey')
    assert e.value.wait_error=={'error_type':'ValueError','signals':['permission_denied']}
    assert 'SECRET' not in str(e.value.wait_error)

@pytest.mark.parametrize('conditions,expected',[
    (None,False),([],False),([{'type':'Established','status':'False'}],False),
    ([{'type':'Established','status':'True'}],True),
    ([{'type':'NamesAccepted','status':'True'}],False)])
def test_fresh_crds_require_positive_established_status(monkeypatch,conditions,expected):
    items=[{'metadata':{'name':name},'status':({} if conditions is None else {'conditions':conditions})}
           for name in ('applications.argoproj.io','appprojects.argoproj.io')]
    monkeypatch.setattr(K,'kc',lambda *a,**k:SimpleNamespace(stdout=json.dumps({'items':items})))
    assert K.crds_established() is expected

def test_crd_missing_or_duplicate_never_passes(monkeypatch):
    item={'metadata':{'name':'applications.argoproj.io'},'status':{'conditions':[{'type':'Established','status':'True'}]}}
    monkeypatch.setattr(K,'kc',lambda *a,**k:SimpleNamespace(stdout=json.dumps({'items':[item,item]})))
    assert K.crds_established() is False

def test_tls_group_and_private_modes_are_mandatory():
    import yaml,copy
    from manifest_audit import audit
    docs=[d for d in yaml.safe_load_all((K.ARGO/'manifests.yaml').read_text()) if d]
    assert audit(yaml.safe_dump_all(docs))==[]
    for component in (*K.PODS,'argocd-redis'):
        changed=copy.deepcopy(docs)
        spec=next(d for d in changed if d['kind'] in ('Deployment','StatefulSet') and d['metadata']['name']==component)['spec']['template']['spec']
        spec['securityContext'].pop('fsGroup')
        assert any('filesystem group' in v for v in audit(yaml.safe_dump_all(changed)))
        spec['securityContext']['fsGroup']=999
        for volume in spec['volumes']:
            if volume['name'] in ('redis-probe-tls','redis-client-tls'):volume['secret']['defaultMode']=0o444
        assert any('TLS mode' in v for v in audit(yaml.safe_dump_all(changed)))

def test_synthetic_enrollment_satisfies_environment_admission_without_relaxing_policy():
    import runpy
    configs=K.integration_configs('https://gitserver.argocd.svc.cluster.local/repo.git')
    render=runpy.run_path(str(Path(K.__file__).resolve().parents[3]/'scripts/render-tenant-isolation.py'))['render']
    assert len({c['project_id'] for c in configs})==2
    for config in configs:
        assert config['environment']=='integration' and 'purpose' not in config
        docs=render(config)
        assert all(d['metadata']['labels']['cloudforge.ai/environment']=='integration' for d in docs if d['kind']=='Service')
        policy=next(d for d in docs if d['kind']=='ValidatingAdmissionPolicy' and d['metadata']['name']=='cloudforge-tenant-services')
        assert any(v['message']=='tenant-service-environment-immutable' for v in policy['spec']['validations'])

@pytest.mark.parametrize('value',[None,'normal','disabled'])
def test_cache_must_respect_existing_rbac_strictly(value):
    import yaml
    from manifest_audit import audit
    docs=list(yaml.safe_load_all((K.ARGO/'manifests.yaml').read_text()))
    cm=next(d for d in docs if d['kind']=='ConfigMap' and d['metadata']['name']=='argocd-cm')
    cm['data']['resource.respectRBAC']=value
    assert 'strict cache RBAC required' in audit(yaml.safe_dump_all(docs))

def test_destination_negative_is_exact_and_bound_to_project_target():
    import copy
    project='cf-11111111-1111-4111-8111-111111111111'
    namespace='cf-22222222-2222-4222-8222-222222222222'
    server='https://kubernetes.default.svc'
    message=f"application destination server '{server}' and namespace '{namespace}' do not match any of the allowed destinations in project '{project}'"
    app={'spec':{'project':project,'destination':{'server':server,'namespace':namespace}},'status':{'conditions':[{'type':'InvalidSpecError','message':message}]}}
    assert K.project_destination_denied(app,project,namespace,server)
    for field in ('project','namespace','server'):
        args={'project':project,'namespace':namespace,'server':server};args[field]='different'
        assert not K.project_destination_denied(app,**args)
    for message2 in ('destination is not permitted','unrelated error',message+' extra'):
        changed=copy.deepcopy(app);changed['status']['conditions'][0]['message']=message2
        assert not K.project_destination_denied(changed,project,namespace,server)
    changed=copy.deepcopy(app);changed['status']['operationState']={'phase':'Succeeded'}
    assert not K.project_destination_denied(changed,project,namespace,server)

def test_actual_postrenderer_preserves_private_tls_and_strict_rbac():
    # Synthetic chart-shaped input; actual postrenderer subprocess, no Helm trust claim.
    import yaml
    from manifest_audit import audit
    docs=list(yaml.safe_load_all((K.ARGO/'manifests.yaml').read_text()))
    for d in docs:
        if d['kind']=='ConfigMap' and d['metadata']['name']=='argocd-cm':d['data'].pop('resource.respectRBAC')
        if d['kind'] not in ('Deployment','StatefulSet'):continue
        spec=d['spec']['template']['spec'];spec.get('securityContext',{}).pop('fsGroup',None)
        for c in spec['containers']:
            c['args']=[a for a in c.get('args',[]) if not a.startswith(('--redis-client-certificate','--redis-client-key'))]
            c['volumeMounts']=[v for v in c.get('volumeMounts',[]) if v['name'] not in ('redis-client-tls','redis-probe-tls')]
            c['env']=[e for e in c.get('env',[]) if e['name']!='REDISCLI_AUTH']
        spec['volumes']=[v for v in spec.get('volumes',[]) if v['name'] not in ('redis-client-tls','redis-probe-tls')]
    docs.append({'apiVersion':'v1','kind':'ConfigMap','metadata':{'name':'argocd-redis-health-configmap'}})
    r=subprocess.run([sys.executable,str(K.D/'argocd-postrender.py')],input=yaml.safe_dump_all(docs),capture_output=True,text=True,timeout=15)
    assert r.returncode==0,r.stderr
    assert audit(r.stdout)==[]
    for d in docs:
        if d['kind']=='Deployment' and d['metadata']['name']=='argocd-server':d['spec']['template']['spec']['containers'][0]['args'].append('--redis-insecure-skip-tls-verify')
    r=subprocess.run([sys.executable,str(K.D/'argocd-postrender.py')],input=yaml.safe_dump_all(docs),capture_output=True,text=True,timeout=15)
    assert r.returncode==1 and not r.stdout

def test_refused_transport_is_never_a_tls_rejection(tmp_path):
    import socket
    with socket.socket() as s:
        s.bind(('127.0.0.1',0));port=s.getsockname()[1]
    with pytest.raises(ConnectionRefusedError):K.probe(port,tmp_path,tmp_path/'absent-ca')

@pytest.mark.parametrize('startup_fails',[False,True])
def test_forward_lifecycle_is_fresh_and_does_not_swallow_transport_loss(monkeypatch,tmp_path,startup_fails):
    processes=[]
    class Process:
        def __init__(self,*a,**k):self.terminated=False;self.waited=False;processes.append(self)
        def poll(self):return None
        def terminate(self):self.terminated=True
        def wait(self,timeout):self.waited=True;return 0
    monkeypatch.setattr(K.subprocess,'Popen',Process)
    monkeypatch.setattr(K,'wait',lambda fn,*a:fn())
    def probe(*a,**k):
        if startup_fails:raise ConnectionRefusedError('transport lost')
        return True
    monkeypatch.setattr(K,'probe',probe)
    for _ in range(2):
        with pytest.raises(ConnectionRefusedError):
            with K.redis_forward(tmp_path,tmp_path/'identity'):
                raise ConnectionRefusedError('transport lost')
    assert len(processes)==2 and all(p.terminated and p.waited for p in processes)

@pytest.mark.parametrize('checksum,expected',[('a'*64,True),('b'*64,False),('',False)])
def test_fixture_ca_projection_requires_exact_public_hash(monkeypatch,checksum,expected):
    path='/app/config/tls/gitserver.argocd.svc.cluster.local'
    def kc(*args,**kwargs):
        return SimpleNamespace(stdout='argocd-repo-server-test' if 'get' in args else checksum+'  '+path+'\n')
    monkeypatch.setattr(K,'kc',kc)
    assert K.fixture_ca_projected('gitserver.argocd.svc.cluster.local','a'*64) is expected
    with pytest.raises(ValueError):K.fixture_ca_projected('../escape','a'*64)


def test_err_image_never_pull_is_preserved_in_pod_reasons_and_event_signals(monkeypatch):
    pod={
        'metadata':{'name':'argocd-redis-0','labels':{'app.kubernetes.io/name':'argocd-redis'}},
        'status':{
            'phase':'Pending','conditions':[{'type':'Ready','status':'False'}],
            'containerStatuses':[{'name':'redis','ready':False,'restartCount':0,'state':{'waiting':{'reason':'ErrImageNeverPull','message':'Container image "ghcr.io/x@sha256:abc" is not present with pull policy of Never'}}}],
        },
    }
    events={'items':[{'involvedObject':{'name':'argocd-redis-0'},'reason':'Failed','message':'Container image "ghcr.io/x@sha256:abc" is not present with pull policy of Never'}]}
    def kc(*args,**kwargs):
        if 'pods' in args:return SimpleNamespace(returncode=0,stdout=json.dumps({'items':[pod]}),stderr='')
        if 'events' in args:return SimpleNamespace(returncode=0,stdout=json.dumps(events),stderr='')
        if 'applications' in args:return SimpleNamespace(returncode=0,stdout=json.dumps({'items':[]}),stderr='')
        return SimpleNamespace(returncode=1,stdout='',stderr='NotFound')
    monkeypatch.setattr(K,'kc',kc)
    result=K.failure_diagnostics()
    assert result['pods'][0]['containers'][0]['reason']=='ErrImageNeverPull'
    assert result['events'][0]['signals']==['image_never_pull']
