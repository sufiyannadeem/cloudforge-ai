from pathlib import Path
import hashlib
import copy
import base64
import importlib.util
import json
import os
import pytest
import re
import yaml
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('release_images',ROOT/'scripts/release-images.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


@pytest.mark.parametrize('name', ['CLOUDFORGE_FRONTEND_FINOPS_KEY', 'CLOUDFORGE_FRONTEND_KEY',
                                  'FINOPS_PROJECT_DATABASE_URL', 'ALERTMANAGER_SMTP_PASSWORD'])
def test_image_config_rejects_runtime_credentials_without_logging_values(name):
    with pytest.raises(ValueError, match='Runtime credential') as error:
        m.image_config_sha256({'Env': [f'{name}=synthetic-regression-value']})
    assert 'synthetic-regression-value' not in str(error.value)


def semantic_fixture():
    return dict(candidate_sha256='1'*64,
        preparation_source='a'*40,
        acquisition_sha256=hashlib.sha256((ROOT/'ci/integration-acquisition.json').read_bytes()).hexdigest(),
        configuration_sha256='1'*64,provenance_sha256='2'*64,runtime_sha256='3'*64)


def test_semantic_binding_enforces_expected_candidate_and_source(monkeypatch):
    binding=semantic_fixture()
    m.validate_semantic_binding(binding,'a'*40)
    monkeypatch.setenv('SEMANTIC_CANDIDATE_SHA256','f'*64)
    with pytest.raises(ValueError,match='Semantic acquisition'):
        m.validate_semantic_binding(binding,'a'*40)
    monkeypatch.setenv('SEMANTIC_CANDIDATE_SHA256',binding['candidate_sha256'])
    m.validate_semantic_binding(binding,'a'*40)
    with pytest.raises(ValueError,match='Semantic acquisition'):
        m.validate_semantic_binding(binding,'b'*40)


def test_all_scanned_artifacts_are_bound_before_publish(tmp_path):
    sha='a'*40
    for name in m.SERVICES:
        folder=tmp_path/('image-'+name);folder.mkdir();(folder/'image.tar').write_bytes(b'fixture');(folder/'sbom.json').write_bytes(b'{}')
        (folder/'scan.json').write_text(json.dumps({'Metadata':{'ImageID':'sha256:'+'b'*64},'Results':[]}))
        if name=='aiops-rag': (folder/'semantic.json').write_text(json.dumps(semantic_fixture()))
        (folder/'metadata.json').write_text(json.dumps({'service':name,'revision':sha,'local_image':'cloudforge-'+name+':release','image_id':'sha256:'+'b'*64,'archive_sha256':hashlib.sha256(b'fixture').hexdigest(),'sbom_sha256':hashlib.sha256(b'{}').hexdigest(),'scan_sha256':hashlib.sha256((folder/'scan.json').read_bytes()).hexdigest(),'semantic_sha256':hashlib.sha256((folder/'semantic.json').read_bytes()).hexdigest() if name=='aiops-rag' else None}))
    assert len(m.artifacts(tmp_path,sha))==9
    (tmp_path/'image-postgres/sbom.json').write_bytes(b'{"tampered":true}')
    with pytest.raises(ValueError):m.artifacts(tmp_path,sha)
    (tmp_path/'image-postgres/sbom.json').write_bytes(b'{}')
    (tmp_path/'image-postgres/image.tar').write_bytes(b'tampered')
    with pytest.raises(ValueError):m.artifacts(tmp_path,sha)


def controller_fixture(root, monkeypatch):
    gates=root/'release-gates'
    (gates/'raw').mkdir(parents=True,exist_ok=True)
    (gates/'raw/argocd-sbom.json').write_text('{}')
    (gates/'release-gates.json').write_text('{}')
    argo_dir=root/'argo-inputs'
    argo_dir.mkdir()
    source=b'fixture corresponding source'
    (argo_dir/'image-inputs.lock.json').write_text(json.dumps({'files':{'corresponding-source.tar':{
        'bytes':len(source),'sha256':hashlib.sha256(source).hexdigest()}}}))
    monkeypatch.setattr(m,'ARGO_DIR',argo_dir)
    for service in m.CONTROLLER_IMAGES:
        path=root/('controller-'+service)
        path.mkdir(exist_ok=True)
        image=service.encode()
        (path/'image.tar').write_bytes(image)
        if service=='argocd': (path/'corresponding-source.tar').write_bytes(source)
        (path/'metadata.json').write_text(json.dumps({'service':service,'revision':'a'*40,
            'image_id':'sha256:'+'b'*64,'archive_sha256':hashlib.sha256(image).hexdigest(),
            'local_image':f'cloudforge-{service}:final'}))


def test_tags_local_ids_and_incomplete_releases_fail_closed():
    manifest={'revision':'a'*40,'controller_images':{n:f'ghcr.io/trusted/platform/{n}@sha256:'+'e'*64 for n in m.CONTROLLER_IMAGES},'images':{name:'example.invalid/'+name+'@sha256:'+'b'*64 for name in m.SERVICES}}
    selected=m.select_images({},manifest)
    assert len(selected['images'])==6 and '@sha256:' in selected['database_client_image']
    for bad in ['latest','postgres:16-alpine','sha256:'+'a'*64]:
        manifest['images']['postgres']=bad
        with pytest.raises(ValueError):m.select_images({},manifest)


def test_local_publish_rejected_before_any_commands(tmp_path,monkeypatch):
    monkeypatch.delenv('GITHUB_ACTIONS',raising=False)
    with pytest.raises(ValueError,match='protected manual'):m.publish(tmp_path,'a'*40,tmp_path/'images.json')


def test_workflow_scan_publish_approval_and_exact_image_handoff():
    data=yaml.safe_load((ROOT/'.github/workflows/release-images.yml').read_text())
    build=data['jobs']['build-scan'];publish=data['jobs']['publish']
    assert len(build['strategy']['matrix']['include'])==9
    assert publish['needs']==['build-scan']
    assert publish['environment']=="${{ inputs.publication_profile == 'portfolio' && 'release-portfolio' || 'release' }}"
    assert "refs/heads/main" in publish['if']
    triggers=data.get('on',data.get(True))
    assert set(triggers)=={'workflow_dispatch'}
    assert triggers['workflow_dispatch']['inputs']['publish']['default'] is False
    assert set(data['jobs'])=={'build-scan','publish'}
    assert build.get('permissions',data['permissions'])=={'contents':'read','actions':'read'}
    assert publish['permissions']=={'contents':'read','actions':'read','checks':'read','packages':'write','id-token':'write'}
    installer=next(step for step in publish['steps'] if 'cosign-installer@' in step.get('uses',''))
    assert installer['uses']=='sigstore/cosign-installer@756fe2d284c7292c4e9b62c8a28f1e5629c59532'
    assert installer['with']['cosign-release']=='v3.1.4'
    source=(ROOT/'.github/workflows/release-images.yml').read_text()
    assert 'ignore-unfixed: false' in source and 'docker save' in source
    assert 'push: false' in source and 'Publish without rebuilding' in source
    assert source.index('verify_release_environment') < source.index('docker login')


def test_release_requires_independent_reviewers():
    environment={'name':'release','can_admins_bypass':False,
        'deployment_branch_policy':{'protected_branches':True,'custom_branch_policies':False},
        'protection_rules':[{'type':'required_reviewers','prevent_self_review':True,
            'reviewers':[{'type':'User','reviewer':{'id':123}}]}]}
    m.verify_release_environment(environment)
    for rules in [[], [{'type':'required_reviewers','reviewers':[]}],
                  [dict(environment['protection_rules'][0],prevent_self_review=False)],
                  [dict(environment['protection_rules'][0],reviewers=[{'type':'User','reviewer':{'id':True}}])]]:
        bad=copy.deepcopy(environment);bad['protection_rules']=rules
        with pytest.raises(ValueError):m.verify_release_environment(bad)


def test_portfolio_policy_requires_owner_signature_and_expiry(monkeypatch, tmp_path):
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).strip()
    repo, revision = 'sufiyannadeem/cloudforge-ai', 'a'*40
    statement = {'repository':repo,'revision':revision,'owner_id':'1234',
                 'scope':'synthetic-portfolio-only','independent_review':False,
                 'customer_data':False,'external_ai':False,'issued_at':100,'expires_at':200,
                 'run_id':'42','run_attempt':'1'}
    payload = json.dumps(statement, sort_keys=True, separators=(',', ':')).encode()
    envelope = {'statement':statement,'signature':key.sign(payload,padding.PKCS1v15(),hashes.SHA256()).hex()}
    for name,value in {'GITHUB_REPOSITORY_OWNER_ID':'1234','GITHUB_ACTOR_ID':'1234','GITHUB_ACTOR':'sufiyannadeem',
                       'GITHUB_TRIGGERING_ACTOR':'sufiyannadeem','GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1',
                       'PORTFOLIO_PUBLICATION_PUBLIC_KEY':pem.decode(),
                       'PORTFOLIO_PUBLICATION_KEY_SHA256':hashlib.sha256(pem).hexdigest(),
                       'PORTFOLIO_PUBLICATION_APPROVAL':json.dumps(envelope)}.items():
        monkeypatch.setenv(name,value)
    m.verify_portfolio_approval(revision,repo,now=150)
    for source,now in [('b'*40,150),(revision,200)]:
        with pytest.raises(ValueError): m.verify_portfolio_approval(source,repo,now=now)
    for name in ('GITHUB_RUN_ID', 'GITHUB_RUN_ATTEMPT'):
        with monkeypatch.context() as replay:
            replay.setenv(name, '99')
            with pytest.raises(ValueError): m.verify_portfolio_approval(revision,repo,now=150)
    monkeypatch.setenv('GITHUB_TRIGGERING_ACTOR','another-actor')
    with pytest.raises(ValueError): m.verify_portfolio_approval(revision,repo,now=150)


def test_portfolio_manifest_is_not_accepted_by_enterprise_selector():
    manifest = release_fixture()
    manifest['publication'] = {'scope':'synthetic-portfolio-only','independent_review':False,'approval_sha256':'a'*64}
    assert m.select_images({},manifest,portfolio=True)['images']
    with pytest.raises(ValueError, match='ineligible'):
        m.select_images({},manifest)


@pytest.mark.parametrize('value', [True, None, 0, 1, '', 'false', 'true', [], {}])
def test_release_environment_rejects_malformed_or_enabled_admin_bypass(value):
    environment={'name':'release','can_admins_bypass':value,
                 'deployment_branch_policy':{'protected_branches':True,'custom_branch_policies':False}}
    with pytest.raises(ValueError,match='explicitly disable administrator bypass'):
        m.verify_release_environment(environment)


def test_release_environment_rejects_missing_admin_bypass():
    environment={'name':'release',
                 'deployment_branch_policy':{'protected_branches':True,'custom_branch_policies':False}}
    with pytest.raises(ValueError,match='explicitly disable administrator bypass'):
        m.verify_release_environment(environment)


def release_fixture():
    evidence={'image_id':'sha256:'+'b'*64,'archive_sha256':'c'*64,'sbom_sha256':'d'*64,'scan_sha256':'f'*64,'semantic_sha256':None}
    binding=json.dumps(semantic_fixture()).encode()
    return {'controller_images':{n:f'ghcr.io/trusted/platform/{n}@sha256:'+'e'*64 for n in m.CONTROLLER_IMAGES},'controller_provenance':{'image_id':'sha256:'+'b'*64,'archive_sha256':'c'*64,'gates_index_sha256':'a'*64},'argocd_provenance':{'image_id':'sha256:'+'c'*64,'archive_sha256':'c'*64,'gates_index_sha256':'a'*64,'sbom_sha256':'d'*64,'inputs_sha256':'b'*64},'semantic_binding':base64.b64encode(binding).decode(),'revision':'a'*40,'run_id':'42','run_attempt':'1',
            'images':{name:f'ghcr.io/trusted/platform/{name}@sha256:'+'e'*64 for name in m.SERVICES},
            'provenance':{name:dict(evidence,semantic_sha256=hashlib.sha256(binding).hexdigest() if name=='aiops-rag' else None) for name in m.SERVICES}}


def envelope(manifest, service):
    if service in m.CONTROLLER_IMAGES:
        key='argocd_provenance' if service=='argocd' else 'controller_provenance'
        return {'_type':'https://in-toto.io/Statement/v1','predicateType':m.PREDICATE,'subject':[{'name':manifest['controller_images'][service].split('@')[0],'digest':{'sha256':'e'*64}}],'predicate':m.controller_provenance(manifest[key],'trusted/platform','a'*40,'42','1',service)}
    statement={'_type':'https://in-toto.io/Statement/v1','predicateType':m.PREDICATE,
               'subject':[{'name':manifest['images'][service].split('@')[0],'digest':{'sha256':'e'*64}}],
               'predicate':m.provenance({'service':service,**manifest['provenance'][service]},'trusted/platform','a'*40,'42','1')}
    return statement


def encoded(statement):
    return json.dumps({'payload':base64.b64encode(json.dumps(statement).encode()).decode()})


def test_exact_signed_claims_and_json_stream_verify(monkeypatch):
    manifest=release_fixture();calls=[]
    def command(*args):
        calls.append(args)
        service=args[-1].split('@')[0].split('/')[-1]
        return encoded(envelope(manifest,service))+'\n'+encoded(envelope(manifest,service)) if args[1]=='verify-attestation' else '[]'
    monkeypatch.setattr(m,'run',command)
    m.verify_manifest(manifest,'trusted/platform','a'*40,'42','1')
    assert len(calls)==22
    for args in calls:
        assert args[args.index('--certificate-identity')+1]==m.workflow_identity('trusted/platform')
        assert args[args.index('--certificate-oidc-issuer')+1]==m.ISSUER
        assert args[args.index('--certificate-github-workflow-sha')+1]=='a'*40
        assert args[args.index('--certificate-github-workflow-ref')+1]=='refs/heads/main'
        assert args[args.index('--certificate-github-workflow-trigger')+1]=='workflow_dispatch'
        assert not any('insecure' in arg or 'regexp' in arg for arg in args)


@pytest.mark.parametrize('field', ['digest','revision','run','attempt','sbom','archive','predicate','subject','service','image_id'])
def test_wrong_signed_provenance_rejected(monkeypatch,field):
    manifest=release_fixture()
    def command(*args):
        if args[1]=='verify':return '[]'
        service=args[-1].split('@')[0].split('/')[-1];statement=envelope(manifest,service)
        if field=='digest':statement['subject'][0]['digest']['sha256']='f'*64
        elif field=='revision':statement['predicate']['source']['revision']='f'*40
        elif field=='run':statement['predicate']['workflow']['run_id']='43'
        elif field=='attempt':statement['predicate']['workflow']['run_attempt']='2'
        elif field in ['sbom','archive']:statement['predicate']['artifact'][field+'_sha256']='f'*64
        elif field=='image_id':statement['predicate']['artifact']['image_id']='sha256:'+'f'*64
        elif field=='service':statement['predicate']['service']='other'
        elif field=='predicate':statement['predicateType']='https://untrusted.invalid/type'
        else:statement['subject'][0]['name']='ghcr.io/other/platform/'+service
        return encoded(statement)
    monkeypatch.setattr(m,'run',command)
    with pytest.raises(ValueError):m.verify_manifest(manifest,'trusted/platform','a'*40,'42','1')


def release_fixture_seven_field():
    manifest = release_fixture()
    config_sha = m.image_config_sha256({'Env': ['APP_ENV=production'], 'User': '10001:10001'})
    layers_sha = hashlib.sha256(json.dumps(['sha256:' + '1' * 64, 'sha256:' + '2' * 64], separators=(',', ':')).encode()).hexdigest()
    for name in m.SERVICES:
        manifest['provenance'][name]['config_sha256'] = config_sha
        manifest['provenance'][name]['layers_sha256'] = layers_sha
    return manifest


def test_seven_field_provenance_verifies(monkeypatch):
    manifest = release_fixture_seven_field()
    def command(*args):
        service = args[-1].split('@')[0].split('/')[-1]
        return encoded(envelope(manifest, service)) if args[1] == 'verify-attestation' else '[]'
    monkeypatch.setattr(m, 'run', command)
    m.verify_manifest(manifest, 'trusted/platform', 'a' * 40, '42', '1')


@pytest.mark.parametrize('tamper', ['config_sha256', 'layers_sha256'])
def test_seven_field_tampered_attestation_rejected(monkeypatch, tamper):
    manifest = release_fixture_seven_field()
    def command(*args):
        if args[1] == 'verify':
            return '[]'
        service = args[-1].split('@')[0].split('/')[-1]
        statement = envelope(manifest, service)
        statement['predicate']['artifact'][tamper] = '9' * 64
        return encoded(statement)
    monkeypatch.setattr(m, 'run', command)
    with pytest.raises(ValueError, match='Signed provenance does not match'):
        m.verify_manifest(manifest, 'trusted/platform', 'a' * 40, '42', '1')


@pytest.mark.parametrize('case', ['missing_config', 'missing_layers', 'unknown_field', 'bad_config_format', 'bad_layers_format', 'raw_layers_key'])
def test_seven_field_invalid_schema_rejected(monkeypatch, case):
    manifest = release_fixture_seven_field()
    target = manifest['provenance']['postgres']
    if case == 'missing_config':
        del target['config_sha256']
    elif case == 'missing_layers':
        del target['layers_sha256']
    elif case == 'unknown_field':
        target['extra_field'] = '0' * 64
    elif case == 'bad_config_format':
        target['config_sha256'] = 'sha256:' + '1' * 64
    elif case == 'bad_layers_format':
        target['layers_sha256'] = 'not-a-digest'
    elif case == 'raw_layers_key':
        del target['layers_sha256']
        target['layers'] = ['sha256:' + '1' * 64]
    monkeypatch.setattr(m, 'run', lambda *args: encoded(envelope(release_fixture_seven_field(), args[-1].split('@')[0].split('/')[-1])) if args[1] == 'verify-attestation' else '[]')
    with pytest.raises(ValueError):
        m.verify_manifest(manifest, 'trusted/platform', 'a' * 40, '42', '1')


def test_verify_signed_image_rejects_mismatched_or_arbitrary_seven_fields(monkeypatch):
    manifest = release_fixture_seven_field()
    pred = m.provenance({'service': 'postgres', **manifest['provenance']['postgres']}, 'trusted/platform', 'a' * 40, '42', '1')
    image = manifest['images']['postgres']
    options = ['--certificate-identity', m.workflow_identity('trusted/platform')]
    monkeypatch.setattr(m, 'run', lambda *args: '[]')
    with pytest.raises(ValueError, match='Unexpected provenance fields'):
        m.verify_signed_image(image, image.split('@')[0], pred, options, set(pred['artifact']) - {'config_sha256'})
    with pytest.raises(ValueError, match='Unexpected provenance fields'):
        m.verify_signed_image(image, image.split('@')[0], pred, options, {'a', 'b', 'c', 'd', 'e', 'f', 'g'})
    with pytest.raises(ValueError, match='Incomplete image configuration or layers'):
        m.provenance({'service': 'postgres', **{k: v for k, v in manifest['provenance']['postgres'].items() if k != 'layers_sha256'}}, 'trusted/platform', 'a' * 40, '42', '1')


def test_invalid_signature_and_untrusted_manifest_cannot_be_selected(monkeypatch):
    manifest=release_fixture()
    def reject(*args):raise m.subprocess.CalledProcessError(1,args)
    monkeypatch.setenv('GITHUB_SHA','a'*40)
    monkeypatch.setattr(m,'verify_release_environment',lambda _:None)
    monkeypatch.setattr(m,'run',lambda *args: '{}' if args[0]=='gh' else reject(*args))
    with pytest.raises(m.subprocess.CalledProcessError):m.verify_manifest(manifest,'trusted/platform','a'*40,'42','1')
    for expected in [('other/repository','a'*40,'42','1'),('trusted/platform','b'*40,'42','1'),('trusted/platform','a'*40,'43','1')]:
        with pytest.raises(ValueError):m.verify_manifest(manifest,*expected)


def test_solo_main_requires_pr_exact_checks_without_review_lockout_or_bypass():
    policy=json.loads((ROOT/'deploy/github/main-ruleset.json').read_text())
    rules={rule['type']:rule.get('parameters',{}) for rule in policy['rules']}
    assert policy['bypass_actors']==[] and policy['enforcement']=='active'
    assert policy['conditions']['ref_name']=={'include':['~DEFAULT_BRANCH'],'exclude':[]}
    assert {'deletion','non_fast_forward','pull_request','required_status_checks'}==set(rules)
    reviews=rules['pull_request']
    assert reviews['required_approving_review_count']==0
    assert reviews['require_last_push_approval'] is False and reviews['require_code_owner_review'] is False
    assert reviews['dismiss_stale_reviews_on_push'] and reviews['required_review_thread_resolution']
    checks=rules['required_status_checks']
    assert checks['strict_required_status_checks_policy'] and checks['do_not_enforce_on_create'] is False
    assert checks['required_status_checks']==[{'context':'Security Gate','integration_id':15368},{'context':'All CI Checks Passed','integration_id':15368}]
    ci=yaml.safe_load((ROOT/'.github/workflows/ci.yml').read_text())
    security=yaml.safe_load((ROOT/'.github/workflows/security.yml').read_text())
    assert {ci['jobs']['ci-gate']['name'],security['jobs']['security-summary']['name']}=={'All CI Checks Passed','Security Gate'}


def test_actions_are_pinned_and_privileges_remain_limited_to_release_publish():
    for filename in ['ci.yml','security.yml','sonarqube.yml','release-images.yml']:
        workflow=yaml.safe_load((ROOT/'.github/workflows'/filename).read_text())
        assert workflow['permissions']=={'contents':'read'}
        for name,job in workflow['jobs'].items():
            assert not job.get('continue-on-error',False)
            permissions=job.get('permissions',workflow['permissions'])
            if filename=='release-images.yml' and name=='publish':
                assert permissions=={'contents':'read','actions':'read','checks':'read','packages':'write','id-token':'write'}
            elif filename=='release-images.yml' and name=='build-scan':
                assert permissions=={'contents':'read','actions':'read'}
            elif filename=='release-images.yml' and name=='valkey-core':
                assert permissions=={'contents':'read','actions':'read','id-token':'write'}  # approved packet retrieval and gate signing
            else:
                assert permissions=={'contents':'read'}
            for step in job['steps']:
                if 'uses' in step:
                    assert re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+@[0-9a-f]{40}',step['uses']),step['uses']
                    if step['uses'].startswith('actions/checkout@'):
                        assert step['with']['persist-credentials'] is False


def test_release_scan_failures_cannot_be_ignored():
    workflow=yaml.safe_load((ROOT/'.github/workflows/release-images.yml').read_text())
    build=workflow['jobs']['build-scan']
    scans=[step for step in build['steps'] if step.get('uses','').startswith('aquasecurity/trivy-action@') and step.get('with',{}).get('scanners')]
    assert len(scans)==1
    scan=scans[0]
    assert scan['with']['exit-code']=='1' and scan['with']['ignore-unfixed'] is False
    assert not scan.get('continue-on-error',False)
    assert workflow['jobs']['publish']['needs']==['build-scan']


@pytest.mark.parametrize('filename,gate_name',[('ci.yml','ci-gate'),('security.yml','security-summary')])
@pytest.mark.parametrize('status',['success','failure','cancelled','skipped','missing'])
def test_required_pr_checks_execute_real_gate_and_fail_closed(filename,gate_name,status):
    workflow=yaml.safe_load((ROOT/'.github/workflows'/filename).read_text())
    gate=workflow['jobs'][gate_name]
    assert gate['if']=='always()'
    results={name:{'result':'success'} for name in gate['needs']}
    first=gate['needs'][0]
    if status=='missing':del results[first]
    else:results[first]['result']=status
    step=next(step for step in gate['steps'] if 'run' in step)
    response=m.subprocess.run(['bash','-e','-o','pipefail','-c',step['run']],cwd=ROOT,
        env=dict(os.environ,EVENT_NAME='pull_request',COMMIT_MSG='PR [skip ci]',RESULTS=json.dumps(results)),
        capture_output=True,text=True,timeout=10)
    assert (response.returncode==0)==(status=='success'),response.stdout+response.stderr


def test_failed_signing_never_emits_release_manifest(tmp_path,monkeypatch):
    meta={'service':'postgres','image_id':'sha256:'+'b'*64,'archive_sha256':'c'*64,'sbom_sha256':'d'*64,'scan_sha256':'f'*64,'semantic_sha256':None,'local_image':'cloudforge-postgres:release'}
    (tmp_path/'scan.json').write_text(json.dumps({'Metadata':{'ImageID':meta['image_id']},'Results':[]}))
    monkeypatch.setattr(m,'artifacts',lambda *_:[(tmp_path/'image.tar',meta)])
    monkeypatch.setattr(m,'verify_release_gates',lambda *_:None)  # gate logic: tests/test_release_gates_publish.py
    controller_fixture(tmp_path,monkeypatch)
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main',
                      'RELEASE_PUBLISH_APPROVED':'true','GITHUB_REPOSITORY':'trusted/platform','GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'}.items():
        monkeypatch.setenv(key,value)
    commands=[]
    def docker(args,**kwargs):
        commands.append(args)
        if '{{.Id}}' in args:return meta['image_id']
        if args[1]=='push':return f"candidate-digest: digest: sha256:{'e'*64} size: 1234"
        if '{{json .RepoDigests}}' in args:return json.dumps(['ghcr.io/trusted/platform/postgres@sha256:'+'e'*64])
        return ''
    monkeypatch.setattr(m.subprocess,'check_output',docker)
    def reject(*args):raise m.subprocess.CalledProcessError(1,args)
    monkeypatch.setenv('GITHUB_SHA','a'*40)
    monkeypatch.setattr(m,'verify_release_environment',lambda _:None)
    monkeypatch.setattr(m,'run',lambda *args: '{}' if args[0]=='gh' else reject(*args))
    with pytest.raises(m.subprocess.CalledProcessError):m.publish(tmp_path,'a'*40,tmp_path/'images.json')
    assert not (tmp_path/'images.json').exists()
    assert next(args for args in commands if args[1]=='tag')[-1].endswith(':candidate-'+'a'*40+'-42-1')


def test_cli_selection_requires_trusted_release_coordinates(tmp_path):
    (tmp_path/'unused').write_text('{}')
    result=m.subprocess.run(['python3',str(ROOT/'scripts/release-images.py'),'--config','unused','--manifest','unused','--output',str(tmp_path/'out.json')],cwd=tmp_path,capture_output=True)
    assert result.returncode!=0 and b'Trusted --repository' in result.stderr
    assert not (tmp_path/'out.json').exists()


@pytest.mark.parametrize('value', ['../outside.json', '/etc/passwd'])
def test_cli_paths_cannot_escape_workspace(tmp_path, monkeypatch, value):
    monkeypatch.chdir(tmp_path)
    with pytest.raises(m.argparse.ArgumentTypeError): m.workspace_path(value)


def test_cli_paths_reject_symlinks_and_allow_workspace_files(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    target=tmp_path/'input.json';target.write_text('{}')
    link=tmp_path/'linked.json';link.symlink_to(target)
    with pytest.raises(m.argparse.ArgumentTypeError):m.workspace_path(link)
    assert m.workspace_path('input.json')==target
    assert m.workspace_path('new.json')==tmp_path/'new.json'


@pytest.mark.parametrize('revision', ['--all', 'a'*40+' --all', '../../escape', 'A'*40])
def test_cli_revision_rejects_command_options(revision):
    with pytest.raises(m.argparse.ArgumentTypeError):m.revision_argument(revision)


def test_changed_hosted_source_blocks_publication_before_network(tmp_path,monkeypatch):
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_REF':'refs/heads/main','RELEASE_PUBLISH_APPROVED':'true',
        'GITHUB_REPOSITORY':'trusted/platform','GITHUB_SHA':'b'*40}.items():
        monkeypatch.setenv(key,value)
    def forbidden(*args):raise AssertionError('Network command before source validation')
    monkeypatch.setattr(m,'run',forbidden)
    with pytest.raises(ValueError,match='hosted source'):
        m.publish(tmp_path,'a'*40,tmp_path/'images.json')


def test_scan_hash_identity_and_high_findings_cannot_be_replaced(tmp_path):
    test_all_scanned_artifacts_are_bound_before_publish(tmp_path)
    # Restore the deliberate archive mutation from the shared artifact fixture.
    (tmp_path/'image-postgres/image.tar').write_bytes(b'fixture')
    folder=tmp_path/'image-postgres'
    meta=json.loads((folder/'metadata.json').read_bytes())
    for report in [dict(Metadata={'ImageID':'sha256:'+'f'*64},Results=[]),
                   dict(Metadata={'ImageID':meta['image_id']},Results=[{'Vulnerabilities':[{'Severity':'HIGH'}]}])]:
        (folder/'scan.json').write_text(json.dumps(report))
        meta['scan_sha256']=hashlib.sha256((folder/'scan.json').read_bytes()).hexdigest()
        (folder/'metadata.json').write_text(json.dumps(meta))
        with pytest.raises(ValueError):m.artifacts(tmp_path,'a'*40)


def test_semantic_binding_not_replaceable_after_signing(monkeypatch):
    manifest=release_fixture();manifest['semantic_binding']=base64.b64encode(b'{}').decode()
    def forbidden(*args):raise AssertionError('Contract rejected before verification network')
    monkeypatch.setattr(m,'run',forbidden)
    with pytest.raises(ValueError,match='Semantic contract'):
        m.verify_manifest(manifest,'trusted/platform','a'*40,'42','1')


def test_contract_consumer_requires_hash_signature_and_exact_source(tmp_path,monkeypatch):
    path=tmp_path/'release-contract.json';path.write_text(json.dumps(release_fixture()))
    expected=hashlib.sha256(path.read_bytes()).hexdigest();calls=[]
    monkeypatch.setattr(m,'run',lambda *args:calls.append(args))
    assert m.verify_contract(path,tmp_path/'bundle.json',expected,'trusted/platform','a'*40)==release_fixture()
    assert len(calls)==1 and calls[0][:2]==('cosign','verify-blob')
    assert calls[0][calls[0].index('--certificate-github-workflow-sha')+1]=='a'*40
    for digest,revision in [('f'*64,'a'*40),(expected,'b'*40),(None,'a'*40)]:
        with pytest.raises(ValueError):m.verify_contract(path,tmp_path/'bundle.json',digest,'trusted/platform',revision)
    def reject(*args):raise m.subprocess.CalledProcessError(1,args)
    monkeypatch.setattr(m,'run',reject)
    with pytest.raises(m.subprocess.CalledProcessError):
        m.verify_contract(path,tmp_path/'bundle.json',expected,'trusted/platform','a'*40)


def test_contract_signature_verifies_the_hashed_snapshot_not_a_changed_input(tmp_path,monkeypatch):
    contract=tmp_path/'contract.json';original=json.dumps(release_fixture()).encode()
    contract.write_bytes(original)
    def verify(*args):
        contract.write_text('{}')
        assert Path(args[-1])!=contract
        assert Path(args[-1]).read_bytes()==original
    monkeypatch.setattr(m,'run',verify)
    assert m.verify_contract(contract,tmp_path/'bundle',hashlib.sha256(original).hexdigest(),
                             'trusted/platform','a'*40)==release_fixture()


def test_cli_refuses_image_selection_without_authenticated_contract(tmp_path):
    (tmp_path/'config.json').write_text('{}');(tmp_path/'images.json').write_text('{}')
    result=m.subprocess.run(['python3',str(ROOT/'scripts/release-images.py'),
        '--config','config.json','--manifest','images.json','--repository','trusted/platform',
        '--revision','a'*40,'--run-id','42','--run-attempt','1','--output','out.json'],
        cwd=tmp_path,capture_output=True,text=True,timeout=10)
    assert result.returncode!=0 and '--contract-file' in result.stderr
    assert not (tmp_path/'out.json').exists()


@pytest.mark.parametrize('reject_contract',[False,True])
def test_canonical_output_requires_combined_contract_signature(tmp_path,monkeypatch,reject_contract):
    test_all_scanned_artifacts_are_bound_before_publish(tmp_path)
    (tmp_path/'image-postgres/image.tar').write_bytes(b'fixture')
    monkeypatch.setattr(m,'verify_release_gates',lambda *_:None)  # gate logic: tests/test_release_gates_publish.py
    controller_fixture(tmp_path,monkeypatch)
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_REF':'refs/heads/main','RELEASE_PUBLISH_APPROVED':'true','GITHUB_SHA':'a'*40,
        'GITHUB_REPOSITORY':'trusted/platform','GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'}.items():
        monkeypatch.setenv(key,value)
    environment=dict(name='release',can_admins_bypass=False,
        deployment_branch_policy=dict(protected_branches=True,custom_branch_policies=False),
        protection_rules=[dict(type='required_reviewers',prevent_self_review=True,
                              reviewers=[dict(type='User',reviewer=dict(id=123))])])
    calls=[]
    def command(*args):
        calls.append(args)
        if args[0]=='gh':return json.dumps(environment)
        if reject_contract and args[:2]==('cosign','verify-blob'):
            raise m.subprocess.CalledProcessError(1,args)
        return ''
    def docker(args,**kwargs):
        assert args[0]=='docker'
        if '{{.Id}}' in args:return 'sha256:'+'b'*64
        if args[1]=='push':return f"candidate: digest: sha256:{'e'*64} size: 1234"
        if '{{json .RepoDigests}}' in args:
            return json.dumps([args[3].rsplit(':',1)[0]+'@sha256:'+'e'*64])
        return ''
    monkeypatch.setattr(m,'run',command)
    monkeypatch.setattr(m.subprocess,'check_output',docker)
    # This test isolates final contract emission; cryptographic image-claim checks
    # are exercised independently by test_exact_signed_claims_and_json_stream_verify.
    monkeypatch.setattr(m,'verify_manifest',lambda *args:None)
    output=tmp_path/'images.json'
    if reject_contract:
        with pytest.raises(m.subprocess.CalledProcessError):m.publish(tmp_path,'a'*40,output)
        assert not output.exists()
    else:
        m.publish(tmp_path,'a'*40,output)
        assert output.read_bytes()==(tmp_path/'release-contract.json').read_bytes()
        assert len(json.loads(output.read_bytes())['images'])==9
    assert any(args[:2]==('cosign','verify-blob') for args in calls)


def test_publish_selects_exact_pushed_digest_not_previous_build(tmp_path,monkeypatch):
    meta={'service':'postgres','image_id':'sha256:'+'b'*64,'archive_sha256':'c'*64,'sbom_sha256':'d'*64,'scan_sha256':'f'*64,'semantic_sha256':None,'local_image':'cloudforge-postgres:release'}
    (tmp_path/'scan.json').write_text(json.dumps({'Metadata':{'ImageID':meta['image_id']},'Results':[]}))
    monkeypatch.setattr(m,'artifacts',lambda *_:[(tmp_path/'image.tar',meta)])
    monkeypatch.setattr(m,'verify_release_environment',lambda _:None)
    monkeypatch.setattr(m,'verify_manifest',lambda *_:None)
    (tmp_path/'image-aiops-rag').mkdir(); (tmp_path/'image-aiops-rag/semantic.json').write_text('{}')
    for key,value in {'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch',
        'GITHUB_REF':'refs/heads/main','RELEASE_PUBLISH_APPROVED':'true','GITHUB_SHA':'a'*40,
        'GITHUB_REPOSITORY':'trusted/platform','GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'}.items():
        monkeypatch.setenv(key,value)
    signed=[]
    monkeypatch.setattr(m,'run',lambda *args: '{}' if args[0]=='gh' else signed.append(args))
    def docker(args,**kwargs):
        if '{{.Id}}' in args:return meta['image_id']
        if args[1]=='push':return f"candidate: digest: sha256:{'e'*64} size: 42"
        if '{{json .RepoDigests}}' in args:
            repo=args[3].rsplit(':',1)[0]
            return json.dumps([repo+'@sha256:'+'1'*64, repo+'@sha256:'+'e'*64])
        return ''
    monkeypatch.setattr(m.subprocess,'check_output',docker)
    output=tmp_path/'images.json'
    m.publish(tmp_path,'a'*40,output)
    expected='ghcr.io/trusted/platform/postgres@sha256:'+'e'*64
    assert json.loads(output.read_text())['images']['postgres']==expected
    assert ('cosign','sign','--yes',expected) in signed
    # Reject when push output omits or mismatches the published digest.
    monkeypatch.setattr(m.subprocess,'check_output',lambda args,**k: meta['image_id'] if '{{.Id}}' in args else (json.dumps(['ghcr.io/trusted/platform/postgres@sha256:'+'1'*64]) if '{{json .RepoDigests}}' in args else ''))
    with pytest.raises(ValueError,match='Published registry digest unavailable'):
        m.publish(tmp_path,'a'*40,tmp_path/'images2.json')


def test_trivy_artifact_preserves_findings_without_credential_text():
    import runpy
    redact=runpy.run_path(str(ROOT/'scripts/redact-trivy-report.py'))['redact']
    result=redact({'Metadata':{'ImageID':'test','ImageConfig':{'Env':['fixture-sensitive-value']}},
        'Results':[{'Target':'test','Secrets':[{'RuleID':'test-rule','Severity':'HIGH',
            'Match':'fixture-sensitive-value','Code':{'Lines':['fixture-sensitive-value']}}],
            'Vulnerabilities':[{'VulnerabilityID':'CVE-example','Severity':'HIGH'}]}]})
    assert result['Metadata']=={'ImageID':'test'}
    assert result['Results'][0]['Secrets']==[{'RuleID':'test-rule','Severity':'HIGH'}]
    assert result['Results'][0]['Vulnerabilities'][0]['VulnerabilityID']=='CVE-example'
    assert 'fixture-sensitive-value' not in json.dumps(result)


def test_saved_layer_inspection_detects_secret_removed_in_later_layer(tmp_path):
    import io
    import runpy
    import tarfile

    scanner = runpy.run_path(str(ROOT/'scripts/check-image-credential-layers.py'))

    def add(archive, name, data):
        member = tarfile.TarInfo(name)
        member.size = len(data)
        archive.addfile(member, io.BytesIO(data))

    def layer(name, value):
        output = io.BytesIO()
        with tarfile.open(fileobj=output, mode='w') as archive:
            add(archive, name, value)
        return output.getvalue()

    archive = tmp_path/'image.tar'
    with tarfile.open(archive, 'w') as image:
        add(image, 'manifest.json', b'[{"Config":"config.json","Layers":["first.tar","second.tar"]}]')
        add(image, 'config.json', b'{"config":{"Env":["PORT=8080"]}}')
        add(image, 'first.tar', layer('app/.env', b'fixture'))
        add(image, 'second.tar', layer('app/.wh..env', b''))
    assert scanner['scan'](archive, m.image_config_sha256) == {'layers_checked':2,'credential_findings':1}
