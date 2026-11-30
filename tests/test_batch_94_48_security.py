"""Offline adversarial regressions; no live credentials, network or signing."""
import os
from pathlib import Path
import runpy

import pytest

from scripts.acquisition_urls import alpine_package_url
from scripts.secure_paths import operator_path

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('value', [
    '/etc/passwd', '../escape', 'a/../escape', '--output', '',
    'a//b', 'a\\b', 'a\x00b', 'a\nb',
])
def test_operator_boundary_rejects_unsafe_names(tmp_path, monkeypatch, value):
    monkeypatch.chdir(tmp_path)
    with pytest.raises((ValueError, OSError)):
        operator_path(value)


def test_operator_boundary_preserves_workspace_and_new_output(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    source = tmp_path / 'input.json'
    source.write_text('{}')
    assert operator_path('input.json', must_exist=True) == source
    assert operator_path('output.json') == tmp_path / 'output.json'
    with pytest.raises(FileNotFoundError):
        operator_path('missing', must_exist=True)


@pytest.mark.parametrize('kind', ['symlink', 'parent', 'hardlink', 'fifo'])
def test_operator_boundary_denies_filesystem_aliases(tmp_path, monkeypatch, kind):
    monkeypatch.chdir(tmp_path)
    target = tmp_path / 'source'
    target.write_text('unchanged')
    path = tmp_path / 'alias'
    if kind == 'symlink':
        path.symlink_to(target)
    elif kind == 'parent':
        (tmp_path / 'directory').mkdir()
        path.symlink_to(tmp_path / 'directory', target_is_directory=True)
        path = path / 'new'
    elif kind == 'hardlink':
        os.link(target, path)
    else:
        os.mkfifo(path)
    with pytest.raises(ValueError):
        operator_path(path)
    assert target.read_text() == 'unchanged'


@pytest.mark.parametrize('suffix', [
    '../../private.apk', '%2e%2e/private.apk', 'x.apk?redirect=http://localhost',
    'x.apk#fragment', 'x.apk\n', 'x.apk/extra',
])
def test_alpine_package_path_cannot_escape(suffix):
    with pytest.raises(ValueError):
        alpine_package_url('https://dl-cdn.alpinelinux.org/alpine/v3.24/main/x86_64/' + suffix)


@pytest.mark.parametrize('origin', [
    'http://dl-cdn.alpinelinux.org', 'https://dl-cdn.alpinelinux.org.evil.invalid',
    'https://dl-cdn.alpinelinux.org@127.0.0.1',
    'https://user@dl-cdn.alpinelinux.org', 'https://dl-cdn.alpinelinux.org:444',
])
def test_alpine_package_origin_is_exact(origin):
    with pytest.raises(ValueError):
        alpine_package_url(origin + '/alpine/v3.24/main/x86_64/valid-1.0-r0.apk')


def test_alpine_package_canonical_identity():
    path = '/alpine/v3.24/community/x86_64/valid+compat-1.0-r0.apk'
    assert alpine_package_url('https://DL-CDN.ALPINELINUX.ORG:443' + path) == 'https://dl-cdn.alpinelinux.org' + path


@pytest.mark.parametrize('entry', ['../outside', '/etc/passwd', 'alias/payload'])
def test_license_source_manifest_cannot_escape_bundle(tmp_path, monkeypatch, entry):
    module = runpy.run_path(str(ROOT / 'deploy/release/valkey-core/license_gate.py'))
    check = module['check']
    monkeypatch.setitem(check.__globals__, 'packages', lambda _: [('fixture', 'GPL', 'origin', 'commit')])
    bundle = tmp_path / 'bundle'
    directory = bundle / 'sources/origin'
    directory.mkdir(parents=True)
    (directory / 'alias').symlink_to(tmp_path)
    manifest = {'packages': [{'origin': 'origin', 'aports_commit': 'commit',
                             'files': [{'file': entry, 'sha512': '0' * 128}]}]}
    with pytest.raises((ValueError, OSError)):
        check({}, manifest, 'fixture', bundle, tmp_path / 'scan')


def test_protected_input_rejects_outside_before_resolution(monkeypatch):
    import sys
    monkeypatch.syspath_prepend(str(ROOT / 'services/security-runtime'))
    module = runpy.run_path(str(ROOT / 'services/security-runtime/approval_service.py'))
    def forbidden(*args, **kwargs):
        pytest.fail('outside name reached filesystem resolution')
    monkeypatch.setattr(Path, 'resolve', forbidden)
    with pytest.raises(ValueError, match='outside'):
        module['protected_input']('/not-authorized/input', ['/etc/controller'])


@pytest.mark.parametrize('kind', ['symlink', 'traversal', 'hardlink'])
def test_build_evidence_boundary(tmp_path, monkeypatch, kind):
    module = runpy.run_path(
        str(ROOT / 'deploy/release/valkey-core/build_image.py')
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('VALKEY_EVIDENCE_ROOT', str(tmp_path))
    source = tmp_path / 'source'
    source.write_text('unchanged')
    if kind == 'symlink':
        (tmp_path / 'alias').symlink_to(source)
        name = 'alias'
    elif kind == 'hardlink':
        os.link(source, tmp_path / 'alias')
        name = 'alias'
    else:
        name = '../outside'
    with pytest.raises((ValueError, OSError, SystemExit)):
        module['P'](name)
    assert source.read_text() == 'unchanged'


def test_fetch_rejects_url_before_network(monkeypatch):
    module = runpy.run_path(
        str(ROOT / 'deploy/release/valkey-core/fetch_inputs.py')
    )
    import urllib.request

    def forbidden(*args, **kwargs):
        pytest.fail('Unsafe URL reached network opener')

    monkeypatch.setattr(urllib.request, 'build_opener', forbidden)
    with pytest.raises(ValueError):
        module['http_get']('https://127.0.0.1/private.apk')


@pytest.mark.parametrize('kind', ['symlink', 'existing'])
def test_gate_evidence_cannot_overwrite(tmp_path, monkeypatch, kind):
    module = runpy.run_path(
        str(ROOT / 'deploy/release/valkey-core/gates.py')
    )
    monkeypatch.chdir(tmp_path)
    evidence = tmp_path / 'evidence'
    raw = evidence / 'raw'
    raw.mkdir(parents=True)
    source = tmp_path / 'report.json'
    source.write_text('{}')
    protected = tmp_path / 'protected'
    protected.write_text('unchanged')
    target = raw / source.name
    if kind == 'symlink':
        target.symlink_to(protected)
    else:
        target.write_text('existing')
    env = {
        'GITHUB_REPOSITORY': 'fixture/repo',
        'GITHUB_RUN_ID': '1',
        'GITHUB_RUN_ATTEMPT': '1',
    }
    with pytest.raises((ValueError, OSError)):
        module['record'](
            evidence, 'input_acquisition', 'a' * 40,
            raw=[source], env=env
        )
    assert protected.read_text() == 'unchanged'
    if kind == 'existing':
        assert target.read_text() == 'existing'
