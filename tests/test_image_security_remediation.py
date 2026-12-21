"""Keep the tested compiler/CLI aligned with the binaries shipped in images.

Actual vulnerability acceptance remains the fail-closed runtime image scan.
"""
from pathlib import Path
import re
import yaml

ROOT=Path(__file__).resolve().parents[1]


def test_go_builder_and_ci_module_toolchains_match():
    versions=[]
    for service in ['project-service','infrastructure-service','deployment-service']:
        folder=ROOT/'services'/service
        version=re.search(r'^go (\d+\.\d+\.\d+)$',(folder/'go.mod').read_text(),re.M).group(1)
        builder=re.search(r'^FROM golang:(\d+\.\d+\.\d+)-alpine@sha256:[0-9a-f]{64} AS builder$',(folder/'Dockerfile').read_text(),re.M)
        assert builder and builder.group(1)==version
        versions.append(version)
    identity=re.search(r'^go (\d+\.\d+\.\d+)$',(ROOT/'services/service-identity/go.mod').read_text(),re.M).group(1)
    assert set(versions)=={identity}
    ci=yaml.safe_load((ROOT/'.github/workflows/ci.yml').read_text())
    for name in ['project','infrastructure','deployment']:
        setup=next(s for s in ci['jobs'][name+'-service-ci']['steps'] if s.get('uses','').startswith('actions/setup-go@'))
        assert setup['with']['go-version-file']==f'services/{name}-service/go.mod'


def test_terraform_validation_matches_shipped_pinned_cli():
    dockerfile=(ROOT/'services/infrastructure-service/Dockerfile').read_text()
    tf_builder=re.search(r'^FROM golang:(\d+\.\d+\.\d+)-alpine@sha256:[0-9a-f]{64} AS terraform$',dockerfile,re.M)
    release=re.search(r'^ARG TERRAFORM_VERSION=(\d+\.\d+\.\d+)$',dockerfile,re.M)
    commit=re.search(r'^ARG TERRAFORM_COMMIT=([0-9a-f]{40})$',dockerfile,re.M)
    src_sha=re.search(r'^ARG TERRAFORM_SRC_SHA256=([0-9a-f]{64})$',dockerfile,re.M)
    assert tf_builder and tf_builder.group(1)=='1.26.12'
    assert release and commit and src_sha
    assert '-mod=readonly' in dockerfile and 'COPY --from=terraform /tf-src/LICENSE /usr/share/doc/terraform/LICENSE' in dockerfile
    assert (ROOT/'services/infrastructure-service/terraform-patch/go.mod').is_file()
    assert (ROOT/'services/infrastructure-service/terraform-patch/go.sum').is_file()
    ci=yaml.safe_load((ROOT/'.github/workflows/ci.yml').read_text())
    for job_name in ('security-gate-ci', 'terraform-ci'):
        steps=ci['jobs'][job_name]['steps']
        assert not any(s.get('uses','').startswith('hashicorp/setup-terraform@') for s in steps)
        assert any('scripts/ci/build-patched-terraform.py' in s.get('run','') for s in steps)
    import json
    acq=json.loads((ROOT/'ci/integration-acquisition.json').read_text())
    tf_pin=acq['artifacts']['terraform']
    assert tf_pin['version']==release.group(1)
    assert tf_pin['url']==f'https://codeload.github.com/hashicorp/terraform/tar.gz/{commit.group(1)}'
    assert tf_pin['sha256']==src_sha.group(1)
    assert tf_pin['format']=='tar.gz'


# CVE-2026-140044, CVE-2026-38754, CVE-2026-38753, CVE-2025-60876, CVE-2026-124747, CVE-2026-38755:
# busybox, busybox-binsh and ssl_client must be upgraded in every shipped Alpine runtime.
BUSYBOX_PACKAGES=('busybox','busybox-binsh','ssl_client')
BUSYBOX_FLOOR={'3.24':'1.37.0-r35','3.22':'1.37.0-r21'}
ALPINE_RUNTIMES={
    '3.24':['frontend/Dockerfile','services/aiops-service/Dockerfile','services/aiops-service/Dockerfile.inference',
            'services/finops-service/Dockerfile','services/security-runtime/Dockerfile','deploy/recovery/Postgres.Dockerfile'],
    '3.22':['services/project-service/Dockerfile','services/deployment-service/Dockerfile','services/infrastructure-service/Dockerfile'],
}


def test_alpine_runtimes_require_patched_busybox_for_cve_2026_140044():
    for branch,files in ALPINE_RUNTIMES.items():
        for name in files:
            text=(ROOT/name).read_text()
            for package in BUSYBOX_PACKAGES:
                assert re.search(rf'''["']{package}>={re.escape(BUSYBOX_FLOOR[branch])}["']''',text),(name,package)


def test_busybox_remediation_preserves_openssl_pins_and_nonroot_runtime():
    for name in ['frontend/Dockerfile','services/aiops-service/Dockerfile','services/aiops-service/Dockerfile.inference','services/finops-service/Dockerfile']:
        text=(ROOT/name).read_text()
        assert '"libcrypto3>=3.5.10-r0"' in text and '"libssl3>=3.5.10-r0"' in text
    for name in ['project','deployment','infrastructure']:
        text=(ROOT/f'services/{name}-service/Dockerfile').read_text()
        assert "'libcrypto3>=3.5.9-r2'" in text and "'libssl3>=3.5.9-r2'" in text
        assert re.search(r'^USER appuser$',text,re.M)
    security_runtime=(ROOT/'services/security-runtime/Dockerfile').read_text()
    assert security_runtime.index('apk add')<security_runtime.index('USER 10001:10001')
    # Base images ship OpenSSL 3.5.9-r0, so supplemental runtimes must also carry the OpenSSL floor.
    assert '"libcrypto3>=3.5.10-r0"' in security_runtime and '"libssl3>=3.5.10-r0"' in security_runtime
    postgres=(ROOT/'deploy/recovery/Postgres.Dockerfile').read_text()
    assert '"libcrypto3>=3.5.10-r0"' in postgres and '"libssl3>=3.5.10-r0"' in postgres
    assert re.search(r'^USER 70:70$',postgres,re.M) and 'FROM scratch' in postgres
    assert 'COPY --from=patched / /' not in postgres
    for d in ('/bin','/etc','/lib','/run','/sbin','/usr','/var'):
        assert f'COPY --from=patched {d} {d}' in postgres
    assert 'chown 70:70 /tmp' in postgres and 'chmod 0700 /root /tmp' in postgres
    # Base images stay digest-pinned.
    for name in ['services/aiops-service/Dockerfile.inference','services/security-runtime/Dockerfile','deploy/recovery/Postgres.Dockerfile','frontend/Dockerfile']:
        assert re.search(r'^FROM \S+@sha256:[0-9a-f]{64}',(ROOT/name).read_text(),re.M),name


def test_python_alpine_runtimes_require_patched_sqlite_libs():
    for name in [
        'services/aiops-service/Dockerfile',
        'services/aiops-service/Dockerfile.inference',
        'services/finops-service/Dockerfile',
        'services/security-runtime/Dockerfile',
    ]:
        text=(ROOT/name).read_text()
        assert '"sqlite-libs>=3.54.1-r0"' in text,(name,'sqlite-libs')


def test_python_alpine_runtimes_require_patched_krb5_libs_floor():
    for name in [
        'services/aiops-service/Dockerfile',
        'services/aiops-service/Dockerfile.inference',
        'services/finops-service/Dockerfile',
    ]:
        text=(ROOT/name).read_text()
        assert '"krb5-libs>=1.22.3-r0"' in text and 'krb5-libs=1.22.3-r0' not in text,name


def test_patched_terraform_builder_rejects_path_traversal_and_symlinks(tmp_path):
    import hashlib, io, os, runpy, tarfile, pytest

    os.chmod(tmp_path, 0o700)
    mod = runpy.run_path(str(ROOT / 'scripts/ci/build-patched-terraform.py'))

    # Safe extraction rejects traversal, absolute paths, backslashes, and special files,
    # while safely skipping upstream symlinks and extracting nested regular files.
    for bad_name, kind in (
        ('../escape.txt', tarfile.REGTYPE),
        ('/etc/passwd', tarfile.REGTYPE),
        ('a\\b.txt', tarfile.REGTYPE),
        ('fifo-entry', tarfile.FIFOTYPE),
    ):
        tar_path = tmp_path / 'bad.tar.gz'
        with tarfile.open(tar_path, 'w:gz') as tf:
            info = tarfile.TarInfo(bad_name)
            info.type = kind
            if kind == tarfile.REGTYPE:
                info.size = 4
                tf.addfile(info, io.BytesIO(b'test'))
            else:
                tf.addfile(info)
        dest = tmp_path / 'extract-bad'
        dest.mkdir(exist_ok=True)
        with pytest.raises(ValueError):
            mod['safe_extract_source'](tar_path, dest)
        tar_path.unlink()

    good_tar = tmp_path / 'good.tar.gz'
    with tarfile.open(good_tar, 'w:gz') as tf:
        sym = tarfile.TarInfo('pkg/testdata/link')
        sym.type = tarfile.SYMTYPE
        sym.linkname = '/etc/passwd'
        tf.addfile(sym)
        reg = tarfile.TarInfo('pkg/sub/file.txt')
        reg.size = 2
        tf.addfile(reg, io.BytesIO(b'ok'))
    good_dest = tmp_path / 'extract-good'
    good_dest.mkdir()
    mod['safe_extract_source'](good_tar, good_dest)
    assert not (good_dest / 'pkg/testdata/link').exists()
    assert (good_dest / 'pkg/sub/file.txt').read_bytes() == b'ok'

    # Archive staging rejects symlinks, hardlinks, wrong hashes, and outside paths.
    real_src = tmp_path / 'src.tar.gz'
    real_src.write_bytes(good_tar.read_bytes())
    sha = hashlib.sha256(real_src.read_bytes()).hexdigest()

    sym_src = tmp_path / 'sym-src.tar.gz'
    sym_src.symlink_to(real_src)
    with pytest.raises(ValueError):
        mod['stage_verified_source_tarball'](sym_src, sha, tmp_path / 'staged-1.tar.gz')

    hard_src = tmp_path / 'hard-src.tar.gz'
    os.link(real_src, hard_src)
    with pytest.raises(ValueError):
        mod['stage_verified_source_tarball'](hard_src, sha, tmp_path / 'staged-2.tar.gz')

    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        mod['stage_verified_source_tarball'](tmp_path / 'good.tar.gz', '0' * 64, tmp_path / 'staged-3.tar.gz')

    with pytest.raises(ValueError):
        mod['stage_verified_source_tarball']('/etc/hosts', sha, tmp_path / 'staged-4.tar.gz')

    # Malicious out_dir values must fail before compilation or file copy.
    for bad_out in ('../escape', '-o', '/etc/cloudforge-out'):
        fake_go = tmp_path / 'trusted-go'
        fake_go.mkdir(exist_ok=True)
        go_exe = fake_go / 'go'
        go_exe.write_text('#!/bin/sh\necho "go version go1.26.12 linux/amd64"\n')
        go_exe.chmod(0o755)
        with pytest.raises(ValueError):
            mod['build_patched_terraform'](bad_out, src_archive=tmp_path / 'good.tar.gz', go_bin=go_exe)

    sym_out = tmp_path / 'sym-out'
    sym_target = tmp_path / 'real-out'
    sym_target.mkdir()
    sym_out.symlink_to(sym_target)
    go_dir = tmp_path / 'go-dir'
    go_dir.mkdir()
    go_exe = go_dir / 'go'
    go_exe.write_text('#!/bin/sh\necho "go version go1.26.12 linux/amd64"\n')
    go_exe.chmod(0o755)
    with pytest.raises(ValueError):
        mod['build_patched_terraform'](sym_out, src_archive=tmp_path / 'good.tar.gz', go_bin=go_exe)


def test_patched_terraform_builder_rejects_command_and_argument_injection(tmp_path, monkeypatch):
    import os, pytest, runpy

    os.chmod(tmp_path, 0o700)
    mod = runpy.run_path(str(ROOT / 'scripts/ci/build-patched-terraform.py'))

    for bad_go in ('-version', 'go;id', '../go', '/bin/sh', str(tmp_path / 'missing/go')):
        with pytest.raises((ValueError, FileNotFoundError)):
            mod['resolve_trusted_go'](go_bin=bad_go)

    # Reject world-writable go binary even inside private tmp staging.
    ww_dir = tmp_path / 'ww'
    ww_dir.mkdir(mode=0o700)
    ww_go = ww_dir / 'go'
    ww_go.write_text('#!/bin/sh\nexit 0\n')
    ww_go.chmod(0o757)
    with pytest.raises(ValueError, match='ownership or permissions'):
        mod['resolve_trusted_go'](go_bin=ww_go)

    # Reject mismatched goroot vs go_bin.
    g1 = tmp_path / 'g1/bin'
    g2 = tmp_path / 'g2/bin'
    g1.mkdir(parents=True)
    g2.mkdir(parents=True)
    (g1 / 'go').write_text('#!/bin/sh\nexit 0\n')
    (g2 / 'go').write_text('#!/bin/sh\nexit 0\n')
    (g1 / 'go').chmod(0o755)
    (g2 / 'go').chmod(0o755)
    with pytest.raises(ValueError, match='GOROOT'):
        mod['resolve_trusted_go'](go_bin=g1 / 'go', goroot=tmp_path / 'g2')

    # Clean env strips arbitrary inherited variables and rejects control characters.
    monkeypatch.setenv('GOFLAGS', '-exec=evil')
    monkeypatch.setenv('UNTRUSTED_VAR', 'injected')
    env = mod['build_clean_env'](str(tmp_path / 'g1'))
    assert 'GOFLAGS' not in env and 'UNTRUSTED_VAR' not in env
    assert env['CHECKPOINT_DISABLE'] == '1' and env['GOTOOLCHAIN'] == 'local'

    monkeypatch.setenv('GOCACHE', '/tmp/bad\nline')
    with pytest.raises(ValueError, match='Unsafe environment value'):
        mod['build_clean_env']()


def test_patched_terraform_builder_rejects_env_spoofing_and_writable_parents(tmp_path, monkeypatch):
    import os, pytest, runpy, urllib.request

    os.chmod(tmp_path, 0o700)
    mod = runpy.run_path(str(ROOT / 'scripts/ci/build-patched-terraform.py'))

    # Reproduce hosted runner toolcache layout (0777 root & /go) plus spoofed env vars.
    tool_cache = tmp_path / 'hostedtoolcache'
    go_cache_root = tool_cache / 'go'
    go_bin_dir = go_cache_root / '1.26.12' / 'x64' / 'bin'
    go_bin_dir.mkdir(parents=True)
    go_exe = go_bin_dir / 'go'
    go_exe.write_text('#!/bin/sh\nexit 0\n')
    go_exe.chmod(0o755)
    os.chmod(tool_cache, 0o777)
    os.chmod(go_cache_root, 0o777)

    runner_temp = tmp_path / 'work_temp'
    runner_temp.mkdir(mode=0o755)

    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('RUNNER_TOOL_CACHE', str(tool_cache))
    monkeypatch.setenv('RUNNER_TEMP', str(runner_temp))
    monkeypatch.setenv('PATH', f'{go_bin_dir}:/usr/bin:/bin')

    with pytest.raises(ValueError, match='outside trusted toolchain directories|World-writable ancestor'):
        mod['resolve_trusted_go']()
    with pytest.raises(ValueError, match='outside trusted toolchain directories|World-writable ancestor'):
        mod['resolve_trusted_go'](go_bin=go_exe)

    # Even with non-writable 0755 permissions, GITHUB_ACTIONS + RUNNER_TOOL_CACHE / RUNNER_TEMP spoofing must not grant trust.
    import tempfile
    from pathlib import Path
    os.chmod(go_cache_root, 0o755)
    os.chmod(tool_cache, 0o755)
    with pytest.raises(ValueError, match='outside trusted toolchain directories'):
        mod['resolve_trusted_go']()

    with tempfile.TemporaryDirectory() as spoof_base:
        os.chmod(spoof_base, 0o755)
        spoof_tc = Path(spoof_base) / 'hostedtoolcache/go/1.26.12/x64/bin'
        spoof_tc.mkdir(parents=True)
        spoof_go = spoof_tc / 'go'
        spoof_go.write_text('#!/bin/sh\nexit 0\n')
        spoof_go.chmod(0o755)
        monkeypatch.setenv('RUNNER_TOOL_CACHE', str(Path(spoof_base) / 'hostedtoolcache'))
        monkeypatch.setenv('RUNNER_TEMP', spoof_base)
        monkeypatch.setenv('PATH', f'{spoof_tc}:/usr/bin:/bin')
        with pytest.raises(ValueError, match='outside trusted toolchain directories'):
            mod['resolve_trusted_go']()
        with pytest.raises(ValueError, match='outside trusted toolchain directories'):
            mod['resolve_trusted_go'](go_bin=spoof_go)

    monkeypatch.setenv('RUNNER_TOOL_CACHE', str(tool_cache))
    monkeypatch.setenv('RUNNER_TEMP', str(runner_temp))

    # Writable-parent symlink substitution / TOCTOU: symlink inside 0777 dir pointing to private 0700 target must fail.
    priv_dir = tmp_path / 'priv_go'
    priv_bin = priv_dir / 'bin'
    priv_bin.mkdir(parents=True)
    priv_go = priv_bin / 'go'
    priv_go.write_text('#!/bin/sh\nexit 0\n')
    priv_go.chmod(0o755)
    os.chmod(priv_dir, 0o700)

    ww_dir = tmp_path / 'ww_parent'
    ww_dir.mkdir(mode=0o777)
    os.chmod(ww_dir, 0o777)
    (ww_dir / 'go').symlink_to(priv_go)
    (ww_dir / 'symdir').symlink_to(priv_dir)
    with pytest.raises(ValueError, match='World-writable ancestor directory denied'):
        mod['resolve_trusted_go'](go_bin=ww_dir / 'go')
    with pytest.raises(ValueError, match='World-writable ancestor directory denied'):
        mod['resolve_trusted_go'](go_bin=ww_dir / 'symdir/bin/go')
    monkeypatch.setenv('PATH', f'{ww_dir}:/usr/bin:/bin')
    with pytest.raises(ValueError, match='World-writable ancestor directory denied'):
        mod['resolve_trusted_go']()

    # Non-root sticky 1777 parent must not bypass writable-parent rejection.
    nonroot_sticky = tmp_path / 'nonroot_sticky'
    (nonroot_sticky / 'bin').mkdir(parents=True)
    sticky_go = nonroot_sticky / 'bin/go'
    sticky_go.write_text('#!/bin/sh\nexit 0\n')
    sticky_go.chmod(0o755)
    os.chmod(nonroot_sticky, 0o1777)
    with pytest.raises(ValueError, match='World-writable ancestor directory denied'):
        mod['resolve_trusted_go'](go_bin=sticky_go)

    # Acquire-integration-inputs.py explicit layout (0755/0700 uid-owned ancestors, symlink bin/go -> go/go/bin/go) still succeeds.
    acq_go_bin_dir = runner_temp / 'native-inputs/go/go/bin'
    acq_go_bin_dir.mkdir(parents=True)
    acq_go_exe = acq_go_bin_dir / 'go'
    acq_go_exe.write_text('#!/bin/sh\nexit 0\n')
    acq_go_exe.chmod(0o755)
    acq_link_dir = runner_temp / 'native-inputs/bin'
    acq_link_dir.mkdir(parents=True)
    (acq_link_dir / 'go').symlink_to(acq_go_exe)
    acq_resolved, acq_goroot = mod['resolve_trusted_go'](
        go_bin=acq_link_dir / 'go',
        goroot=runner_temp / 'native-inputs/go/go',
    )
    assert acq_resolved == str(acq_go_exe.resolve())
    assert acq_goroot == str((runner_temp / 'native-inputs/go/go').resolve())

    os.chmod(runner_temp, 0o777)
    with pytest.raises(ValueError, match='World-writable ancestor directory denied'):
        mod['resolve_trusted_go'](go_bin=acq_link_dir / 'go', goroot=runner_temp / 'native-inputs/go/go')
    os.chmod(runner_temp, 0o755)

    # Acquisition lock pin & redirect allowlist enforce go.dev / dl.google.com HTTPS only.
    pin = mod['read_go_acquisition_pin']('1.26.12')
    assert pin['url'] == 'https://go.dev/dl/go1.26.12.linux-amd64.tar.gz'
    assert len(pin['sha256']) == 64
    handler = mod['_VerifiedRedirectHandler'](mod['ALLOWED_GO_HOSTS'])
    req = urllib.request.Request(pin['url'])
    redirected = handler.redirect_request(req, None, 302, 'Found', {}, 'https://dl.google.com/go/go1.26.12.linux-amd64.tar.gz')
    assert redirected.full_url == 'https://dl.google.com/go/go1.26.12.linux-amd64.tar.gz'
    for bad_redirect in ('https://evil.example/go.tar.gz', 'http://dl.google.com/go/go1.26.12.linux-amd64.tar.gz'):
        with pytest.raises(ValueError, match='not allowlisted'):
            handler.redirect_request(req, None, 302, 'Found', {}, bad_redirect)


def test_patched_terraform_builder_default_discovery_stages_pinned_go(tmp_path, monkeypatch):
    import hashlib, io, json, os, pytest, runpy, tarfile, urllib.request

    os.chmod(tmp_path, 0o700)
    mod_globals = runpy.run_path(str(ROOT / 'scripts/ci/build-patched-terraform.py'))
    pins = mod_globals['read_dockerfile_pins']()

    # Reproduce hosted 0777 toolcache layout with a failing decoy Go on PATH.
    tool_cache = tmp_path / 'hostedtoolcache'
    go_bin_dir = tool_cache / 'go' / pins['go_version'] / 'x64' / 'bin'
    go_bin_dir.mkdir(parents=True)
    decoy_marker = tmp_path / 'decoy_executed'
    decoy_go = go_bin_dir / 'go'
    decoy_go.write_text(f'#!/bin/sh\ntouch "{decoy_marker}"\nexit 99\n')
    decoy_go.chmod(0o755)
    os.chmod(tool_cache, 0o777)
    os.chmod(tool_cache / 'go', 0o777)

    # Build minimal synthetic Terraform source tarball and pinned Go toolchain tarball.
    tf_tar = tmp_path / 'tf-src.tar.gz'
    tf_prefix = f"terraform-{pins['commit']}"
    with tarfile.open(tf_tar, 'w:gz') as tf:
        for rel, data in ((f'{tf_prefix}/main.go', b'package main\n'), (f'{tf_prefix}/LICENSE', b'BUSL-1.1\n')):
            info = tarfile.TarInfo(rel)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    tf_sha = hashlib.sha256(tf_tar.read_bytes()).hexdigest()

    fake_go_script = (
        '#!/usr/bin/env python3\n'
        'import json, os, pathlib, sys\n'
        'cmd = sys.argv[1] if len(sys.argv) > 1 else ""\n'
        'if cmd == "version" and len(sys.argv) == 2:\n'
        f'    print("go version go{pins["go_version"]} linux/amd64")\n'
        'elif cmd == "version" and sys.argv[2:4] == ["-m", "--"]:\n'
        f'    print("terraform.built: go{pins["go_version"]}\\n\\tdep\\tgolang.org/x/net\\tv0.64.0\\th1:test")\n'
        'elif cmd == "build":\n'
        '    out = sys.argv[sys.argv.index("-o") + 1]\n'
        '    p = pathlib.Path(out)\n'
        '    p.write_text("#!/usr/bin/env python3\\nimport json, sys\\n"'
        f'                 "print(json.dumps({{\'terraform_version\': \'{pins["terraform_version"]}-dev\'}}))\\n")\n'
        '    p.chmod(0o755)\n'
    ).encode()
    go_tar = tmp_path / 'pinned-go.tar.gz'
    with tarfile.open(go_tar, 'w:gz') as tf:
        info = tarfile.TarInfo('go/bin/go')
        info.mode = 0o755
        info.size = len(fake_go_script)
        tf.addfile(info, io.BytesIO(fake_go_script))
    go_bytes = go_tar.read_bytes()
    go_sha = hashlib.sha256(go_bytes).hexdigest()

    # Negative check: mismatched go_archive hash fails closed.
    out_dir = tmp_path / 'out'
    with pytest.raises(ValueError, match='SHA-256 mismatch'):
        mod_globals['stage_pinned_go'](tmp_path, pins['go_version'], go_archive=go_tar)

    # Serve the synthetic Go tarball through fetch_verified_archive and run default discovery (no go_bin/goroot/go_archive).
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('RUNNER_TOOL_CACHE', str(tool_cache))
    monkeypatch.setenv('PATH', f'{go_bin_dir}:/usr/bin:/bin')

    class _FakeResp(io.BytesIO):
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class _FakeOpener:
        def open(self, url, timeout=60):
            assert url == f"https://go.dev/dl/go{pins['go_version']}.linux-amd64.tar.gz"
            return _FakeResp(go_bytes)

    fn_globals = mod_globals['build_patched_terraform'].__globals__
    monkeypatch.setitem(fn_globals, 'read_dockerfile_pins', lambda: {**pins, 'src_sha256': tf_sha})
    monkeypatch.setitem(
        fn_globals,
        'read_go_acquisition_pin',
        lambda ver: {
            'version': ver,
            'url': f'https://go.dev/dl/go{ver}.linux-amd64.tar.gz',
            'sha256': go_sha,
            'max_bytes': 16 * 1024 * 1024,
        },
    )
    monkeypatch.setattr(urllib.request, 'build_opener', lambda *handlers: _FakeOpener())

    built = mod_globals['build_patched_terraform'](out_dir, src_archive=tf_tar)
    assert built == out_dir / 'terraform'
    assert built.is_file() and (out_dir / 'LICENSE').read_text() == 'BUSL-1.1\n'
    assert not decoy_marker.exists()
