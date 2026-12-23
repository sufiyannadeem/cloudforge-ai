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


def test_rag_expat_rpm_overlay_pins_and_negative_controls(tmp_path):
    patch_dir = ROOT / 'services/aiops-service/os-patches'
    overlay = runpy.run_path(str(patch_dir / 'apply-rpm-overlay.py'))
    expected = {
        'expat-2.10.0-3.azl3.x86_64.rpm': 'f8099df7f180c0c075ab5f29246e29809083b5b1f1f583ab14c14434ad8c268b',
        'expat-libs-2.10.0-3.azl3.x86_64.rpm': 'e9d1e19ddcfc9866ab306fa59f54ca99f70919c8e2ceed4ae855b593a005ca94',
        'libgcc-13.2.0-8.azl3.x86_64.rpm': 'bdc9db5969e25c81a40c83751da638724f3be124c2cb1171b5b89c833b8289fb',
        'libpcre2-16-0-10.49-1.azl3.x86_64.rpm': '8f013f53a20ca0846b6b15bcb08f6dc85de32d874b3b4bcd2e05d1302eaae796',
        'libpcre2-32-0-10.49-1.azl3.x86_64.rpm': '89a2d54a373174f18b0adfb371e65e7c5241c2e25e83f00fbffec4537b576a87',
        'libpcre2-8-0-10.49-1.azl3.x86_64.rpm': 'b5d915dfdbbda481836313f5a7e2b6eb27605b1f76c6f004209db4cdcf71f94f',
        'libpcre2-posix2-10.49-1.azl3.x86_64.rpm': '8d1da4edc40f89851b31efdcc28758423cab87e95494bdb306a7dce7829b15c5',
        'libstdc++-13.2.0-8.azl3.x86_64.rpm': '0da89ba505fccf527bb7c9e5b25ec11e9c73a9812d5c1b29e08c89e532121040',
        'pcre2-10.49-1.azl3.x86_64.rpm': '338933bfb114f8c61e0ae315a2588b678041e804a1edaaa33227cc75f85b73dc',
        'pcre2-tools-10.49-1.azl3.x86_64.rpm': 'af352678f563229d5f5739e7c216ab9e30e717bec016196af1e8b11957633215',
    }
    rpms = overlay['verify_checksums'](patch_dir)
    assert {p.name: digest(p) for p in rpms} == expected

    rag = (ROOT / 'services/aiops-service/Dockerfile.rag').read_text()
    assert 'FROM ${AIOPS_GLIBC_BASE} AS runtime_base' in rag
    assert 'COPY os-patches /opt/os-patches' in rag
    assert 'python3 /opt/os-patches/apply-rpm-overlay.py' in rag
    assert '/tmp/os-patches' not in rag and '/tmp/rpmmanifest' not in rag
    for expected_hash in (
        'c1df07f457653de68734f3ad45a7d23c647987908138743e19c5df71b914e9db',
        '06ea11813a786b3d68b8f34d641f95a1b2c72fc0bc3f89917d8122d479869228',
        'd957f41a32c4bfd56d9bc50e7a82698fd44c07406ee07dc5613a989fd879e3a0',
        'b741060d2799c85059ff3a442432c9f04b62bdf473c560de3c8be86726c80390',
        '73170a651951f42d71f54b7fa610bdb0193f6ddd3a117bdb04b869e3465e9aab',
        '5c78fc93b65379710fbed705a016c812bbde10b15b82c004f7d4762e1d21c3e7',
        'a9970a7ba2f0e0a1fb9c6d1692f7980472d4a7edef86599465ad2e883cfbe337',
        '52f528f578df8c48a3372a2f41cbf841214f4a05073299308e813d4a54ec2b23',
        'be9e175676778f57dc799a402d040a4305d22ef7870f5dfa8d1c69de1551b5c4',
        '254428eaab600b373053bb50dfd9e7c6ce690495b27891860b93117e3af73e95',
    ):
        assert expected_hash in rag
    assert "'expat':'2.10.0-3.azl3'" in rag and "'expat-libs':'2.10.0-3.azl3'" in rag
    assert "'libgcc':'13.2.0-8.azl3'" in rag and "'libstdc++':'13.2.0-8.azl3'" in rag
    for pkg in ('pcre2', 'pcre2-tools', 'libpcre2-8-0', 'libpcre2-16-0', 'libpcre2-32-0', 'libpcre2-posix2'):
        assert f"'{pkg}':'10.49-1.azl3'" in rag

    # Ensure protected directory enforcement passes 0700 and rejects writable/symlink dirs.
    sec_dir = tmp_path / 'sec-dir'
    sec_dir.mkdir()
    sec_dir.chmod(0o700)
    overlay['ensure_protected_dir'](sec_dir)
    sec_dir.chmod(0o775)
    with pytest.raises(RuntimeError, match='not be group or world writable'):
        overlay['ensure_protected_dir'](sec_dir)
    link_dir = tmp_path / 'link-dir'
    link_dir.symlink_to(sec_dir)
    with pytest.raises(RuntimeError, match='missing or symlinked'):
        overlay['ensure_protected_dir'](link_dir)

    # Negative controls: tampered RPM, duplicate entry, and unexpected RPM file on disk.
    bad_dir = tmp_path / 'bad-patches'
    bad_dir.mkdir()
    for name in expected:
        (bad_dir / name).write_bytes(b'tampered-rpm')
    (bad_dir / 'SHA256SUMS').write_text((patch_dir / 'SHA256SUMS').read_text())
    with pytest.raises(RuntimeError, match='Checksum mismatch'):
        overlay['verify_checksums'](bad_dir)

    extra_dir = tmp_path / 'extra-patches'
    extra_dir.mkdir()
    for p in rpms:
        (extra_dir / p.name).write_bytes(p.read_bytes())
    (extra_dir / 'rogue.rpm').write_bytes(b'rogue')
    (extra_dir / 'SHA256SUMS').write_text((patch_dir / 'SHA256SUMS').read_text())
    with pytest.raises(RuntimeError, match='Unexpected or missing RPM'):
        overlay['verify_checksums'](extra_dir)

    dup_dir = tmp_path / 'dup-patches'
    dup_dir.mkdir()
    for p in rpms:
        (dup_dir / p.name).write_bytes(p.read_bytes())
    first_line = (patch_dir / 'SHA256SUMS').read_text().splitlines()[0]
    (dup_dir / 'SHA256SUMS').write_text((patch_dir / 'SHA256SUMS').read_text() + first_line + '\n')
    with pytest.raises(RuntimeError, match='Duplicate SHA256SUMS'):
        overlay['verify_checksums'](dup_dir)


def test_rag_expat_isolated_gpg_and_metadata_negative_controls(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location('apply_rpm_overlay', ROOT / 'services/aiops-service/os-patches/apply-rpm-overlay.py')
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

    bad_key = tmp_path / 'rogue-key.gpg'
    bad_key.write_text('not-microsoft-key')
    with pytest.raises(RuntimeError, match='certificate SHA256 mismatch'):
        mod.init_isolated_rpm_trust(bad_key, tmp_path / 'db')

    # Full GPG fingerprint check must reject a mismatched key even if file digest pin were patched.
    fake_cert = tmp_path / 'ms-key.gpg'
    fake_cert.write_bytes(b'cert-bytes')
    monkeypatch.setattr(mod, 'MICROSOFT_RPM_CERT_DIGEST', hashlib.sha256(b'cert-bytes').hexdigest())
    monkeypatch.setattr(
        mod.subprocess,
        'check_output',
        lambda cmd, text=True: 'fpr:::::::::AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA:\n',
    )
    with pytest.raises(RuntimeError, match='fingerprint mismatch'):
        mod.init_isolated_rpm_trust(fake_cert, tmp_path / 'db-fpr')

    # Mock rpm output to prove untrusted key ID, downgraded version, wrong arch, and mismatched deps fail closed.
    fake_rpm = tmp_path / 'libstdc++-13.2.0-8.azl3.x86_64.rpm'
    fake_rpm.write_bytes(b'rpm')
    expected = mod.EXPECTED_RPMS['libstdc++-13.2.0-8.azl3.x86_64.rpm']

    def fake_bad_key(*args, **kwargs):
        cmd = args[0]
        if '-Kv' in cmd:
            return 'Header V4 RSA/SHA256 Signature, key ID deadbeef: OK\n'
        return '/tmp/libstdc++-13.2.0-8.azl3.x86_64.rpm: digests signatures OK'

    monkeypatch.setattr(mod.subprocess, 'check_output', fake_bad_key)
    with pytest.raises(RuntimeError, match='Missing verified Microsoft RPM signature'):
        mod.verify_rpm_signature_and_headers(fake_rpm, expected, tmp_path)

    def fake_bad_ver(*args, **kwargs):
        cmd = args[0]
        if '-Kv' in cmd:
            return ('Header V4 RSA/SHA256 Signature, key ID 3135ce90: OK\n'
                    'V4 RSA/SHA256 Signature, key ID 3135ce90: OK\n'
                    'Header SHA256 digest: OK\nPayload SHA256 digest: OK\n')
        if '--requires' in cmd:
            return '\n'.join(sorted(mod.EXPECTED_RPM_REQUIRES['libstdc++-13.2.0-8.azl3.x86_64.rpm']))
        if '-qp' in cmd:
            return 'libstdc++|0|13.2.0|7.azl3|x86_64|Microsoft Corporation|gcc-13.2.0-7.azl3.src.rpm'
        return '/tmp/libstdc++-13.2.0-8.azl3.x86_64.rpm: digests signatures OK'

    monkeypatch.setattr(mod.subprocess, 'check_output', fake_bad_ver)
    with pytest.raises(RuntimeError, match='RPM metadata mismatch'):
        mod.verify_rpm_signature_and_headers(fake_rpm, expected, tmp_path)

    def fake_bad_deps(*args, **kwargs):
        cmd = args[0]
        if '-Kv' in cmd:
            return ('Header V4 RSA/SHA256 Signature, key ID 3135ce90: OK\n'
                    'V4 RSA/SHA256 Signature, key ID 3135ce90: OK\n'
                    'Header SHA256 digest: OK\nPayload SHA256 digest: OK\n')
        if '--requires' in cmd:
            bad_reqs = (mod.EXPECTED_RPM_REQUIRES['libstdc++-13.2.0-8.azl3.x86_64.rpm'] - {'libgcc = 13.2.0-8.azl3'}) | {
                'libc.so.6(GLIBC_2.39)(64bit)'
            }
            return '\n'.join(sorted(bad_reqs))
        if '-qp' in cmd:
            return 'libstdc++|0|13.2.0|8.azl3|x86_64|Microsoft Corporation|gcc-13.2.0-8.azl3.src.rpm'
        return '/tmp/libstdc++-13.2.0-8.azl3.x86_64.rpm: digests signatures OK'

    monkeypatch.setattr(mod.subprocess, 'check_output', fake_bad_deps)
    with pytest.raises(RuntimeError, match='RPM dependency mismatch'):
        mod.verify_rpm_signature_and_headers(fake_rpm, expected, tmp_path)


def test_rag_expat_archive_containment_and_runtime_controls(tmp_path, monkeypatch):
    import os
    spec = importlib.util.spec_from_file_location('apply_rpm_overlay', ROOT / 'services/aiops-service/os-patches/apply-rpm-overlay.py')
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)

    for bad_line in (
        'hrwxr-xr-x  1 0 0 0 Dec 4 02:02 ./usr/bin/xmlwf link to /etc/passwd',
        'crw-rw-rw-  1 0 0 0 Dec 4 02:02 ./usr/bin/xmlwf',
        '-rwsr-xr-x  1 0 0 10 Dec 4 02:02 ./usr/bin/xmlwf',
        'lrwxrwxrwx  1 0 0 10 Dec 4 02:02 ./usr/lib/libexpat.so.1 -> /etc/passwd',
        'lrwxrwxrwx  1 0 0 10 Dec 4 02:02 ./usr/lib64/libstdc++.so.6 -> /etc/passwd',
        'lrwxrwxrwx  1 0 0 10 Dec 4 02:02 ./usr/lib/evil -> libexpat.so.1.13.1',
        '-rwxr-xr-x  1 0 0 10 Dec 4 02:02 ./usr/bin/../evil',
        '-rwxr-xr-x  1 0 0 10 Dec 4 02:02 ./usr/bin/rogue',
        '-rwxr-xr-x  1 0 0 10 Dec 7 09:07 ./usr/lib64/rogue.so',
    ):
        with pytest.raises(RuntimeError):
            mod.validate_archive_listing(bad_line, 'test.rpm')

    # Extracted stage + usr/lib64 normalization: valid stage passes; tampered library, missing exec bit, and hardlink fail.
    stage = tmp_path / 'stage'
    (stage / 'usr/bin').mkdir(parents=True)
    (stage / 'usr/lib').mkdir(parents=True)
    (stage / 'usr/lib64').mkdir(parents=True)
    for lic_dir in (
        'expat-libs',
        'libpcre2-8-0',
        'libpcre2-16-0',
        'libpcre2-32-0',
        'libpcre2-posix2',
        'pcre2-tools',
    ):
        (stage / 'usr/share/licenses' / lic_dir).mkdir(parents=True)
    (stage / 'usr/share/gcc-13.2.0/python/libstdcxx/v6').mkdir(parents=True)

    payloads = {
        'usr/bin/xmlwf': (b'ok-xmlwf', 0o755),
        'usr/bin/pcre2grep': (b'ok-pcre2grep', 0o755),
        'usr/bin/pcre2test': (b'ok-pcre2test', 0o755),
        'usr/lib/libexpat.so.1.13.1': (b'ok-expat-so', 0o755),
        'usr/lib/libpcre2-8.so.0.16.1': (b'ok-pcre2-8', 0o755),
        'usr/lib/libpcre2-16.so.0.16.1': (b'ok-pcre2-16', 0o755),
        'usr/lib/libpcre2-32.so.0.16.1': (b'ok-pcre2-32', 0o755),
        'usr/lib/libpcre2-posix.so.3.0.9': (b'ok-pcre2-posix', 0o755),
        'usr/lib64/libgcc_s.so.1': (b'ok-libgcc', 0o755),
        'usr/lib64/libstdc++.so.6.0.32': (b'ok-libstdcxx', 0o755),
        'usr/share/gcc-13.2.0/python/libstdcxx/__init__.py': (b'\n', 0o644),
        'usr/share/gcc-13.2.0/python/libstdcxx/v6/__init__.py': (b'# init\n', 0o644),
        'usr/share/gcc-13.2.0/python/libstdcxx/v6/printers.py': (b'# printers\n', 0o644),
        'usr/share/gcc-13.2.0/python/libstdcxx/v6/xmethods.py': (b'# xmethods\n', 0o644),
    }
    for rel, (raw, mode) in payloads.items():
        p = stage / rel
        p.write_bytes(raw)
        p.chmod(mode)
    for link_rel, target_name in mod.EXPECTED_SYMLINKS.items():
        if link_rel == 'usr/lib/libstdc++.so.6':
            os.symlink(target_name, stage / 'usr/lib64/libstdc++.so.6')
        else:
            os.symlink(target_name, stage / link_rel)
    for lic_rel in (
        'usr/share/licenses/expat-libs/COPYING',
        'usr/share/licenses/libpcre2-8-0/COPYING',
        'usr/share/licenses/libpcre2-8-0/LICENCE.md',
        'usr/share/licenses/libpcre2-16-0/LICENCE.md',
        'usr/share/licenses/libpcre2-32-0/LICENCE.md',
        'usr/share/licenses/libpcre2-posix2/LICENCE.md',
        'usr/share/licenses/pcre2-tools/LICENCE.md',
    ):
        (stage / lic_rel).write_text('LICENSE')
        (stage / lic_rel).chmod(0o644)

    mod.normalize_lib64_layout(stage)
    assert not (stage / 'usr/lib64').exists()
    with pytest.raises(RuntimeError, match='Payload binary hash mismatch'):
        mod.validate_extracted_stage(stage)

    normalized_map = {
        rel.replace('usr/lib64/', 'usr/lib/'): raw
        for rel, (raw, _) in payloads.items()
    }
    for rel, raw in normalized_map.items():
        monkeypatch.setitem(mod.EXPECTED_PAYLOAD_SHA256, rel, hashlib.sha256(raw).hexdigest())
    mod.validate_extracted_stage(stage)

    (stage / 'usr/lib/libgcc_s.so.1').chmod(0o644)
    with pytest.raises(RuntimeError, match='missing execute permissions'):
        mod.validate_extracted_stage(stage)
    (stage / 'usr/lib/libgcc_s.so.1').chmod(0o755)

    os.link(stage / 'usr/bin/xmlwf', stage / 'usr/bin/xmlwf_hardlink')
    with pytest.raises(RuntimeError, match='Hardlinked regular file forbidden'):
        mod.validate_extracted_stage(stage)

    # Reject duplicate, missing, and stale manifest entries cleanly across all 10 patched packages.
    fake_rpms = [tmp_path / name for name in sorted(mod.EXPECTED_RPMS)]
    for p in fake_rpms:
        p.write_bytes(b'rpm')
    monkeypatch.setattr(
        mod.subprocess,
        'check_output',
        lambda cmd, text=True: (
            f"{mod.EXPECTED_RPMS[Path(cmd[-1]).name]['name']}\t"
            f"{mod.EXPECTED_RPMS[Path(cmd[-1]).name]['version']}-{mod.EXPECTED_RPMS[Path(cmd[-1]).name]['release']}\t"
            f"1\t2\tMicrosoft Corporation\t(none)\t1\tx86_64\t0\tsrc"
        ),
    )
    mdir = tmp_path / 'manifests'
    mdir.mkdir()
    base_pkgs = [
        ('expat', '2.10.0-1.azl3'),
        ('expat-libs', '2.10.0-1.azl3'),
        ('libgcc', '13.2.0-7.azl3'),
        ('libstdc++', '13.2.0-7.azl3'),
        ('pcre2', '10.48-1.azl3'),
        ('pcre2-tools', '10.48-1.azl3'),
        ('libpcre2-8-0', '10.48-1.azl3'),
        ('libpcre2-16-0', '10.48-1.azl3'),
        ('libpcre2-32-0', '10.48-1.azl3'),
        ('libpcre2-posix2', '10.48-1.azl3'),
    ]
    base_m1 = '\n'.join(f'{n}.{vr}.x86_64' for n, vr in base_pkgs) + '\n'
    base_m2 = '\n'.join(f'{n}\t{vr}\t1\t2\tMicrosoft\t(none)\t1\tx86_64\t0\tsrc' for n, vr in base_pkgs) + '\n'
    (mdir / 'container-manifest-1').write_text('expat.2.10.0-1.azl3.x86_64\n' + base_m1)
    (mdir / 'container-manifest-2').write_text(base_m2)
    with pytest.raises(RuntimeError, match='Duplicate entry'):
        mod.update_manifests(fake_rpms, tmp_path, mdir, tmp_path / 'out')

    (mdir / 'container-manifest-1').write_text('expat.2.10.0-1.azl3.x86_64\n')
    with pytest.raises(RuntimeError, match='Missing expected packages'):
        mod.update_manifests(fake_rpms, tmp_path, mdir, tmp_path / 'out2')

    (mdir / 'container-manifest-1').write_text(base_m1)
    mod.update_manifests(fake_rpms, tmp_path, mdir, tmp_path / 'out_ok')
    m1_ok_lines = (tmp_path / 'out_ok/container-manifest-1').read_text().splitlines()
    for expected_line in (
        'expat.2.10.0-3.azl3.x86_64',
        'expat-libs.2.10.0-3.azl3.x86_64',
        'libgcc.13.2.0-8.azl3.x86_64',
        'libstdc++.13.2.0-8.azl3.x86_64',
        'pcre2.10.49-1.azl3.x86_64',
        'pcre2-tools.10.49-1.azl3.x86_64',
        'libpcre2-8-0.10.49-1.azl3.x86_64',
        'libpcre2-16-0.10.49-1.azl3.x86_64',
        'libpcre2-32-0.10.49-1.azl3.x86_64',
        'libpcre2-posix2.10.49-1.azl3.x86_64',
    ):
        assert expected_line in m1_ok_lines

    # Final runtime verification rejects stale binary even if manifests were updated, and passes when aligned.
    rt = tmp_path / 'rt'
    (rt / 'usr/bin').mkdir(parents=True)
    (rt / 'usr/lib').mkdir(parents=True)
    (rt / 'usr/share/gcc-13.2.0/python/libstdcxx/v6').mkdir(parents=True)
    (rt / 'var/lib/rpmmanifest').mkdir(parents=True)
    for rel, raw in normalized_map.items():
        (rt / rel).write_bytes(raw)
    (rt / 'usr/lib/libgcc_s.so.1').write_bytes(b'old-13.2.0-7-libgcc')
    for link_rel, target_name in mod.EXPECTED_SYMLINKS.items():
        os.symlink(target_name, rt / link_rel)
    os.symlink('lib', rt / 'usr/lib64')
    (rt / 'var/lib/rpmmanifest/container-manifest-1').write_text((tmp_path / 'out_ok/container-manifest-1').read_text())
    (rt / 'var/lib/rpmmanifest/container-manifest-2').write_text((tmp_path / 'out_ok/container-manifest-2').read_text())
    with pytest.raises(RuntimeError, match='Runtime binary hash mismatch'):
        mod.verify_final_runtime(rt)

    (rt / 'usr/lib/libgcc_s.so.1').write_bytes(normalized_map['usr/lib/libgcc_s.so.1'])
    mod.verify_final_runtime(rt)

    (rt / 'var/lib/rpmmanifest/container-manifest-1').write_text(
        base_m1.replace('libstdc++.13.2.0-7.azl3', 'libstdc++.13.2.0-8.azl3')
    )
    with pytest.raises(RuntimeError, match='Invalid or duplicate container-manifest-1'):
        mod.verify_final_runtime(rt)

    # Collision during usr/lib64 -> usr/lib normalization must fail closed.
    collide = tmp_path / 'collide'
    (collide / 'usr/lib').mkdir(parents=True)
    (collide / 'usr/lib64').mkdir(parents=True)
    (collide / 'usr/lib/libgcc_s.so.1').write_bytes(b'existing')
    (collide / 'usr/lib64/libgcc_s.so.1').write_bytes(b'incoming')
    with pytest.raises(RuntimeError, match='Collision normalizing'):
        mod.normalize_lib64_layout(collide)
