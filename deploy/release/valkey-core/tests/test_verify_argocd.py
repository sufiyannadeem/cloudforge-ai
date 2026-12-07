import copy,sys,yaml
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
import verify_argocd_manifests as V
import functools
@functools.lru_cache(None)
def _load():
    r=[d for d in yaml.load_all((D.parent/'argocd/manifests.yaml').read_text(),Loader=yaml.CSafeLoader) if d]
    c=[d for d in yaml.load_all((D.parent/'argocd/crds.yaml').read_text(),Loader=yaml.CSafeLoader) if d]
    return r,c
def load():return copy.deepcopy(_load())
IMG=[l.split()[-1] for l in (D.parent/'argocd/manifests.yaml').read_text().splitlines() if 'argocd:v3.6.3@sha256' in l][0]
def upstream(r,c):
    """Authenticated-upstream stand-in derived by REVERSING the reviewed deltas: strips redis TLS flags/mounts is unnecessary for the subset rule."""
    u=copy.deepcopy(r+c)
    for d in u:
        if d['kind'] in('Deployment','StatefulSet') and d['metadata']['name'] not in V.REDIS_ONLY:
            for ct in d['spec']['template']['spec']['containers']:ct['args']=[a for a in ct.get('args',[]) if not a.startswith('--redis-use-tls') and not a.startswith('--redis-ca-cert') and not a.startswith('--redis-client-')]
    return u
def test_identical_content_passes():
    r,c=load();assert V.compare(upstream(r,c),r+c,IMG)==[]
def mutate(f):
    r,c=load();u=upstream(r,c);r2=copy.deepcopy(r+c);f(r2);return V.compare(u,r2,IMG)
def find(docs,kind,name):return [d for d in docs if d['kind']==kind and d['metadata']['name']==name][0]
def test_rbac_widening_rejected():
    assert any('RBAC' in x for x in mutate(lambda d:find(d,'Role','argocd-server')['rules'].append({'apiGroups':['*'],'resources':['*'],'verbs':['*']})))
def test_crd_change_rejected():
    assert any('CRD' in x for x in mutate(lambda d:find(d,'CustomResourceDefinition','applications.argoproj.io')['spec'].update(scope='Cluster')))
def test_weakened_security_context_rejected():
    def f(d):find(d,'Deployment','argocd-server')['spec']['template']['spec']['containers'][0]['securityContext']['readOnlyRootFilesystem']=False
    assert any('weakened' in x for x in mutate(f))
def test_unreviewed_arg_and_unpinned_image_rejected():
    def f(d):
        c=find(d,'Deployment','argocd-repo-server')['spec']['template']['spec']['containers'][0];c['args'].append('--disable-tls');c['image']='quay.io/argoproj/argocd:latest'
    m=mutate(f);assert any('unreviewed' in x for x in m) and any('pinned' in x for x in m)
def test_host_network_rejected():
    assert any('hostNetwork' in x for x in mutate(lambda d:find(d,'Deployment','argocd-server')['spec']['template']['spec'].update(hostNetwork=True)))
def test_missing_workload_rejected():
    r,c=load();u=upstream(r,c);r2=[d for d in r+c if d['metadata']['name']!='argocd-repo-server' or d['kind']!='Deployment'];assert any('missing' in x for x in V.compare(u,r2,IMG))
def test_unauthenticated_upstream_fails_closed(tmp_path):
    (tmp_path/'i.yaml').write_text('apiVersion: v1\nkind: List\n')
    out=tmp_path/'o.json';assert V.main([str(tmp_path/'i.yaml'),str(tmp_path/'absent-auth.json'),'x','y',str(out)])==1
    assert 'authentication evidence missing' in out.read_text()
def test_committed_trust_root_status_is_explicit():
    import json;l=json.load((D.parent/'argocd/LOCK.json').open());assert l['trust']=='UNTRUSTED_UNTIL_UPSTREAM_AUTHENTICATED_CONTENT_VERIFIED'


def test_deployment_binds_every_controller_container_to_signed_release_selection():
    from render_argocd import bind_images
    images={name:f'ghcr.io/sufiyannadeem/cloudforge-ai/{name}@sha256:'+'a'*64 for name in ('argocd','valkey-core')}
    rendered=bind_images((D.parent/'argocd/manifests.yaml').read_text(),images)
    workloads=(d for d in yaml.safe_load_all(rendered) if d and d['kind'] in ('Deployment','StatefulSet','Job'))
    found=set()
    for workload in workloads:
        spec=workload['spec']['template']['spec']
        for container in spec['containers']+spec.get('initContainers',[]):
            found.add(container['image'])
    assert found==set(images.values())


def test_scan_reconciliation_covers_every_baseline_row():
    import collections
    import json
    report=json.loads((D.parent/'argocd/upstream-findings.json').read_text())
    rows=report['rows']
    assert len(rows)==218 and len({row[2] for row in rows})==97
    counts=collections.Counter(row[0] for row in rows)
    assert counts==report['counts'] and counts['git-lfs']==13
    assert len({(row[0],row[1]) for row in rows})==218
    assert sum(row[0]=='ubuntu' and not row[5] for row in rows)==77
