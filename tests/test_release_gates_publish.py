import hashlib,json,runpy
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1];REV='a'*40;REPO='trusted/platform';IMG='sha256:'+'b'*64
M=runpy.run_path(str(ROOT/'scripts/release-images.py'));G=runpy.run_path(str(ROOT/'deploy/release/valkey-core/gates.py'))
ARGO_IMG='sha256:'+'c'*64
NODE={'version':'1.35.11','image':'ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:'+'d'*64}
NODE_SHA=hashlib.sha256(json.dumps(NODE).encode()).hexdigest()
REVIEW=runpy.run_path(str(ROOT/'deploy/release/argocd/review_inputs.py'))
LICENSE=json.dumps({'Metadata':{'ImageID':ARGO_IMG},'Results':[{'Class':'license','Licenses':[{'Name':'MIT','PkgName':'test'}]}]})
LICENSE_SHA=hashlib.sha256(b'[["test","MIT",""]]').hexdigest()
INPUTS={'schema_version':1,'base':REVIEW['BASE'],'base_image_id':REVIEW['BASE_ID'],
        'upstream_image_index':REVIEW['INDEX'],'argo_commit':'b4accc482028fd529b3e4508ef9f28977b552b50',
        'source_date_epoch':1,'license_inventory_sha256':LICENSE_SHA,
        'source_commits':REVIEW['SOURCE_COMMITS'],
        'files':{**{n:{} for n in REVIEW['REQUIRED']},
                 **{n:{'bytes':size,'sha256':checksum} for n,(size,checksum) in REVIEW['TOOLS'].items()},REVIEW['GO']:{'sha256':REVIEW['GO_SHA'],'bytes':REVIEW['GO_BYTES']},'apks/fixture.apk':{},'build-apks/fixture.apk':{},'wheels/fixture-py3-none-any.whl':{}}}
INPUT_SHA=hashlib.sha256(json.dumps(INPUTS).encode()).hexdigest()
ENV={'GITHUB_REPOSITORY':REPO,'GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'}
def junit(tests=45,**k):return f'<testsuite tests="{tests}" failures="{k.get("failures",0)}" errors="0" skipped="{k.get("skipped",0)}"/>'
RAWS={'input_acquisition':{'fetch-inputs.json':'{"requests":6}'},
 'license_compliance':{'license-gate.json':'{"violations":[]}','valkey-core-license-scan.json':'{"Results":[{"Class":"license"}]}'},
 'valkey_image_scan':{'valkey-core-scan.json':json.dumps({'Metadata':{'ImageID':IMG},'Results':[{'Class':'os-pkgs'}]})},
 'valkey_runtime_and_revocation':{'junit.xml':junit()},
 'argocd_image_provenance':{'argocd-compat.json':json.dumps({'status':'PASS','results':{'index_digest_reconciled':True,'publisher_signature':True}})},
 'argocd_manifests_reviewed':{'argocd-manifests-verification.json':'{"violations":[]}','argocd-rbac-audit.json':'{"gate":"argocd_rbac_least_privilege","violations":[]}'}}
K8S_OK=M['K8S_REQUIRED']
K8S=lambda **o:json.dumps({'status':'PASS','failed':[],'missing':[],'checks':{c:True for c in K8S_OK},
    'node_image':NODE['image'],'node_version':NODE['version'],'node_lock_sha256':NODE_SHA,
    'evidence':{'valkey_image_id':IMG,'argocd_image_id':ARGO_IMG,'server_version':'v'+NODE['version'],
                'cache_operations_redacted':{c:['get'] for c in('argocd-server','argocd-repo-server','argocd-application-controller')}},**o})
RAWS['argocd_v3_6_3_compatibility']={'argocd-k8s-integration.json':K8S()}
RAWS['argocd_image_scan']={
    'argocd-image-scan.json':json.dumps({'Metadata':{'ImageID':ARGO_IMG},'Results':[{'Class':'os-pkgs'}]}),
    'argocd-license-scan.json':LICENSE,
    'argocd-sbom.json':'{"bomFormat":"CycloneDX","components":[{"name":"test"}]}',
    'argocd-build.json':json.dumps({'image_id':ARGO_IMG,'reproduced_image_id':ARGO_IMG,'inputs_sha256':INPUT_SHA}),
}
RAWS['vulnerability_intelligence']={'trivy-db-metadata.json':'{"UpdatedAt":"2026-11-27T13:04:37.454241928Z","DownloadedAt":"2026-11-28T09:00:00.123456789Z"}','vulnerability-intelligence.json':'{"violations":[],"checked_at":"2026-11-28T09:30:00+00:00"}'}
def build(tmp,over=None,skip=None):
    d=tmp/'release-gates';d.mkdir();src=tmp/'src';src.mkdir();raw=dict(RAWS)
    for k,v in (over or {}).items():raw[k]={**raw[k],**v}
    for n in G['REQUIRED']:
        if n==skip:continue
        files=[]
        for f,c in raw[n].items():(src/f).write_text(c);files.append(str(src/f))
        G['record'](d,n,REV,None,files,IMG if n in M['IMAGE_BOUND_GATES'] else ARGO_IMG if n=='argocd_image_scan' else None,ENV)
    if skip:(d/'release-gates.json').write_text(json.dumps({'revision':REV,'gates':{n:{'file':n+'.json','sha256':hashlib.sha256((d/(n+'.json')).read_bytes()).hexdigest() if (d/(n+'.json')).exists() else '0'*64} for n in G['REQUIRED']}}))
    else:G['index'](d,REV)
    (d/M['GATE_BUNDLE']).write_text('{}');return tmp
@pytest.fixture(autouse=True)
def cosign(monkeypatch,tmp_path):
    directory=tmp_path/'argo-config'; directory.mkdir()
    (directory/'kind-node.lock.json').write_text(json.dumps(NODE))
    (directory/'image-inputs.lock.json').write_text(json.dumps(INPUTS))
    (directory/'review_inputs.py').write_bytes((ROOT/'deploy/release/argocd/review_inputs.py').read_bytes())
    valkey = directory.parent / 'valkey-core'
    valkey.mkdir()
    (valkey / 'apk-lock.json').write_bytes((ROOT / 'deploy/release/valkey-core/apk-lock.json').read_bytes())
    calls=[]
    monkeypatch.setitem(M['verify_release_gates'].__globals__,'run',lambda *a:calls.append(a) or '')
    monkeypatch.setitem(M['verify_release_gates'].__globals__,'ARGO_DIR',directory)
    return calls
def ok(tmp,**k):M['verify_release_gates'](tmp,REV,REPO,'42','1',k.get('image',IMG),ARGO_IMG)
def test_all_gates_pass_and_index_signature_verified(tmp_path,cosign):
    ok(build(tmp_path));a=cosign[0];assert a[:2]==('cosign','verify-blob') and a[a.index('--certificate-identity')+1]==M['workflow_identity'](REPO)
    assert a[a.index('--certificate-github-workflow-sha')+1]==REV and a[a.index('--certificate-github-workflow-trigger')+1]=='workflow_dispatch'
@pytest.mark.parametrize('n',G['REQUIRED'])
def test_missing_gate_blocks(tmp_path,n):
    with pytest.raises(ValueError):ok(build(tmp_path,skip=n))
def test_unsigned_or_forged_index_blocks(tmp_path,monkeypatch):
    build(tmp_path)
    def bad(*a):raise RuntimeError('signature')
    monkeypatch.setitem(M['verify_release_gates'].__globals__,'run',bad)
    with pytest.raises(ValueError,match='authenticated'):ok(tmp_path)
def test_no_evidence_blocks(tmp_path):
    with pytest.raises(ValueError):ok(tmp_path)
@pytest.mark.parametrize('field,val',[('run_id','43'),('run_attempt','2'),('repository','evil/repo'),('workflow','https://github.com/evil/x.yml@refs/heads/main'),('revision','c'*40),('status','FAIL')])
def test_binding_mismatch_blocks(tmp_path,field,val):
    build(tmp_path);p=tmp_path/'release-gates/argocd_manifests_reviewed.json';b=json.loads(p.read_text());b[field]=val;p.write_text(json.dumps(b))
    with pytest.raises(ValueError):ok(tmp_path)   # altered gate file also breaks the signed index hash
def test_other_image_digest_blocks(tmp_path):
    with pytest.raises(ValueError,match='different image'):ok(build(tmp_path),image='sha256:'+'c'*64)
def test_raw_evidence_altered_or_missing_blocks(tmp_path):
    build(tmp_path);(tmp_path/'release-gates/raw/valkey-core-scan.json').write_text('{}')
    with pytest.raises(ValueError):ok(tmp_path)
def test_scan_with_findings_blocks_even_if_hash_matches(tmp_path):
    s=json.dumps({'Metadata':{'ImageID':IMG},'Results':[{'Vulnerabilities':[{'VulnerabilityID':'CVE-1'}]}]})
    with pytest.raises(ValueError,match='findings'):ok(build(tmp_path,{'valkey_image_scan':{'valkey-core-scan.json':s}}))
def test_licence_violation_blocks(tmp_path):
    with pytest.raises(ValueError):ok(build(tmp_path,{'license_compliance':{'license-gate.json':'{"violations":["x"]}'}}))
@pytest.mark.parametrize('xml',[junit(skipped=1),junit(failures=1),junit(tests=5)])
def test_skipped_failed_or_too_few_tests_block(tmp_path,xml):
    with pytest.raises(ValueError,match='skipped'):ok(build(tmp_path,{'valkey_runtime_and_revocation':{'junit.xml':xml}}))
def test_provenance_requires_signature_and_digest_results(tmp_path):
    c=json.dumps({'status':'PASS','results':{'publisher_signature':True}})
    with pytest.raises(ValueError,match='provenance'):ok(build(tmp_path,{'argocd_image_provenance':{'argocd-compat.json':c}}))
def test_manifest_content_violation_blocks(tmp_path):
    with pytest.raises(ValueError):ok(build(tmp_path,{'argocd_manifests_reviewed':{'argocd-manifests-verification.json':'{"violations":["rbac"]}'}}))
def test_record_refuses_violations(tmp_path):
    f=tmp_path/'v.json';f.write_text('{"violations":["x"]}')
    with pytest.raises(SystemExit):G['record'](tmp_path/'g','license_compliance',REV,str(f),[],None,ENV)
def test_application_release_does_not_publish_custom_controllers():
    import inspect,yaml
    publish_source=inspect.getsource(M['publish'])
    assert 'controller_artifacts' not in publish_source
    assert publish_source.index('checked = artifacts') < publish_source.index("docker('push'")
    workflow=yaml.safe_load((ROOT/'.github/workflows/release-images.yml').read_text())
    assert workflow['jobs']['publish']['needs']==['build-scan']


def test_application_image_selection_preserves_existing_controller_configuration():
    images={name:f'ghcr.io/x/y/{name}@sha256:'+'a'*64 for name in M['SERVICES']}
    original={'argocd':'existing-controller'}
    result=M['select_images']({'images_for_argocd':original}, {'images':images,'revision':REV})
    assert result['images_for_argocd']==original


def test_unresolved_argo_vulnerability_blocks_publication(tmp_path):
    bad=json.dumps({'Metadata':{'ImageID':ARGO_IMG},'Results':[{'Vulnerabilities':[{'VulnerabilityID':'CVE-X'}]}]})
    with pytest.raises(ValueError,match='unresolved findings'):ok(build(tmp_path,{'argocd_image_scan':{'argocd-image-scan.json':bad}}))
def test_scan_of_a_different_argo_image_blocks(tmp_path):
    with pytest.raises(ValueError,match='another image'):ok(build(tmp_path,{'argocd_image_scan':{'argocd-image-scan.json':json.dumps({'Metadata':{'ImageID':'sha256:'+'0'*64},'Results':[{'Class':'os-pkgs'}]})}}))
def test_failed_or_incomplete_k8s_integration_blocks(tmp_path):
    with pytest.raises(ValueError,match='integration'):ok(build(tmp_path,{'argocd_v3_6_3_compatibility':{'argocd-k8s-integration.json':K8S(status='FAIL')}}))
def test_k8s_integration_missing_negative_check_blocks(tmp_path):
    d=json.loads(K8S());del d['checks']['neg:plaintext']
    with pytest.raises(ValueError,match='integration'):ok(build(tmp_path,{'argocd_v3_6_3_compatibility':{'argocd-k8s-integration.json':json.dumps(d)}}))
def test_k8s_integration_without_cache_ops_blocks(tmp_path):
    d=json.loads(K8S());d['evidence']['cache_operations_redacted']['argocd-server']=[]
    with pytest.raises(ValueError,match='cache-operation'):ok(build(tmp_path,{'argocd_v3_6_3_compatibility':{'argocd-k8s-integration.json':json.dumps(d)}}))
def test_stale_vulnerability_database_blocks(tmp_path):
    with pytest.raises(ValueError,match='stale'):ok(build(tmp_path,{'vulnerability_intelligence':{'trivy-db-metadata.json':'{"UpdatedAt":"2026-11-20T13:04:37.4Z","DownloadedAt":"2026-11-28T09:00:00.1Z"}'}}))
def test_missing_new_gate_blocks(tmp_path):
    with pytest.raises(ValueError):ok(build(tmp_path,skip='argocd_v3_6_3_compatibility'))

def test_rbac_audit_violation_blocks(tmp_path):
    with pytest.raises(ValueError,match='least-privilege'):ok(build(tmp_path,{'argocd_manifests_reviewed':{'argocd-rbac-audit.json':'{"gate":"argocd_rbac_least_privilege","violations":["ClusterRole/x"]}'}}))


def test_argo_integration_rejects_substituted_image_and_older_node(tmp_path):
    d=json.loads(K8S())
    d['node_version']='1.35.8'
    d['evidence']['argocd_image_id']=IMG
    with pytest.raises(ValueError,match='different image or Kubernetes node'):
        ok(build(tmp_path,{'argocd_v3_6_3_compatibility':{'argocd-k8s-integration.json':json.dumps(d)}}))


def test_reviewed_packet_rejects_unexpected_archive_members(tmp_path):
    import zipfile

    archive=tmp_path/'inputs.zip'
    content=b'exact source'
    with zipfile.ZipFile(archive,'w') as packet:
        packet.writestr('argocd.tar',content)
    entry={'bytes':len(content),'sha256':hashlib.sha256(content).hexdigest()}
    packet_entry=lambda:{'id':1,'bytes':archive.stat().st_size,'sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
    lock={'files':{'argocd.tar':entry},'hosted_packet':packet_entry()}
    REVIEW['restore_packet'](archive,tmp_path/'staged',lock)
    assert (tmp_path/'staged/argocd.tar').read_bytes()==content

    with zipfile.ZipFile(archive,'a') as packet:
        packet.writestr('../escape',b'extra')
    lock['hosted_packet']=packet_entry()
    with pytest.raises(ValueError,match='unexpected entries'):
        REVIEW['restore_packet'](archive,tmp_path/'reject',lock)
    assert not (tmp_path/'escape').exists()


def test_offline_apk_lock_preserves_patched_base_packages(tmp_path,monkeypatch):
    # Synthetic selection is unit-test input, never acquisition/release authority.
    closure={'packages':{'libssl3':{'version':'3.5.10-r0','stages':['runtime','build'],
                                   'bytes':123,'cache_sha256':'a'*64}}}
    (tmp_path/'cached-inputs.lock.json').write_text(json.dumps({'apk':closure}))
    monkeypatch.setitem(REVIEW['verify_apk_selection'].__globals__,'HERE',tmp_path)
    files={}
    for name,row in closure['packages'].items():
        for stage in row['stages']:
            folder='apks' if stage=='runtime' else 'build-apks'
            files[f"{folder}/{name}-{row['version']}.apk"]={'bytes':row['bytes'],
                'sha256':row.get('cache_sha256','0'*64)}
    REVIEW['verify_apk_selection']({'files':files})
    files['apks/libssl3-3.5.9-r1.apk']=files.pop('apks/libssl3-3.5.10-r0.apk')
    with pytest.raises(ValueError,match='offline solve'):
        REVIEW['verify_apk_selection']({'files':files})


def test_reviewed_execution_budget_rejects_incomplete_acquisition_inventory(tmp_path):
    image=tmp_path/'image.json'
    node=tmp_path/'node.json'
    inventory=tmp_path/'inventory.json'
    budget=tmp_path/'budget.json'
    image.write_text('{}')
    node.write_text('{}')
    inventory.write_text('{"status":"BLOCKED_INCOMPLETE_ACQUISITION_METADATA"}')
    digest=REVIEW['digest']
    budget.write_text(json.dumps({'schema_version':1,'profile':'controllers','runner':'ubuntu-24.04',
        'maximum_runner_minutes':125,'total_transfer_bytes':100,'packet_transfer_bytes':50,
        'retained_artifact_bytes':40,'minimum_free_disk_bytes':100,
        'image_lock_sha256':digest(image),'node_lock_sha256':digest(node),'inventory_sha256':digest(inventory)}))
    with pytest.raises(ValueError,match='inventory is incomplete'):
        REVIEW['verify_execution_budget'](digest(budget),'controllers',budget,image,node,inventory)


def test_packet_restore_cleans_partial_files_on_verification_failure(tmp_path):
    import zipfile

    archive=tmp_path/'inputs.zip'
    with zipfile.ZipFile(archive,'w') as packet:
        packet.writestr('argocd.tar',b'bad')
    lock={'files':{'argocd.tar':{'bytes':3,'sha256':'0'*64}},
          'hosted_packet':{'id':1,'bytes':archive.stat().st_size,'sha256':REVIEW['digest'](archive)}}
    root=tmp_path/'restored'
    with pytest.raises(ValueError,match='differs from reviewed lock'):
        REVIEW['restore_packet'](archive,root,lock)
    assert not root.exists()
