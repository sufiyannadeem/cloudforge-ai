"""Synthetic auth claims cannot substitute for live publisher verification."""
import hashlib,json,runpy
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def verifier(tmp_path,monkeypatch):
    directory=ROOT/'deploy/release/valkey-core';monkeypatch.syspath_prepend(str(directory))
    v=runpy.run_path(str(directory/'verify_argocd_manifests.py'))
    import authenticate_upstream as publisher
    raw=b'synthetic untrusted upstream manifest'
    upstream=tmp_path/'install.yaml';upstream.write_bytes(raw)
    claims={'certificate_identity':v['IDENT'],'oidc_issuer':v['ISSUER'],'image_index':v['INDEX'],
            'source_commit':'a'*40,'blob_id':hashlib.sha1(b'blob %d\0'%len(raw)+raw,usedforsecurity=False).hexdigest(),
            'install_yaml_sha256':hashlib.sha256(raw).hexdigest()}
    auth=tmp_path/'auth.json';auth.write_text(json.dumps(claims))
    return v,publisher,upstream,auth,claims

def test_self_asserted_authentication_json_denied(verifier,monkeypatch):
    v,publisher,upstream,auth,claims=verifier
    def deny(out):raise RuntimeError('synthetic publisher signature failure')
    monkeypatch.setattr(publisher,'main',deny)
    assert 'publisher signature/source verification failed' in v['authenticate'](upstream,auth)

def test_fresh_publisher_bytes_must_match(verifier,monkeypatch):
    v,publisher,upstream,auth,claims=verifier
    def different(out):
        out.mkdir();(out/'auth.json').write_text(json.dumps(claims));(out/'install.yaml').write_bytes(b'different authenticated bytes')
    monkeypatch.setattr(publisher,'main',different)
    assert 'differ from freshly' in v['authenticate'](upstream,auth)

def test_tampered_source_denied_before_publisher_call(verifier,monkeypatch):
    v,publisher,upstream,auth,claims=verifier
    monkeypatch.setattr(publisher,'main',lambda out:pytest.fail('tampered input reached network'))
    upstream.write_bytes(b'changed')
    assert 'does not match' in v['authenticate'](upstream,auth)
