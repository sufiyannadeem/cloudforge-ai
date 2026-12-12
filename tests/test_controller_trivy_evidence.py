"""Actual collector/publication validation with controlled metadata; no live scan claims."""
import importlib.util
import json
import hashlib
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
import pytest
import yaml
ROOT = Path(__file__).resolve().parents[1]
D = ROOT / 'deploy/release/valkey-core'
sys.path.insert(0, str(D))
import trivy_evidence as evidence
import vuln_intel_gate as gate
NOW = datetime(2026, 12, 12, 1, tzinfo=timezone.utc)


def meta(**values):
    return {'Version': 2, 'UpdatedAt': (NOW-timedelta(hours=1)).isoformat(),
            'NextUpdate': (NOW+timedelta(hours=23)).isoformat(),
            'DownloadedAt': (NOW-timedelta(minutes=1)).isoformat(), **values}


def files(tmp):
    (tmp/'metadata.json').write_text(json.dumps(meta()))
    (tmp/'start').write_text((NOW-timedelta(minutes=2)).isoformat())
    for name in evidence.SCANS:
        (tmp/name).write_text(json.dumps({'Metadata': {'ImageID': 'sha256:'+'a'*64}, 'Results': [{'Class':'os-pkgs'}]}))
        (tmp/(name+'.db-metadata.json')).write_bytes((tmp/'metadata.json').read_bytes())
    return tmp


def collect(tmp):
    return evidence.collect(tmp/'metadata.json', tmp/'start', tmp, tmp/'trivy-db-metadata.json', tmp/'vulnerability-intelligence.json', NOW)


def test_actual_collector_and_publish_verifier(tmp_path):
    files(tmp_path); receipt=collect(tmp_path); evidence.verify(tmp_path)
    assert receipt['metadata']==meta()


@pytest.mark.parametrize('value',[None, [], {}, {'Version':1}, meta(DownloadedAt='bad'), meta(DownloadedAt='2026-12-12T01:00:00'), meta(UpdatedAt=34), meta(Version=2.0), meta(NextUpdate='bad'), meta(NextUpdate=(NOW-timedelta(hours=2)).isoformat()), meta(DownloadedAt=(NOW+timedelta(seconds=1)).isoformat()), meta(DownloadedAt=(NOW-timedelta(hours=3)).isoformat()), meta(UpdatedAt=(NOW-timedelta(hours=50)).isoformat()), meta(UpdatedAt=(NOW+timedelta(hours=1)).isoformat())])
def test_malformed_stale_future_metadata_rejected(tmp_path,value):
    files(tmp_path);(tmp_path/'metadata.json').write_text(json.dumps(value))
    with pytest.raises((ValueError,TypeError)):collect(tmp_path)
    assert not (tmp_path/'vulnerability-intelligence.json').exists()


@pytest.mark.parametrize('name',['metadata.json', 'valkey-core-scan.json.db-metadata.json', 'argocd-image-scan.json.db-metadata.json'])
def test_missing_metadata_rejected(tmp_path,name):
    files(tmp_path);(tmp_path/name).unlink()
    with pytest.raises((OSError,ValueError)):collect(tmp_path)


def test_invalid_json_rejected(tmp_path):
    files(tmp_path);(tmp_path/'metadata.json').write_text('{broken')
    with pytest.raises(ValueError):collect(tmp_path)


def test_metadata_from_another_run_rejected(tmp_path):
    files(tmp_path);(tmp_path/'start').write_text(NOW.isoformat())
    with pytest.raises(ValueError,match='predates'):collect(tmp_path)


@pytest.mark.parametrize('name',evidence.SCANS)
def test_different_scan_db_rejected(tmp_path,name):
    files(tmp_path);(tmp_path/(name+'.db-metadata.json')).write_text(json.dumps(meta(Version=1)))
    with pytest.raises(ValueError,match='mismatch'):collect(tmp_path)


@pytest.mark.parametrize('kind',['metadata','receipt','scan','sha','image'])
def test_publish_rejects_metadata_receipt_scan_mismatch(tmp_path,kind):
    files(tmp_path);collect(tmp_path)
    if kind=='metadata':(tmp_path/'trivy-db-metadata.json').write_text(json.dumps(meta(UpdatedAt=NOW.isoformat())))
    elif kind=='scan':(tmp_path/evidence.SCANS[0]).write_text('{}')
    else:
        p=tmp_path/'vulnerability-intelligence.json';r=json.loads(p.read_text())
        if kind=='receipt':r['metadata']={}
        if kind=='sha':r['metadata_sha256']='0'*64
        if kind=='image':r['scans'][evidence.SCANS[0]]['image_id']='sha256:'+'b'*64
        p.write_text(json.dumps(r))
    with pytest.raises((ValueError,KeyError)):evidence.verify(tmp_path)


def test_standalone_gate_fails_closed_with_receipt(tmp_path):
    assert gate.main(tmp_path/'missing',tmp_path/'out',NOW)==1
    assert json.loads((tmp_path/'out').read_text())['violations']


def test_all_pinned_actions_share_uncached_run_directory():
    w=yaml.safe_load((ROOT/'.github/workflows/release-controllers.yml').read_text())
    steps=w['jobs']['build-and-gate']['steps']
    scans=[s for s in steps if s.get('uses','').startswith('aquasecurity/trivy-action@')]
    assert len(scans)==5
    for s in scans:
        assert s['uses'].endswith('ed142fd0673e97e23eac54620cfb913e5ce36c25')
        assert s['with']['cache-dir']=='${{ runner.temp }}/trivy-cache'
        assert s['with']['cache'] is False
        assert s['with']['version']=='v0.76.2'
    text=(ROOT/'.github/workflows/release-controllers.yml').read_text()
    assert text.index('trivy-scan-started-at.txt')<text.index('- name: Scan Valkey-core image')
    assert 'trivy_evidence.py collect' in text


def test_diagnostics_never_exposes_arbitrary_metadata(tmp_path):
    files(tmp_path)
    (tmp_path/'trivy-cache/db').mkdir(parents=True)
    (tmp_path/'trivy-cache/db/metadata.json').write_text(json.dumps({**meta(), 'secret':'NEVER_PRINT_ME'}))
    (tmp_path/(evidence.SCANS[0]+'.db-metadata.json')).write_text('{broken NEVER_PRINT_ME')
    evidence.diagnostics(tmp_path,tmp_path/'diagnostics.json')
    data=(tmp_path/'diagnostics.json').read_text()
    assert 'NEVER_PRINT_ME' not in data
    result=json.loads(data)
    assert result[evidence.SCANS[0]+'.db-metadata.json']=={'status':'invalid'}
    assert result['trivy-cache/db/metadata.json']['Version']==2


def test_completed_build_cleanup_restores_single_link_packet(tmp_path):
    import os, subprocess
    from secure_paths import confined_file
    packet=tmp_path/'packet';packet.mkdir();(packet/'argocd.tar').write_bytes(b'unchanged pinned material fixture')
    context=tmp_path/'argo-build-ctx/inputs';context.mkdir(parents=True)
    os.link(packet/'argocd.tar',context/'argocd.tar')
    with pytest.raises(ValueError,match='Hardlinked'):confined_file(packet,'argocd.tar')
    workflow=yaml.safe_load((ROOT/'.github/workflows/release-controllers.yml').read_text())
    build=next(s['run'] for s in workflow['jobs']['build-and-gate']['steps'] if s.get('name','').startswith('Build offline Valkey-core'))
    cleanup=build[build.index('cleanup() {'):build.index('trap cleanup EXIT')]
    fake=tmp_path/'bin';fake.mkdir();(fake/'docker').write_text('#!/bin/sh\nexit 0\n');(fake/'docker').chmod(0o700)
    subprocess.run(['bash','-euc',cleanup+'\ncleanup'],env={**os.environ,'RUNNER_TEMP':str(tmp_path),'PATH':str(fake)+os.pathsep+os.environ['PATH']},check=True)
    assert confined_file(packet,'argocd.tar').read_bytes()==b'unchanged pinned material fixture'
    assert (packet/'argocd.tar').stat().st_nlink==1
