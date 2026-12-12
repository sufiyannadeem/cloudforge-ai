"""Focused evidence-I/O boundaries; no scans, image builds or remote calls."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta, timezone
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'deploy/release/valkey-core'))
import trivy_evidence as evidence


def test_hash_preserves_exact_binary_bytes(tmp_path):
    data = bytes(range(256))*1024 + b'\x00\xff'
    p = tmp_path/'data';p.write_bytes(data)
    assert evidence.sha(p) == hashlib.sha256(data).hexdigest()
    assert evidence.evidence_bytes(p) == data
    assert evidence.evidence_bytes(p, limit=4) == data[:5]


@pytest.mark.parametrize('form',['dotdot','dot','double-slash','backslash','colon'])
def test_raw_traversal_and_unsafe_components_rejected(tmp_path,form):
    (tmp_path/'data').write_bytes(b'valid')
    paths={'dotdot':str(tmp_path)+'/child/../data','dot':str(tmp_path)+'/./data',
           'double-slash':str(tmp_path)+'//data','backslash':str(tmp_path)+'/x\\data',
           'colon':str(tmp_path)+'/x:data'}
    with pytest.raises((ValueError,OSError)):evidence.sha(paths[form])


def test_cli_file_cannot_authorize_its_own_root():
    # Deliberately non-private and outside the invocation workspace/trusted stores.
    folder=Path(tempfile.mkdtemp(prefix='r20r2-untrusted-'));folder.chmod(0o755)
    try:
        p=folder/'data';p.write_bytes(b'UNAUTHORIZED_CONTENT')
        with pytest.raises(ValueError,match='outside approved'):evidence.sha(p)
        with pytest.raises(ValueError):evidence.verify(folder)
    finally:shutil.rmtree(folder)


@pytest.mark.parametrize('kind',['leaf','parent'])
def test_symlinks_rejected_even_when_target_is_trusted(tmp_path,kind):
    d=tmp_path/'real';d.mkdir();(d/'data').write_bytes(b'target')
    link=tmp_path/'alias'
    link.symlink_to(d/'data' if kind=='leaf' else d,target_is_directory=kind=='parent')
    with pytest.raises((ValueError,OSError)):evidence.sha(link if kind=='leaf' else link/'data')


def test_hardlinks_directories_and_fifo_rejected(tmp_path):
    p=tmp_path/'data';p.write_bytes(b'protected');os.link(p,tmp_path/'alias')
    for f in [p,tmp_path]:
        with pytest.raises((ValueError,OSError)):evidence.sha(f)
    fifo=tmp_path/'fifo';os.mkfifo(fifo)
    with pytest.raises((ValueError,OSError)):evidence.sha(fifo)


@pytest.mark.parametrize('writing',[False,True])
def test_parent_swap_after_authorization_cannot_follow_escape(tmp_path,monkeypatch,writing):
    inside=tmp_path/'inside';inside.mkdir();outside=tmp_path/'outside';outside.mkdir()
    path=inside/'data';(outside/'data').write_bytes(b'DO_NOT_READ_OR_REPLACE')
    if not writing:path.write_bytes(b'authorized')
    original=evidence.operator_path
    def swap(value,**kwargs):
        checked=original(value,**kwargs)
        inside.rename(tmp_path/'previous-inside');inside.symlink_to(outside,target_is_directory=True)
        return checked
    monkeypatch.setattr(evidence,'operator_path',swap)
    with pytest.raises((ValueError,OSError)):
        if writing:
            with evidence.evidence_stream(path,writing=True) as stream:stream.write(b'bad')
        else:evidence.sha(path)
    assert (outside/'data').read_bytes()==b'DO_NOT_READ_OR_REPLACE'


def test_leaf_hardlink_swap_is_rejected_at_descriptor(tmp_path,monkeypatch):
    p=tmp_path/'authorized';p.write_bytes(b'allowed');other=tmp_path/'other';other.write_bytes(b'not allowed')
    original=evidence.operator_path
    def swap(value,**kwargs):
        result=original(value,**kwargs);p.unlink();os.link(other,p);return result
    monkeypatch.setattr(evidence,'operator_path',swap)
    with pytest.raises(ValueError,match='Single-link'):evidence.sha(p)


def test_outputs_remain_exclusive_and_reject_symlink_escapes(tmp_path):
    p=tmp_path/'existing';p.write_bytes(b'unchanged')
    with pytest.raises(FileExistsError):
        with evidence.evidence_stream(p,writing=True):pass
    out=tmp_path/'alias';out.symlink_to(p)
    with pytest.raises((ValueError,OSError)):
        with evidence.evidence_stream(out,writing=True):pass
    assert p.read_bytes()==b'unchanged'


def test_real_cli_snapshot_collect_verify_still_works(tmp_path):
    now=datetime.now(timezone.utc)
    metadata={'Version':2,'UpdatedAt':(now-timedelta(hours=1)).isoformat(),
              'DownloadedAt':(now-timedelta(seconds=1)).isoformat(),'NextUpdate':(now+timedelta(hours=23)).isoformat()}
    meta=tmp_path/'metadata';meta.write_text(json.dumps(metadata))
    start=tmp_path/'start';start.write_text((now-timedelta(seconds=2)).isoformat())
    script=ROOT/'deploy/release/valkey-core/trivy_evidence.py'
    def cli(*args):return subprocess.run([sys.executable,'-I',str(script),*map(str,args)],capture_output=True,text=True)
    for name in evidence.SCANS:
        (tmp_path/name).write_text(json.dumps({'Metadata':{'ImageID':'sha256:'+'a'*64},'Results':[{'Class':'os-pkgs'}]}))
        result=cli('snapshot',meta,tmp_path/(name+'.db-metadata.json'));assert result.returncode==0,result.stderr
    result=cli('collect',meta,start,tmp_path,tmp_path/'trivy-db-metadata.json',tmp_path/'vulnerability-intelligence.json');assert result.returncode==0,result.stderr
    result=cli('verify',tmp_path);assert result.returncode==0,result.stderr
    assert (tmp_path/'trivy-db-metadata.json').read_bytes()==meta.read_bytes()
    assert json.loads((tmp_path/'vulnerability-intelligence.json').read_text())['violations']==[]
    result=cli('snapshot','/etc/passwd',tmp_path/'forbidden-copy');assert result.returncode!=0
    assert not (tmp_path/'forbidden-copy').exists()
