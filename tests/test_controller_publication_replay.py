"""Whole publisher replay. Real gate/file/RSA/provenance logic; Docker/GH/Sigstore I/O intercepted."""
import base64
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import subprocess
import time
from datetime import datetime, timedelta, timezone
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

ROOT=Path(__file__).resolve().parents[1]
REPO='sufiyannadeem/cloudforge-ai';REV='a'*40

def load_fixture():
    spec=importlib.util.spec_from_file_location('gate_fixture',ROOT/'tests/test_release_gates_publish.py')
    fixture=importlib.util.module_from_spec(spec);spec.loader.exec_module(fixture);return fixture


@pytest.mark.parametrize('profile',['portfolio','enterprise'])
@pytest.mark.parametrize('attack',[None,'db-receipt','loaded-image','chart-pin','gate-signature','registry-digest'])
def test_entire_controller_publication(tmp_path,monkeypatch,profile,attack):
    f=load_fixture();f.cosign.__wrapped__(monkeypatch,tmp_path)
    mod=f.M;g=f.G
    publisher=runpy.run_path(str(ROOT/'scripts/ci/release_controllers.py'))
    original_runpy=runpy.run_path
    def modules(path,*args,**kwargs):
        if Path(path)==ROOT/'scripts/release-images.py':return mod
        return original_runpy(path,*args,**kwargs)
    monkeypatch.setattr(runpy,'run_path',modules)
    key=rsa.generate_private_key(public_exponent=65537,key_size=2048)
    pem=key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo).strip()
    pin=hashlib.sha256(pem).hexdigest()
    def signed(statement):
        data=json.dumps(statement,sort_keys=True,separators=(',',':')).encode()
        return {'statement':statement,'signature':key.sign(data,padding.PKCS1v15(),hashes.SHA256()).hex()}
    now=int(time.time())
    approval=signed({'repository':REPO,'revision':REV,'owner_id':'1234','run_id':'42','run_attempt':'1',
        'scope':'synthetic-portfolio-only','independent_review':False,'customer_data':False,'external_ai':False,
        'issued_at':now-1,'expires_at':now+3500})
    stmt={'schema_version':1,'repository':REPO,'owner_id':'1234','purpose':'argocd-helm-chart-trust-enrollment',
        'chart_name':'argo-cd','chart_version':'10.20.0','chart_sha256':'1'*64,'chart_bytes':1,
        'provenance_sha256':'2'*64,'provenance_bytes':1,'pgp_key_sha256':'3'*64,
        'pgp_fingerprint':'4'*40,'pgp_uid':'Synthetic fixture'}
    enrollment=signed(stmt)
    chart=original_runpy(str(ROOT/'deploy/release/valkey-core/verify_chart_trust.py'))
    trusted=chart['verify_owner_chart_enrollment'](enrollment,pem,pin,REPO)
    chart_receipt={'gate':'argocd_helm_chart_trust','status':'PASS','enrollment_sha256':trusted['enrollment_sha256'],
                   **{k:stmt[k] for k in ['chart_sha256','provenance_sha256','pgp_fingerprint','pgp_key_sha256']}}
    env={'GITHUB_ACTIONS':'true','GITHUB_EVENT_NAME':'workflow_dispatch','GITHUB_REF':'refs/heads/main',
         'RELEASE_PUBLISH_APPROVED':'true','CI_CONTROLLER_ZERO_CASH_VERIFIED':'true','GITHUB_REPOSITORY':REPO,
         'GITHUB_SHA':REV,'GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1','RELEASE_PUBLICATION_PROFILE':profile,
         'GITHUB_REPOSITORY_OWNER_ID':'1234','GITHUB_ACTOR_ID':'1234','GITHUB_ACTOR':'sufiyannadeem',
         'GITHUB_TRIGGERING_ACTOR':'sufiyannadeem','PORTFOLIO_PUBLICATION_PUBLIC_KEY':pem.decode(),
         'PORTFOLIO_PUBLICATION_KEY_SHA256':pin,'PORTFOLIO_PUBLICATION_APPROVAL':json.dumps(approval),
         'ARGOCD_CHART_TRUST_PUBLIC_KEY':pem.decode(),'ARGOCD_CHART_TRUST_KEY_SHA256':pin,
         'ARGOCD_CHART_TRUST_ENROLLMENT':json.dumps(enrollment),'RUNNER_TEMP':str(tmp_path)}
    if attack=='chart-pin':env['ARGOCD_CHART_TRUST_KEY_SHA256']='0'*64
    for k,v in env.items():monkeypatch.setenv(k,v)
    raw=copy.deepcopy(f.RAWS)
    raw['argocd_manifests_reviewed']['argocd-chart-trust.json']=json.dumps(chart_receipt)
    moment=datetime.now(timezone.utc);metadata={'Version':2,'UpdatedAt':(moment-timedelta(hours=1)).isoformat(),
         'NextUpdate':(moment+timedelta(hours=23)).isoformat(),'DownloadedAt':(moment-timedelta(seconds=2)).isoformat()}
    metadata_bytes=json.dumps(metadata).encode();metadata_sha=hashlib.sha256(metadata_bytes).hexdigest()
    receipt={'violations':[],'checked_at':moment.isoformat(),'metadata':metadata,'metadata_sha256':metadata_sha,
             'run_started_at':(moment-timedelta(seconds=5)).isoformat(),'scans':{}}
    layers=['sha256:'+'d'*64]
    for service,name in [('valkey-core','valkey_image_scan'),('argocd','argocd_image_scan')]:
        filename='valkey-core-scan.json' if service=='valkey-core' else 'argocd-image-scan.json'
        scan=json.loads(raw[name][filename]);scan['Metadata']['DiffIDs']=layers;raw[name][filename]=json.dumps(scan)
        receipt['scans'][filename]={'sha256':hashlib.sha256(raw[name][filename].encode()).hexdigest(),
                                   'image_id':scan['Metadata']['ImageID'],'db_metadata_sha256':metadata_sha}
    if attack=='db-receipt':receipt['metadata']={}
    raw['vulnerability_intelligence']={'trivy-db-metadata.json':metadata_bytes.decode(),
                                     'vulnerability-intelligence.json':json.dumps(receipt)}
    artifacts=tmp_path/'controller-artifacts';artifacts.mkdir();gates=artifacts/'release-gates';source=tmp_path/'raw-source';source.mkdir()
    for name in g['REQUIRED']:
        paths=[]
        for filename,data in raw[name].items():
            p=source/filename;p.write_text(data);paths.append(p)
        image=f.IMG if name in mod['IMAGE_BOUND_GATES'] else f.ARGO_IMG if name=='argocd_image_scan' else None
        g['record'](gates,name,REV,None,paths,image,{'GITHUB_REPOSITORY':REPO,'GITHUB_RUN_ID':'42','GITHUB_RUN_ATTEMPT':'1'},workflow_file='release-controllers.yml')
    g['index'](gates,REV);(gates/'release-gates.sigstore.json').write_text('{}')
    config={'Env':['SYNTHETIC=fixture']};metas={};tags={};attestations={};calls=[]
    for service,image in [('valkey-core',f.IMG),('argocd',f.ARGO_IMG)]:
        folder=artifacts/('image-'+service);folder.mkdir();archive=folder/'image.tar';archive.write_bytes(('synthetic archive '+service).encode())
        meta={'service':service,'revision':REV,'local_image':'cloudforge-'+service+':release','image_id':image,
              'config_sha256':mod['image_config_sha256'](config),'layers':layers,'archive_sha256':hashlib.sha256(archive.read_bytes()).hexdigest()}
        (folder/'metadata.json').write_text(json.dumps(meta));metas[meta['local_image']]=meta;metas[image]=meta
    def docker(command,**kwargs):
        calls.append(command);assert command[0]=='docker'
        if command[1]=='load':return ''
        if command[1]=='tag':tags[command[3]]=command[2];return ''
        if command[1]=='push':return 'digest: sha256:'+('1' if '/valkey-core:' in command[2] else '2')*64
        assert command[1:3]==['image','inspect'];ref=command[3];form=command[-1]
        if form=='{{json .RepoDigests}}':
            digest=('1' if '/valkey-core:' in ref else '2')*64
            if attack=='registry-digest':digest='0'*64
            return json.dumps([ref.split(':')[0]+'@sha256:'+digest])
        if form=='{{.Id}}':return 'sha256:'+'0'*64 if attack=='loaded-image' else metas[ref]['image_id']
        if form=='{{json .Config}}':return json.dumps(config)
        if form=='{{json .RootFS.Layers}}':return json.dumps(layers)
        raise AssertionError(command)
    def external(*command):
        calls.append(list(command))
        if command[:2]==('gh','api'):
            if '/rules/branches/main' in command[2]:return json.dumps([{'type':'pull_request'},{'type':'required_status_checks','parameters':{'required_status_checks':[{'context':'Security Gate'},{'context':'All CI Checks Passed'}]}}])
            if '/rulesets/' in command[2]:return json.dumps({'enforcement':'active','rules':[{'type':'pull_request'},{'type':'required_status_checks','parameters':{'required_status_checks':[{'context':'Security Gate'},{'context':'All CI Checks Passed'}]}}]})
            assert '/environments/' in command[2]
            return json.dumps({'name':'release-portfolio' if profile=='portfolio' else 'release','can_admins_bypass':False,
                'deployment_branch_policy':{'protected_branches':True,'custom_branch_policies':False},
                'protection_rules':[] if profile=='portfolio' else [{'type':'required_reviewers','prevent_self_review':True,'reviewers':[{'type':'User','reviewer':{'id':42}}]}]})
        assert command[0]=='cosign'
        if command[1]=='verify-blob' and attack=='gate-signature':raise ValueError('synthetic rejected signature')
        if command[1]=='attest':attestations[command[-1]]=json.loads(Path(command[command.index('--predicate')+1]).read_text())
        if command[1]=='verify-attestation':
            ref=command[-1];name,digest=ref.split('@sha256:')
            statement={'_type':'https://in-toto.io/Statement/v1','predicateType':mod['PREDICATE'],'predicate':attestations[ref],'subject':[{'name':name,'digest':{'sha256':digest}}]}
            return json.dumps({'payload':base64.b64encode(json.dumps(statement).encode()).decode()})
        if command[1]=='sign-blob':Path(command[command.index('--bundle')+1]).write_text('synthetic signature boundary')
        return ''
    monkeypatch.setitem(mod['verify_release_gates'].__globals__,'run',external);mod['run']=external
    monkeypatch.setattr(publisher['_load_and_verify_docker_image'],'__defaults__',(docker,))
    monkeypatch.setattr(subprocess,'check_output',docker)
    output=tmp_path/'controller-images.json'
    if attack:
        with pytest.raises((ValueError,KeyError)):publisher['publish_controllers'](artifacts,REV,output)
        assert not output.exists()
        if attack!='registry-digest':assert not any(c[:2]==['docker','push'] for c in calls)
    else:
        publisher['publish_controllers'](artifacts,REV,output)
        contract=json.loads(output.read_text());assert set(contract['controller_images'])=={'valkey-core','argocd'}
        assert len([c for c in calls if c[:2]==['docker','push']])==2
        assert len([c for c in calls if c[:2]==['cosign','verify-attestation']])==2
        assert (artifacts/'controller-contract.sigstore.json').exists()
