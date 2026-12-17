"""Offline source/packet and publisher-chain checks; no external calls or builds."""
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import urllib.error

import pytest
import yaml

ROOT=Path(__file__).resolve().parents[1]
D=ROOT/'deploy/release/valkey-core';sys.path.insert(0,str(D))
import offline_sources as offline
import fetch_base_sources as base
import fetch_inputs as inputs
import authenticate_upstream as publisher
import verify_argocd_manifests as verifier
from bounded_acquisition import Budget,AcquisitionError

PACKET=Path(os.environ.get('CONTROLLER_PACKET_FIXTURE', '/home/nadeem-sufiyan/.cloudforge-rotation/controller-inputs-ba338669/stage'))
FIXTURE=Path(os.environ.get('VALKEY_PACKET_FIXTURE', '/tmp/cloudforge-r16-evidence/valkey-fixture'))
LOCK=json.loads((D/'apk-lock.json').read_text())
COMMIT='b4accc482028fd529b3e4508ef9f28977b552b50'


@pytest.fixture(autouse=True)
def no_source_network(monkeypatch):
    def deny(*args,**kwargs):raise AssertionError('Unexpected source network request')
    monkeypatch.setattr(base,'get',deny);monkeypatch.setattr(publisher,'get',deny)
    monkeypatch.setenv('VALKEY_EVIDENCE_ROOT',str(FIXTURE))
    monkeypatch.delenv('ARGO_INPUTS',raising=False)


def test_existing_packet_exact_sources_and_license_origins(tmp_path):
    receipt=offline.restore_base_sources(D/'apk-lock.json',tmp_path/'bundle',PACKET)
    expected=json.loads((D/'base-source-manifest.json').read_text())['packages']
    assert receipt['requests']==0 and receipt['packages']==expected
    assert sum(len(p['files']) for p in receipt['packages'])==106
    for p in receipt['packages']:
        for f in p['files']:
            data=(tmp_path/'bundle/sources'/p['origin']/f['file']).read_bytes()
            assert hashlib.sha512(data).hexdigest()==f['sha512'] and len(data)==f['bytes']
    assert (tmp_path/'bundle/NOTICE.txt').read_bytes()==(D/'NOTICE.txt').read_bytes()


def test_packet_acquires_all_locked_apks_without_network(tmp_path):
    def deny(*args):
        pytest.fail('Offline acquisition attempted external access')

    assert inputs.acquire(LOCK, tmp_path/'inputs', fetch=deny, layer=deny, packet=PACKET) == 0
    for apk in LOCK['apks']:
        raw = (tmp_path/'inputs'/apk['path']).read_bytes()
        assert (len(raw), hashlib.sha256(raw).hexdigest()) == (apk['bytes'], apk['sha256'])


def test_incomplete_valkey_packet_fails_before_writes_or_network(tmp_path, monkeypatch):
    monkeypatch.setattr(offline, 'valkey_inputs', lambda *_: (b'', {}))

    def deny(*args):
        pytest.fail('Incomplete packet attempted external access')

    root = tmp_path/'inputs'
    with pytest.raises(SystemExit, match='offline packet missing locked APKs'):
        inputs.acquire(LOCK, root, fetch=deny, layer=deny, packet=PACKET)
    assert not root.exists()


@pytest.mark.parametrize('same_size',[False,True])
def test_missing_or_corrupt_packet_never_falls_back(tmp_path,same_size):
    if same_size:
        with (tmp_path/'corresponding-source.tar').open('wb') as f:f.truncate(66611200)
    with pytest.raises((ValueError,FileNotFoundError)):
        offline.restore_base_sources(D/'apk-lock.json',tmp_path/'out',tmp_path)
    assert not (tmp_path/'out').exists()


def tar_bytes(rows):
    data=io.BytesIO()
    with tarfile.open(fileobj=data,mode='w') as t:
        for name,body,kind in rows:
            m=tarfile.TarInfo(name);m.type=kind;m.size=len(body) if kind==tarfile.REGTYPE else 0
            if kind==tarfile.SYMTYPE:m.linkname='/etc/passwd'
            t.addfile(m,io.BytesIO(body) if m.isreg() else None)
    return data.getvalue()


@pytest.mark.parametrize('rows',[
    [('../escape',b'x',tarfile.REGTYPE)],
    [('sources/alpine-baselayout/APKBUILD',b'',tarfile.SYMTYPE)],
    [('sources/alpine-baselayout/APKBUILD',b'x',tarfile.REGTYPE)],
    [('duplicate',b'a',tarfile.REGTYPE),('duplicate',b'b',tarfile.REGTYPE)],
])
def test_tar_boundary_and_apkbuild_tamper_fail_atomically(tmp_path,monkeypatch,rows):
    @contextmanager
    def packet(*args):yield io.BytesIO(tar_bytes(rows)),{'files':{'corresponding-source.tar':{'sha256':'0'*64}}}
    monkeypatch.setattr(offline,'material',packet)
    with pytest.raises(ValueError):offline.restore_base_sources(D/'apk-lock.json',tmp_path/'out',PACKET)
    assert not (tmp_path/'out').exists() and not (tmp_path/'escape').exists()


def test_source_payload_mismatch_rejected(tmp_path,monkeypatch):
    p=json.loads((D/'base-source-manifest.json').read_text())['packages'][0]
    with tarfile.open(PACKET/'corresponding-source.tar') as t:
        prefix='sources/'+p['origin']+'/'
        rows=[(prefix+'APKBUILD',t.extractfile(prefix+'APKBUILD').read(),tarfile.REGTYPE)]
        for i,f in enumerate(p['files']):
            body=t.extractfile(prefix+f['file']).read()
            rows.append((prefix+f['file'],b'x'*len(body) if i==0 else body,tarfile.REGTYPE))
    @contextmanager
    def packet(*args):yield io.BytesIO(tar_bytes(rows)),{'files':{'corresponding-source.tar':{'sha256':'0'*64}}}
    monkeypatch.setattr(offline,'material',packet)
    with pytest.raises(ValueError,match='integrity/provenance'):offline.restore_base_sources(D/'apk-lock.json',tmp_path/'out',PACKET)
    assert not (tmp_path/'out').exists()


def test_installed_source_commit_mismatch_rejected(tmp_path):
    lock=json.loads(json.dumps(LOCK));lock['apks'][0]['aports_commit']='a'*40
    lp=tmp_path/'lock.json';lp.write_text(json.dumps(lock))
    with pytest.raises(ValueError,match='Ambiguous|commits differ'):
        offline.restore_base_sources(lp,tmp_path/'out',PACKET)


def test_offline_publisher_chain_and_independent_manifest_reverification(tmp_path,monkeypatch):
    real=subprocess.run;calls=[]
    def run(command,*args,**kwargs):
        if command[0]=='cosign':
            calls.append(command)
            return subprocess.CompletedProcess(command,0,json.dumps([{'critical':{'image':{'docker-manifest-digest':publisher.INDEX}},'optional':{'sha':COMMIT,'repo':'argoproj/argo-cd'}}]),'')
        assert command[0]=='git','Unexpected external process'
        return real(command,*args,**kwargs)
    monkeypatch.setattr(subprocess,'run',run)
    monkeypatch.setenv('ARGO_INPUTS',str(PACKET));monkeypatch.setenv('GITHUB_ACTIONS','true')
    publisher.main(tmp_path/'auth',packet=PACKET)
    raw=(tmp_path/'auth/install.yaml').read_bytes()
    assert len(raw)==2117024 and hashlib.sha256(raw).hexdigest()=='22b404352546b3bd000cd8354de793e8ca748fc8f3b2798cefe397dc4cafef27'
    assert verifier.main([tmp_path/'auth/install.yaml',tmp_path/'auth/auth.json',D.parent/'argocd/manifests.yaml',D.parent/'argocd/crds.yaml',tmp_path/'verified.json'])==0
    assert len(calls)==2 and all(publisher.IDENT in c and f'{publisher.REPO}@{publisher.INDEX}' in c for c in calls)


def test_signed_commit_must_match_pinned_packet():
    with pytest.raises(ValueError,match='Signed publisher commit'):
        offline.upstream_install(PACKET,'a'*40)


def test_hosted_missing_offline_packet_is_terminal(tmp_path,monkeypatch):
    monkeypatch.setenv('GITHUB_ACTIONS','true')
    with pytest.raises(SystemExit,match='offline packet'):base.main(D/'apk-lock.json',tmp_path/'base')
    with pytest.raises(SystemExit,match='offline packet'):publisher.main(tmp_path/'auth')


def test_418_is_not_retried():
    class Opener:
        calls=0
        def add_handler(self,h):self.handler=h
        def open(self,url,timeout):
            self.calls+=1;self.handler.https_request(None)
            raise urllib.error.HTTPError(url,418,'no retry',{},None)
    op=Opener()
    with pytest.raises(AcquisitionError):Budget(100,3).get(op,'https://gitlab.alpinelinux.org/pinned')
    assert op.calls==1


def test_workflows_restore_packet_before_consumption():
    release=(ROOT/'.github/workflows/release-controllers.yml').read_text()
    start=release.index('Restore pinned controller packet')
    block=release[start:release.index('\n      - name: Build offline',start)]
    assert block.index('--restore')<block.index('fetch_inputs.py')<block.index('fetch_base_sources.py')
    assert block.count('--packet-dir "$ARGO_INPUTS"')==2
    for file in ('release-controllers.yml','hosted-k8s-acceptance.yml'):
        text=(ROOT/'.github/workflows'/file).read_text()
        assert 'authenticate_upstream.py "$RUNNER_TEMP/argo-upstream" --packet-dir "$ARGO_INPUTS"' in text
        yaml.safe_load(text)


def test_remaining_registry_index_uses_bounded_shared_transport(monkeypatch):
    import bounded_acquisition,argocd_compat
    calls=[]
    class B:
        def __init__(self,cap,requests,seconds):calls.append((cap,requests,seconds))
        def get(self,opener,url):
            assert ('Accept','application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json') in opener.addheaders
            assert url.endswith(argocd_compat.INDEX)
            import urllib.request
            redirect=next(h for h in opener.handlers if isinstance(h,urllib.request.HTTPRedirectHandler))
            response=io.BytesIO(b'redirect body must not be drained')
            redirect.redirect_request(urllib.request.Request(url),response,302,'redirect',{},url)
            assert response.closed
            return b'index bytes remain subject to reconcile()'
    monkeypatch.setattr(bounded_acquisition,'Budget',B)
    assert argocd_compat.fetch_index()==b'index bytes remain subject to reconcile()'
    assert calls==[(2_000_000,6,100)]


def test_acceptance_acquires_only_consumed_chart_materials_with_same_trust_gate():
    text=(ROOT/'.github/workflows/hosted-k8s-acceptance.yml').read_text()
    assert 'controllers-quarantine' not in text and 'controller-quarantine' not in text
    assert 'controllers-plan' in text and 'hosted_k8s_acceptance.py verify-controllers' in text
    assert 'verify_chart_trust.py --fetch-dir "$RUNNER_TEMP/chart-inputs" --helm-verify' in text
    # No other consumer uses the removed quarantined legacy blobs; signed releases/node remain mandatory.
    assert 'verify-controller-release' in text and 'verify-release' in text
    assert 'controller-quarantine' not in (ROOT/'scripts/ci/hosted_k8s_acceptance.py').read_text()
