"""Focused transport fault injection; no network, Docker, credentials or publication."""
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import signal
import ssl
import sys
import tarfile
import time
import urllib.error
import urllib.request

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
sys.path.insert(0, str(ROOT / 'deploy/release/valkey-core'))
import bounded_acquisition as acq


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / 'deploy/release/valkey-core' / (name+'.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Response(io.BytesIO):
    def __init__(self, data=b'ok', headers=None):
        super().__init__(data)
        self.headers = headers or {}


class Opener:
    def __init__(self, events):
        self.events = iter(events)
        self.handlers = []
        self.calls = 0
    def add_handler(self, handler):
        self.handlers.append(handler)
    def open(self, url, timeout):
        self.calls += 1
        for handler in self.handlers:
            handler.https_request(None)
        event = next(self.events)
        if isinstance(event, BaseException):
            raise event
        return event


@pytest.fixture(autouse=True)
def no_wait(monkeypatch):
    monkeypatch.setattr(acq.time, 'sleep', lambda seconds: None)


@pytest.mark.parametrize('error', [TimeoutError(), urllib.error.URLError(TimeoutError()),
    ConnectionResetError(), urllib.error.HTTPError('https://x/?secret',503,'secret',{},None)])
def test_timeout_and_transient_recovery(error):
    b=acq.Budget(8,3);op=Opener([error,Response()])
    assert b.get(op,'https://busybox.net/pinned?secret') == b'ok'
    assert b.requests == 2 and b.reserved_bytes == 18


def test_exhaustion_sanitized(capsys):
    op=Opener([urllib.error.URLError(TimeoutError('PRIVATE TOKEN'))]*3)
    with pytest.raises(acq.AcquisitionError) as exc:
        acq.Budget(8,3).get(op,'https://user:password@busybox.net/pinned?secret=TOKEN')
    output=capsys.readouterr().err+str(exc.value)
    assert op.calls==3
    assert 'busybox.net source=' in output
    for secret in ('PRIVATE','password','TOKEN','secret=','user:'):
        assert secret not in output


@pytest.mark.parametrize('error', [ssl.SSLCertVerificationError('private'),
    urllib.error.HTTPError('https://x',403,'private',{},None), ValueError('redirect policy')])
def test_permanent_errors_do_not_retry(error):
    op=Opener([error])
    with pytest.raises(acq.AcquisitionError):acq.Budget(8,3).get(op,'https://busybox.net/x')
    assert op.calls==1


def test_oversize_and_truncated():
    op=Opener([Response(b'123456789')])
    with pytest.raises(acq.AcquisitionError, match='too large'):
        acq.Budget(8,3).get(op,'https://busybox.net/x')
    assert op.calls==1
    op=Opener([Response(b'a',{'Content-Length':'2'}),Response(b'ok')])
    assert acq.Budget(8,3).get(op,'https://busybox.net/x')==b'ok'


def test_request_cap_includes_redirect_dispatch():
    b=acq.Budget(8,1);op=Opener([TimeoutError(),Response()])
    with pytest.raises(acq.AcquisitionError,match='request cap'):b.get(op,'https://busybox.net/x')
    assert b.requests==1 and b.reserved_bytes==9


def test_wall_timer_interrupts_slow_open(monkeypatch):
    monkeypatch.setattr(acq,'ATTEMPT_SECONDS',0.03)
    class Slow(Opener):
        def open(self,url,timeout):
            self.calls+=1
            self.handlers[0].https_request(None)
            # Real blocking syscall, unaffected by the patched sleep.
            signal.pause()
    op=Slow([]);start=time.monotonic()
    with pytest.raises(acq.AcquisitionError):acq.Budget(8,3,seconds=.07).get(op,'https://busybox.net/x')
    assert time.monotonic()-start<.5
    assert signal.getitimer(signal.ITIMER_REAL)==(0.,0.)


def test_backoff_and_session_deadline(monkeypatch):
    clock=[0.];delays=[]
    monkeypatch.setattr(acq.time,'monotonic',lambda:clock[0])
    def sleep(seconds):delays.append(seconds);clock[0]+=seconds
    monkeypatch.setattr(acq.time,'sleep',sleep)
    b=acq.Budget(8,3,seconds=3);op=Opener([TimeoutError()]*3)
    with pytest.raises(acq.AcquisitionError,match='deadline'):b.get(op,'https://busybox.net/x')
    assert delays==[1] and op.calls==2


def tar_bytes(files):
    out=io.BytesIO()
    with tarfile.open(fileobj=out,mode='w') as t:
        for name,data in files.items():
            info=tarfile.TarInfo(name);info.size=len(data);t.addfile(info,io.BytesIO(data))
    return out.getvalue()


def test_apk_checksum_mismatch_and_404_only_fallback(tmp_path):
    m=load('fetch_inputs');key=b'key';layer=tar_bytes({'etc/apk/keys/key':key})
    lock={'base':{'layer_path':'base.tar','layer_sha256':hashlib.sha256(layer).hexdigest()},
          'apk_key':{'path':'keys/key','sha256':hashlib.sha256(key).hexdigest()},
          'apks':[{'id':'p-1','path':'p.apk','bytes':2,'sha256':hashlib.sha256(b'ok').hexdigest()}]}
    calls=[]
    def bad(url):calls.append(url);return b'xx'
    with pytest.raises(SystemExit,match='hash mismatch'):m.acquire(lock,tmp_path/'bad',bad,lambda _:layer)
    assert len(calls)==1 and not (tmp_path/'bad/p.apk').exists()
    def missing(url):
        if '/main/' in url:raise acq.NotFound('404')
        return b'ok'
    assert m.acquire(lock,tmp_path/'good',missing,lambda _:layer)==2
    def exhausted(url):raise acq.AcquisitionError('exhausted')
    with pytest.raises(acq.AcquisitionError):m.acquire(lock,tmp_path/'exhausted',exhausted,lambda _:layer)


def test_source_checksum_rejected_before_write(tmp_path,monkeypatch):
    m=load('fetch_base_sources');origin=m.ORIGINS
    db='\n\n'.join(f'P:{k}\no:{k}\nc:{"a"*40}\nV:1' for k in origin)+'\n'
    layer=tmp_path/'base.tar';layer.write_bytes(tar_bytes({'lib/apk/db/installed':db.encode()}))
    lock=tmp_path/'lock.json';lock.write_text(json.dumps({'base':{'layer_path':'unused'},'apks':[]}))
    import types
    monkeypatch.setitem(sys.modules,'build_image',types.SimpleNamespace(P=lambda _:str(layer)))
    expected=hashlib.sha512(b'ok').hexdigest()
    ab=f'source="https://busybox.net/pinned"\nsha512sums="{expected}  pinned"\n'.encode()
    archive=tar_bytes({'aports/main/alpine-baselayout/APKBUILD':ab})
    def get(url):
        if url.endswith('APKBUILD'):return ab
        if '/archive/' in url:return archive
        return b'xx'
    monkeypatch.setattr(m,'get',get)
    with pytest.raises(SystemExit,match='sha512 mismatch'):m.main(lock,tmp_path/'out')
    assert not (tmp_path/'out/sources/alpine-baselayout/pinned').exists()


def test_url_policies_and_cached_oversize(tmp_path):
    m=load('fetch_base_sources')
    for url in ('http://busybox.net/x','https://evil.example/x'):
        with pytest.raises(SystemExit):m.get(url)
    for url in ('http://busybox.net/x','https://evil.example/x'):
        with pytest.raises(SystemExit):m.NoRedirect().redirect_request(None,None,302,'',{},url)
    m.CACHE=tmp_path;m.CAP=2;url='https://busybox.net/x'
    (tmp_path/hashlib.sha256(url.encode()).hexdigest()).write_bytes(b'123')
    with pytest.raises(SystemExit,match='cached object too large'):m.get(url)


def test_real_opener_counts_each_redirect(monkeypatch):
    # A real urllib opener dispatch chain, with transport replaced below HTTPS.
    import email.message
    import http.client
    class Wire(io.BytesIO):
        def makefile(self, *args, **kwargs):return self
    class HTTPS(urllib.request.HTTPSHandler):
        def https_open(self, request):
            body=(b'HTTP/1.1 302 Found\r\nLocation: https://busybox.net/final\r\nContent-Length: 999999999\r\n\r\n'
                  if request.full_url.endswith('/start') else b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok')
            response=http.client.HTTPResponse(Wire(body));response.begin();response.url=request.full_url
            response.code=response.status;response.msg=response.reason
            return response
    m=load('fetch_base_sources')
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}),m.NoRedirect(),HTTPS())
    b=acq.Budget(8,3)
    assert b.get(op,'https://busybox.net/start')==b'ok'
    assert b.requests==2 and b.reserved_bytes==18


def test_retry_after_partial_read_discards_bytes():
    class Partial(Response):
        def read(self,n):
            if self.tell():raise ConnectionResetError()
            return super().read(1)
    op=Opener([Partial(b'bad'),Response(b'ok')]);b=acq.Budget(8,3)
    assert b.get(op,'https://busybox.net/x')==b'ok'
    assert b.requests==2 and b.reserved_bytes==18


def test_locked_retry_envelopes_cover_runtime_budgets():
    base=load('fetch_base_sources');apks=load('fetch_inputs')
    inventory=json.loads((ROOT/'deploy/release/argocd/hosted-acquisition-inventory.json').read_text())
    entries=inventory['transfer_and_disk_accounting']['exact_known_pinned_transfers']
    for module,key in ((base,'valkey_base_sources_manifest_files'),(apks,'valkey_core_apks')):
        assert entries[key]['bytes'] >= (module.CAP+1)*module.MAXREQ
        assert entries[key]['requests_max'] >= module.MAXREQ


def test_locked_apk_override_selects_installed_source_commit(tmp_path,monkeypatch):
    m=load('fetch_base_sources');old='a'*40;new='b'*40
    db='\n\n'.join(f'P:{k}\no:{k}\nc:{old}\nV:1-r0' for k in m.ORIGINS)+'\n'
    layer=tmp_path/'base.tar';layer.write_bytes(tar_bytes({'lib/apk/db/installed':db.encode()}))
    lock={'base':{'layer_path':'unused'},'apks':[{'id':'busybox-2-r0','origin':'busybox','aports_commit':new}]}
    lp=tmp_path/'lock.json';lp.write_text(json.dumps(lock))
    import types
    monkeypatch.setitem(sys.modules,'build_image',types.SimpleNamespace(P=lambda _:str(layer)))
    ab=f'source="https://busybox.net/pinned"\nsha512sums="{hashlib.sha512(b"ok").hexdigest()}  pinned"\n'.encode()
    seen=[]
    def get(url):
        seen.append(url)
        if url.endswith('APKBUILD'):return ab
        if '/archive/' in url:
            # The final slash-separated segment is the package name.
            origin=url.split('path=main/')[1]
            return tar_bytes({f'aports/main/{origin}/APKBUILD':ab})
        return b'ok'
    monkeypatch.setattr(m,'get',get);m.main(lp,tmp_path/'out')
    manifest=json.loads((tmp_path/'out/SOURCES.json').read_text())
    busy=next(p for p in manifest['packages'] if p['origin']=='busybox')
    assert busy['aports_commit']==new and busy['version']=='2-r0'
    assert any(new+'/main/busybox/APKBUILD' in url for url in seen)
    assert not any(old+'/main/busybox/APKBUILD' in url for url in seen)


def test_helper_is_controller_local_and_cli_imports_are_isolated(tmp_path):
    import subprocess
    expected=ROOT/'deploy/release/valkey-core/bounded_acquisition.py'
    assert Path(acq.__file__).resolve()==expected
    assert not (ROOT/'scripts/bounded_acquisition.py').exists()
    for name in ('fetch_inputs.py','fetch_base_sources.py'):
        script=ROOT/'deploy/release/valkey-core'/name
        result=subprocess.check_output([sys.executable,'-I','-c',
            'import runpy,sys; runpy.run_path(sys.argv[1],run_name="import_only"); print(sys.modules["bounded_acquisition"].__file__)',
            str(script)],cwd=tmp_path,text=True,timeout=10)
        assert Path(result.strip()).resolve()==expected
