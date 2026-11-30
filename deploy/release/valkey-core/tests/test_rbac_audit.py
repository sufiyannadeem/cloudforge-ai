import copy,json,runpy,sys,yaml
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
import rbac_audit as R
DOCS=[d for d in yaml.safe_load_all((D.parent/'argocd/manifests.yaml').read_text()) if d]
ROOT=D.parents[2]
TENANT=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))['render']
ENROLL=runpy.run_path(str(D.parent/'argocd/enrollment.py'))


def enrollment():
    config=json.loads((ROOT/'tests/fixtures/tenant-isolation-inputs.json').read_text())
    config.pop('purpose')
    config['argocd_repo_url']='https://example.invalid/one.git'
    return [config,dict(config,project_id='22222222-2222-4222-8222-222222222222',argocd_repo_url='https://example.invalid/two.git')]


def m(f):
    d=copy.deepcopy(DOCS)+ENROLL['render'](enrollment(),TENANT);f(d);return R.audit(d)
def role(d,n):return [x for x in d if x['kind']=='Role' and x['metadata']['name']==n][0]
def test_committed_manifests_are_least_privilege():assert R.audit(DOCS)==[] and not any(d['kind'].startswith('Cluster') and 'Role' in d['kind'] for d in DOCS)
def test_clusterrole_rejected():assert m(lambda d:d.append({'kind':'ClusterRole','metadata':{'name':'x'},'rules':[]}))
def test_wildcard_rejected():assert m(lambda d:role(d,'argocd-application-controller-managed')['rules'].append({'apiGroups':['*'],'resources':['*'],'verbs':['*']}))
def test_secrets_in_managed_namespace_rejected():assert m(lambda d:role(d,'argocd-server-managed')['rules'].append({'apiGroups':[''],'resources':['secrets'],'verbs':['get']}))
def test_escalation_verbs_rejected():assert m(lambda d:role(d,'argocd-server-managed')['rules'].append({'apiGroups':['rbac.authorization.k8s.io'],'resources':['roles'],'verbs':['bind']}))
def test_unrestricted_cluster_secret_rejected():
    def f(d):
        s=[x for x in d if x['kind']=='Secret' and x['metadata']['name']=='cluster-in-cluster'][0];s['stringData']['clusterResources']='true'
    assert m(f)
def test_role_in_other_namespace_rejected():assert m(lambda d:role(d,'argocd-server-managed')['metadata'].__setitem__('namespace','kube-system'))


def test_two_explicit_enrollments_and_default_project_are_isolated():
    docs=ENROLL['render'](enrollment(),TENANT)
    assert R.audit(DOCS+docs)==[]
    assert not any(doc['kind']=='Namespace' for doc in docs)
    assert 'cloudforge-apps' not in str(DOCS+docs)
    projects=[doc for doc in docs if doc['kind']=='AppProject']
    assert len(projects)==2
    for project in projects:
        ns=project['metadata']['name']
        assert project['spec']['destinations']==[{'server':ENROLL['SERVER'],'namespace':ns}]
        assert len(project['spec']['sourceRepos'])==1


def test_synthetic_and_duplicate_enrollment_denied():
    import pytest
    first=enrollment()[0]
    for inputs in ([first,first], [dict(first,purpose='SYNTHETIC_ONLY_NEVER_APPLY')], [dict(first,argocd_repo_url='https://git.example/*')]):
        with pytest.raises(ValueError):
            ENROLL['render'](inputs,TENANT)
