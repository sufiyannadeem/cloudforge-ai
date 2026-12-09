"""Synthetic bounded acquisition tests. No network or real approval."""
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import runpy

import pytest

ROOT=Path(__file__).resolve().parents[1]
M=runpy.run_path(str(ROOT/'scripts/ci/controller-acquisition.py'))


def lock():
    return {'schema_version':1,'status':'COMPLETE_FOR_QUARANTINE_REVIEW','activation_enabled':False,'blockers':[],
        'objects':[{'id':'fixture','version':'v1','url':'https://github.com/argoproj/argo-helm/releases/download/test/fixture',
        'sha256':hashlib.sha256(b'fixture').hexdigest(),'bytes':7,'license':'synthetic-test-only',
        'publisher_verification':{'method':'official-release-digest','identity':'synthetic-test-not-authority',
                                 'materials':{'release_metadata':'a'*64}}}]}


@pytest.mark.parametrize('attack',['blocked','nullhash','size','license','proof','tag','duplicate','budget'])
def test_incomplete_or_unsafe_inventory_denied(attack):
    d=lock();r=d['objects'][0]
    if attack=='blocked':d['blockers']=['unresolved publisher trust']
    elif attack=='nullhash':r['sha256']=None
    elif attack=='size':r['bytes']=True
    elif attack=='license':r['license']=None
    elif attack=='proof':r['publisher_verification']['materials']={'key':None}
    elif attack=='tag':r['url']='https://quay.io/v2/argoproj/argocd/manifests/latest'
    elif attack=='duplicate':d['objects'].append(copy.deepcopy(r))
    elif attack=='budget':r['bytes']=301*1024*1024
    with pytest.raises(ValueError):M['validate'](d)


def test_protected_approval_hash_and_hosted_boundary(monkeypatch,tmp_path):
    fixture=tmp_path/'controller.json'
    data=lock();data['status']='BLOCKED_METADATA_OR_TRUST';data['blockers']=['synthetic incomplete trust']
    fixture.write_text(json.dumps(data))
    monkeypatch.setitem(M['load'].__globals__,'LOCK',fixture)
    load=lambda: M['load'](fixture)
    with pytest.raises(ValueError):load()
    monkeypatch.setenv('GITHUB_ACTIONS','true');monkeypatch.setenv('RUNNER_ENVIRONMENT','github-hosted')
    with pytest.raises(ValueError,match='approval'):load()
    monkeypatch.setenv('CI_CONTROLLER_ACQUISITION_APPROVED','true')
    monkeypatch.setenv('CI_CONTROLLER_ACQUISITION_LOCK_SHA256','0'*64)
    with pytest.raises(ValueError,match='hash'):load()
    monkeypatch.setenv('CI_CONTROLLER_ACQUISITION_LOCK_SHA256',hashlib.sha256(fixture.read_bytes()).hexdigest())
    with pytest.raises(ValueError,match='incomplete'):load()
    with pytest.raises(ValueError):M['load']('/tmp/alternate-lock.json')


@pytest.mark.parametrize('value',['http://github.com/file','https://github.com@evil.invalid/file',
 'https://127.0.0.1/a','https://raw.githubusercontent.com/org/repo/main/a',
 'https://github.com/a?credential=secret','https://registry-1.docker.io/v2/library/redis/manifests/8.6.4',
 'https://github.com/a\\b'])
def test_url_and_redirect_restrictions(value):
    with pytest.raises(ValueError):M['checked_url'](value)


def test_exact_bytes_hash_quarantine_no_execution_or_exports(tmp_path,monkeypatch):
    monkeypatch.setenv('RUNNER_TEMP',str(tmp_path));d=lock()
    class Opener:
        def open(self,*args,**kwargs):return io.BytesIO(b'fixture')
    monkeypatch.setattr(M['urllib'].request,'build_opener',lambda *a:Opener())
    result=M['quarantine'](d,'b'*64,tmp_path/'quarantine')
    assert result['execution_allowed'] is False and result['publisher_authenticated'] is False
    assert (tmp_path/'quarantine').stat().st_mode & 0o777 == 0o700
    assert (tmp_path/'quarantine'/d['objects'][0]['sha256']).stat().st_mode & 0o777 == 0o400
    assert 'GITHUB_ENV' not in result
    with pytest.raises(FileExistsError):M['quarantine'](d,'b'*64,tmp_path/'quarantine')


@pytest.mark.parametrize('data',[b'too long',b'short',b'changed'])
def test_tampering_short_or_oversized_stream_denied(tmp_path,monkeypatch,data):
    class Opener:
        def open(self,*args,**kwargs):return io.BytesIO(data)
    monkeypatch.setattr(M['urllib'].request,'build_opener',lambda *a:Opener())
    with pytest.raises(ValueError):M['download'](lock()['objects'][0],tmp_path/'download')


def test_symlink_paths_duplicate_json_and_digest_dedup(tmp_path,monkeypatch):
    monkeypatch.setenv('RUNNER_TEMP',str(tmp_path));d=lock()
    link=tmp_path/'link';link.symlink_to(tmp_path,target_is_directory=True)
    with pytest.raises(ValueError):M['quarantine'](d,'b'*64,link/'output')
    with pytest.raises(ValueError):M['quarantine'](d,'b'*64,tmp_path.parent/'outside')
    with pytest.raises(ValueError):M['strict_json']('{"sha256":"a","sha256":"b"}')
    r=copy.deepcopy(d['objects'][0]);r['id']='alias';d['objects'].append(r)
    assert M['validate'](d)==7


def test_redirect_strips_sensitive_headers():
    source = (
        "https://github.com/example/project/releases/download/v1/asset"
    )
    target = (
        "https://release-assets.githubusercontent.com/"
        "github-production-release-asset-123/example?fixture=1"
    )
    req = M["urllib"].request.Request(
        source,
        headers={
            "Authorization": "Bearer synthetic",
            "Proxy-Authorization": "synthetic",
            "Cookie": "fixture=1",
        },
    )
    req.add_unredirected_header(
        "Authorization", "Bearer unredirected-fixture"
    )

    result = M["Redirect"]().redirect_request(
        req, None, 302, "redirect", {}, target
    )

    assert result.full_url == target
    assert not any(
        name.lower() in {
            "authorization", "proxy-authorization", "cookie"
        }
        for name, _ in result.header_items()
    )


@pytest.mark.parametrize("target", [
    "https://quay.io/approved",
    "https://evil.invalid/object",
    "https://169.254.169.254/latest/meta-data/",
    "https://registry-1.docker.io/v2/",
])
def test_unapproved_registry_redirect_denied(target):
    req = M["urllib"].request.Request(
        "https://registry-1.docker.io/v2/kindest/node/blobs/sha256:"
        + "a" * 64,
        headers={"Authorization": "Bearer synthetic"},
    )
    with pytest.raises(ValueError):
        M["Redirect"]().redirect_request(
            req, None, 302, "redirect", {}, target
        )


def test_kubernetes_redirect_preserves_exact_pin():
    source = (
        "https://dl.k8s.io/release/v1.35.11/bin/linux/amd64/kubectl"
    )
    target = source.replace("dl.k8s.io", "cdn.dl.k8s.io")

    assert M["checked_redirect"](source, target) == target

    for unsafe in (
        target.replace("kubectl", "kubelet"),
        target + "?unexpected=1",
        target.replace("https://", "http://"),
    ):
        with pytest.raises(ValueError):
            M["checked_redirect"](source, unsafe)



@pytest.mark.parametrize('repo',['kindest/node','library/alpine','library/python'])
def test_anonymous_registry_token_is_scoped_and_never_persisted(tmp_path,monkeypatch,capsys,repo):
    calls=[]
    class Opener:
        def open(self,req,**kwargs):
            calls.append(req)
            if isinstance(req,str):return io.BytesIO(b'{"token":"synthetic-anonymous-token"}')
            assert req.get_header('Authorization')=='Bearer synthetic-anonymous-token'
            return io.BytesIO(b'fixture')
    monkeypatch.setattr(M['urllib'].request,'build_opener',lambda *a:Opener())
    record=lock()['objects'][0]
    record['url']='https://registry-1.docker.io/v2/'+repo+'/blobs/sha256:'+record['sha256']
    M['download'](record,tmp_path/'object')
    assert 'auth.docker.io/token?' in calls[0] and repo.replace('/','%2F') in calls[0]
    assert (tmp_path/'object').read_bytes()==b'fixture'
    assert not capsys.readouterr().out
    record['url']=record['url'].replace(repo,'evil/project')
    with pytest.raises(ValueError):M['download'](record,tmp_path/'other')


def test_failed_quarantine_has_no_success_receipt_and_total_budget_denies(tmp_path,monkeypatch):
    monkeypatch.setenv('RUNNER_TEMP',str(tmp_path))
    class Opener:
        def open(self,*args,**kwargs):return io.BytesIO(b'bad')
    monkeypatch.setattr(M['urllib'].request,'build_opener',lambda *a:Opener())
    with pytest.raises(ValueError):M['quarantine'](lock(),'b'*64,tmp_path/'failed')
    assert not (tmp_path/'failed/receipt.json').exists()
    d=lock();d['objects']=[]
    for i in range(9):
        r=lock()['objects'][0];r.update(id='fixture-'+str(i),bytes=300*1024*1024,sha256=hashlib.sha256(str(i).encode()).hexdigest());d['objects'].append(r)
    with pytest.raises(ValueError,match='Total'):M['validate'](d)


def test_status_or_approval_flags_cannot_complete_missing_verification_materials():
    actual=lock();actual['objects'][0]['publisher_verification']['materials']={'release_metadata':None}
    actual['status']='COMPLETE_FOR_QUARANTINE_REVIEW';actual['blockers']=[]
    with pytest.raises(ValueError):M['validate'](actual)


@pytest.mark.parametrize('path',[
 '/release/stable/bin/linux/amd64/kubectl', '/release/v1.35.11/bin/linux/arm64/kubectl',
 '/release/v1.35.11/kubernetes-server-linux-amd64.tar.gz', '/release/v1.35.11/bin/linux/amd64/bash',
 '/release/v1.35.11/bin/linux/amd64/kubectl?token=value'])
def test_kubernetes_extension_rejects_unbounded_or_unapproved_inputs(path):
    with pytest.raises(ValueError):M['checked_url']('https://dl.k8s.io'+path)


def test_current_patch_kubernetes_metadata_extension_preserves_pin_and_redirect_boundaries():
    url='https://dl.k8s.io/release/v1.35.11/bin/linux/amd64/kubectl'
    assert M['checked_url'](url)==url
    redirected=url.replace('dl.k8s.io','cdn.dl.k8s.io')
    assert M['checked_url'](redirected,redirect=True)==redirected
    with pytest.raises(ValueError):M['checked_url'](redirected)
    with pytest.raises(ValueError):M['checked_url'](url.replace('dl.k8s.io','evil.invalid'),redirect=True)


@pytest.mark.parametrize('path',['/helm-latest-linux-amd64.tar.gz','/helm-v3.20.0-linux-arm64.tar.gz','/arbitrary.sh'])
def test_helm_adapter_remains_exact_release_only(path):
    with pytest.raises(ValueError):M['checked_url']('https://get.helm.sh'+path)


def test_existing_helm_pin_is_supported_without_url_bypass():
    actual=json.loads((ROOT/'ci/integration-acquisition.json').read_bytes())
    record=actual['artifacts']['helm']
    assert M['checked_url'](record['url'])==record['url']


@pytest.mark.parametrize("url", [
    "https://@github.com/org/repo/releases/download/v1/a",
    "https://github.com/org/repo/releases/download/v1/../a",
    "https://github.com/org/repo/releases/download/v1/%2e%2e/a",
    "https://github.com/org/repo/releases/download/v1/%252e%252e/a",
    "https://github.com/org/repo/releases/download/v1/%5cfile",
    "https://github.com/org/repo/releases/download/v1/%00file",
    "https://github.com/org/repo/releases/download/v1/a\x7f",
    "https://registry-1.docker.io/v2/evil/project/blobs/sha256:" + "a"*64,
])
def test_ambiguous_acquisition_urls_denied(url):
    with pytest.raises(ValueError):
        M["checked_url"](url)


@pytest.mark.parametrize("url", [
    "https://169.254.169.254/latest/meta-data/",
    "https://127.0.0.1/private",
    "https://github.com@evil.invalid/object",
    "https://quay.io/%2e%2e/private",
    "https://quay.io/%5cprivate",
])
def test_unsafe_redirect_targets_denied(url):
    with pytest.raises(ValueError):
        M["checked_url"](url, redirect=True)


def test_unapproved_registry_never_opens_network(
    tmp_path, monkeypatch
):
    record = lock()["objects"][0]
    record["url"] = (
        "https://registry-1.docker.io/v2/evil/project/blobs/sha256:"
        + record["sha256"]
    )

    class Opener:
        def open(self, *args, **kwargs):
            pytest.fail("Unauthorized network request")

    monkeypatch.setattr(
        M["urllib"].request,
        "build_opener",
        lambda *args: Opener(),
    )

    with pytest.raises(ValueError):
        M["download"](record, tmp_path / "object")

    assert not (tmp_path / "object").exists()


@pytest.mark.parametrize("repo", [
    "kindest/node",
    "library/redis",
    "library/alpine",
    "library/python",
])
def test_exact_registry_token_scope(repo):
    from urllib.parse import urlsplit, parse_qs

    url = urlsplit(M["registry_token_url"](repo))

    assert url.scheme == "https"
    assert url.netloc == "auth.docker.io"
    assert url.path == "/token"
    assert parse_qs(url.query) == {
        "service": ["registry.docker.io"],
        "scope": ["repository:" + repo + ":pull"],
    }


def test_unapproved_token_scope_denied():
    with pytest.raises(ValueError):
        M["registry_token_url"]("evil/project")


def test_registry_token_redirect_denied():
    handler = M["DenyTokenRedirect"]()
    request = M["urllib"].request.Request(
        M["registry_token_url"]("library/redis")
    )

    with pytest.raises(ValueError):
        handler.redirect_request(
            request, None, 302, "redirect", {},
            "https://github.com/object"
        )


def test_cosign_keyless_tarball_sha256_binding_enforced():
    d = lock()
    r = d["objects"][0]
    r["url"] = (
        "https://raw.githubusercontent.com/kubernetes/kubernetes/"
        "42b327bab2956b1f7dc113805ac73065e6a7866e/api/openapi-spec/swagger.json"
    )
    r["publisher_verification"] = {
        "method": "cosign-keyless+tarball-sha256",
        "identity": "krel-staging@k8s-releng-prod.iam.gserviceaccount.com",
        "materials": {
            "kubernetes_src_certificate": "a" * 64,
            "kubernetes_src_sha256_file": "b" * 64,
            "kubernetes_src_signature": "c" * 64,
            "kubernetes_src_tar_gz": "d" * 64,
            "release_metadata": "e" * 64,
            "source_release_binding": "f" * 64,
            "swagger_json_sha256": r["sha256"],
            "verified_trusted_root": "1" * 64,
        },
    }
    assert M["validate"](d) == 7

    bad_missing = copy.deepcopy(d)
    del bad_missing["objects"][0]["publisher_verification"]["materials"]["verified_trusted_root"]
    with pytest.raises(ValueError, match="incomplete|mismatch"):
        M["validate"](bad_missing)

    bad_digest = copy.deepcopy(d)
    bad_digest["objects"][0]["publisher_verification"]["materials"]["swagger_json_sha256"] = "2" * 64
    with pytest.raises(ValueError, match="swagger_json_sha256"):
        M["validate"](bad_digest)

