"""Synthetic packaging regressions; never download or execute a model/provider."""
import hashlib
import importlib.util
import json
from pathlib import Path
import runpy
import pytest
import yaml

ROOT=Path(__file__).resolve().parents[1]
pack=runpy.run_path(str(ROOT/'scripts/package-semantic-release.py'))
startup=runpy.run_path(str(ROOT/'services/aiops-service/app/semantic_startup.py'))


def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()


def runtime(tmp_path):
    config=dict(AI_EMBEDDING_MODE='pretrained-onnx',AI_EMBEDDING_ARTIFACT_DIR='/semantic/model',
        AI_KNOWLEDGE_DIR='/semantic/corpus',AI_KNOWLEDGE_INDEX_FILE='/semantic/index.json',
        AI_EMBEDDING_MANIFEST_SHA256='a'*64,AI_KNOWLEDGE_MANIFEST_SHA256='b'*64,
        AI_KNOWLEDGE_INDEX_SHA256='c'*64)
    (tmp_path/'runtime.json').write_text(json.dumps(config))
    return config


def test_startup_contract_without_network_or_model(tmp_path,monkeypatch):
    config=runtime(tmp_path)
    for key in config:monkeypatch.delenv(key,raising=False)
    monkeypatch.setenv('SEMANTIC_RUNTIME_SHA256',digest(tmp_path/'runtime.json'))
    assert startup['configure'](tmp_path)==config
    assert __import__('os').environ['HF_HUB_OFFLINE']=='1'


def test_semantic_listener_uses_concrete_container_and_loopback_addresses(monkeypatch):
    monkeypatch.setattr(startup["socket"], "gethostbyname", lambda _: "192.0.2.10")
    assert startup["listener_addresses"]() == ("127.0.0.1", "192.0.2.10")
    monkeypatch.setattr(startup["socket"], "gethostbyname", lambda _: "0.0.0.0")
    with pytest.raises(ValueError, match="concrete container address"):
        startup["listener_addresses"]()


@pytest.mark.parametrize('failure',['missing','corrupt','override','fallback','paths'])
def test_semantic_startup_rejects_missing_corrupt_or_substitution(tmp_path,monkeypatch,failure):
    config=runtime(tmp_path)
    for key in config:monkeypatch.delenv(key,raising=False)
    if failure=='fallback':config['AI_EMBEDDING_MODE']='concept-v1'
    if failure=='paths':config['AI_KNOWLEDGE_DIR']='/tmp/other'
    (tmp_path/'runtime.json').write_text(json.dumps(config))
    monkeypatch.setenv('SEMANTIC_RUNTIME_SHA256',digest(tmp_path/'runtime.json'))
    if failure=='corrupt':(tmp_path/'runtime.json').write_text('{}')
    if failure=='missing':(tmp_path/'runtime.json').unlink()
    if failure=='override':monkeypatch.setenv('AI_EMBEDDING_MODE','concept-v1')
    with pytest.raises((ValueError,FileNotFoundError)):startup['configure'](tmp_path)


def test_unapproved_archive_cannot_extract(tmp_path):
    archive=tmp_path/'candidate.tar.gz';archive.write_bytes(b'not a model')
    with pytest.raises(ValueError,match='corrupt'):
        pack['prepare'](archive,tmp_path/'out','a'*40)
    assert not (tmp_path/'out').exists()


def test_complete_image_and_migration_mapping():
    release=runpy.run_path(str(ROOT/'scripts/release-images.py'))
    images={name:'ghcr.io/example/repo/'+name+'@sha256:'+'a'*64 for name in release['SERVICES']}
    config=release['select_images']({},dict(images=images,revision='b'*40,controller_images={name:f'ghcr.io/example/repo/{name}@sha256:'+'a'*64 for name in release['CONTROLLER_IMAGES']}))
    assert config['images']['aiops-service']==images['aiops-rag']
    assert config['migration_images']['aiops-service']==images['aiops-service']
    assert config['inference_image']==images['inference-worker']
    matrix=yaml.safe_load((ROOT/'.github/workflows/release-images.yml').read_text())['jobs']['build-scan']['strategy']['matrix']['include']
    assert {entry['name'] for entry in matrix}==release['SERVICES']
    assert len(images)==9


def test_inference_image_has_no_semantic_or_knowledge_context():
    source=(ROOT/'services/aiops-service/Dockerfile.inference').read_text()
    assert 'rag_artifacts' not in source and 'COPY knowledge' not in source
    spec=yaml.safe_load_all((ROOT/'deploy/kubernetes/inference/workload.yaml').read_text())
    deployment=next(d for d in spec if d['kind']=='Deployment')
    container=deployment['spec']['template']['spec']['containers'][0]
    assert next(v['value'] for v in container['env'] if v['name']=='AI_PROVIDER')=='disabled'
    rag=(ROOT/'services/aiops-service/Dockerfile.rag').read_text()
    assert 'USER 10001:10001' in rag and '--no-index' in rag and '--require-hashes' in rag
    assert 'app.semantic_startup' in rag


def test_candidate_inner_bindings_and_corruption(tmp_path):
    import shutil
    lock=json.loads((ROOT/'ci/integration-acquisition.json').read_bytes())
    (tmp_path/'model').mkdir();(tmp_path/'wheels').mkdir();(tmp_path/'corpus').mkdir()
    pins={}
    for name in ['model.onnx','tokenizer.json','LICENSE']:
        path=tmp_path/'model'/name;path.write_bytes(('nonfunctional synthetic '+name).encode())
        pins[name]=digest(path);lock['semantic']['preparation']['files'][name]['sha256']=pins[name]
    (tmp_path/'model/manifest.json').write_text(json.dumps(dict(files=pins,
        model_id=lock['semantic']['preparation']['model_id'],revision=lock['semantic']['preparation']['revision'])))
    source=json.loads((ROOT/'ci/semantic-corpus/source-manifest.json').read_bytes())
    for name in source['files']:
        dest=tmp_path/'corpus'/name;dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(ROOT/'ci/semantic-corpus'/name,dest)
    (tmp_path/'corpus/manifest.json').write_text(json.dumps(dict(schema_version=2,
        documents={name:{'sha256':value} for name,value in source['files'].items()})))
    (tmp_path/'wheels/requirements-embeddings.lock').write_text('# synthetic fixture, never installed')
    config=dict(AI_EMBEDDING_MODE='pretrained-onnx',AIOPS_GLIBC_BASE=lock['semantic']['glibc_base'])
    config['AI_EMBEDDING_MANIFEST_SHA256']=digest(tmp_path/'model/manifest.json')
    (tmp_path/'index.json').write_text(json.dumps(dict(model_manifest_sha256=config['AI_EMBEDDING_MANIFEST_SHA256'])))
    for key,name in {'RAG_EMBEDDING_LOCK_SHA256':'wheels/requirements-embeddings.lock',
        'AI_KNOWLEDGE_MANIFEST_SHA256':'corpus/manifest.json','AI_KNOWLEDGE_INDEX_SHA256':'index.json'}.items():
        config[key]=digest(tmp_path/name)
    (tmp_path/'configuration.json').write_text(json.dumps(config))
    (tmp_path/'provenance.json').write_text(json.dumps(dict(source_sha='a'*40,
        repository='sufiyannadeem/cloudforge-ai',acquisition_lock_sha256=digest(ROOT/'ci/integration-acquisition.json'),
        corpus_source_sha256=lock['semantic']['preparation']['corpus_source_sha256'])))
    assert pack['validate'](tmp_path,lock,'a'*40)==config
    # A previously approved configuration cannot authorize the replacement base.
    stale=dict(config, AIOPS_GLIBC_BASE=(
        'mcr.microsoft.com/azurelinux/distroless/python@sha256:'
        '6a7114c0debbe0b58718c7040f7cc2b02245c7a526f7f581d8b3292941a57d4f'))
    (tmp_path/'configuration.json').write_text(json.dumps(stale))
    with pytest.raises(ValueError,match='Pretrained glibc profile'):
        pack['validate'](tmp_path,lock,'a'*40)
    (tmp_path/'configuration.json').write_text(json.dumps(config))
    with pytest.raises(ValueError):pack['validate'](tmp_path,lock,'b'*40)
    (tmp_path/'model/model.onnx').write_bytes(b'corrupt')
    with pytest.raises(ValueError,match='Model source'):pack['validate'](tmp_path,lock,'a'*40)


def test_failed_raw_scan_is_retained_without_weakening_the_gate():
    job=yaml.safe_load((ROOT/'.github/workflows/release-images.yml').read_text())['jobs']['build-scan']
    scan=next(step for step in job['steps'] if step.get('with',{}).get('scanners')=='vuln,secret,misconfig')
    assert scan['with']['exit-code']=='1' and scan['with']['severity']=='HIGH,CRITICAL'
    assert scan.get('continue-on-error') is not True
    retained=next(step for step in job['steps'] if step.get('with',{}).get('path')=='scan.json')
    assert retained['if']=='always()'
    assert retained['with']['name'].startswith('raw-image-scan-')
    assert job['steps'].index(scan)<job['steps'].index(retained)


def test_rag_distroless_base_and_reused_lock_checks(tmp_path):
    lock=json.loads((ROOT/'ci/integration-acquisition.json').read_bytes())
    # Official 20261128 linux/amd64 manifest: both OpenSSL RPMs are 3.3.7-9.azl3.
    # Reverting to the previous base reintroduces CVE-2026-107493.
    assert lock['semantic']['glibc_base'] == (
        'mcr.microsoft.com/azurelinux/distroless/python@sha256:'
        '5e67aa0fbda77597bb8c7f13ca909d8b998c7d92886ad5eef91ee0b5ddad2fc9')
    rag=(ROOT/'services/aiops-service/Dockerfile.rag').read_text()
    assert 'mcr.microsoft.com/azurelinux/base/python:3.12@sha256:' in rag
    assert 'ARG AIOPS_GLIBC_BASE\nFROM ${AIOPS_GLIBC_BASE}' in rag
    prep=runpy.run_path(str(ROOT/'scripts/ci/prepare-semantic-artifacts.py'))
    bad_lock=tmp_path/'bad.lock'; bad_lock.write_text('fastapi==0.0.1\n')
    with pytest.raises(ValueError,match='Reused lock missing'):
        prep['_verify_reused_lock'](bad_lock, ROOT/'services/aiops-service/requirements-embeddings.txt')
    good_archive=tmp_path/'cand.tar.gz'; good_archive.write_bytes(b'not-a-tar')
    with pytest.raises(ValueError,match='corrupt'):
        pack['prepare'](good_archive,tmp_path/'out','a'*40,'f'*64)
