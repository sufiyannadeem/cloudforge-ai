import json,sys,yaml
from datetime import datetime,timezone
from pathlib import Path
D=Path(__file__).resolve().parents[1];sys.path.insert(0,str(D))
import argocd_k8s_integration as K,vuln_intel_gate as V
def test_monitor_redaction_drops_keys_values_and_auth():
    r=K.redact_line('1700000000.1 [0 10.0.0.5:4000] "SET" "secret-key" "secret-value"');assert r==('1700000000.1','10.0.0.5','set') and 'secret' not in str(r)
    assert K.redact_line('1.2 [0 10.0.0.5:4000] "auth" "hunter2"')[2]=='auth' and 'hunter2' not in str(K.redact_line('1.2 [0 10.0.0.5:4000] "auth" "hunter2"'))
    assert K.redact_line('garbage') is None
def test_evidence_counts_only_cache_ops_from_the_pod_ip():
    rec=[('1','10.0.0.5','hello'),('2','10.0.0.5','auth'),('3','10.0.0.6','get'),('4','10.0.0.7','hset'),('5','10.0.0.7','set')]
    ev=K.monitor_evidence(rec,{'a':'10.0.0.5','b':'10.0.0.6','c':'10.0.0.7'});assert ev=={'a':[],'b':['get'],'c':['hset','set']}
def test_evaluate_fails_closed_on_missing_or_false():
    req=K.required_checks();ok={c:True for c in req};assert K.evaluate(ok,req)['status']=='PASS'
    assert K.evaluate({k:v for k,v in ok.items() if k!='neg:plaintext'},req)['status']=='FAIL'
    assert K.evaluate({**ok,'neg:plaintext':False},req)['status']=='FAIL' and K.evaluate({**ok,'x':'yes'},req)['status']=='FAIL'
def test_negatives_are_only_run_after_positive_control():
    src=Path(K.__file__).read_text();assert src.index("checks['positive_control_handshake']=probe")<src.index("checks['neg:no_client_cert']")
def test_prepare_substitutes_only_the_valkey_image():
    docs=[d for d in yaml.safe_load_all(K.prepare('cloudforge-valkey-core:final')) if d]
    imgs={c['image'] for d in docs if d['kind'] in('Deployment','StatefulSet','Job') for c in d['spec']['template']['spec']['containers']}
    assert 'cloudforge-valkey-core:final' in imgs and all('@sha256:' in i for i in imgs-{'cloudforge-valkey-core:final'})
def test_refuses_to_run_off_hosted_runner(monkeypatch,tmp_path):
    monkeypatch.delenv('GITHUB_ACTIONS',raising=False);monkeypatch.delenv('ARGOCD_K8S_ALLOW_LOCAL',raising=False)
    import pytest
    with pytest.raises(SystemExit):K.run(str(tmp_path/'o'),'x')
def test_pinned_inputs_are_digests():
    assert '@sha256:' in K.HELPER and len(K.KIND_SHA)==64
def test_vuln_intel_gate(tmp_path):
    m=tmp_path/'m.json';now=datetime(2026,11,28,10,tzinfo=timezone.utc)
    def write(updated,downloaded):
        m.write_text(json.dumps({'Version':2,'NextUpdate':'2026-11-29T13:00:00Z','UpdatedAt':updated,'DownloadedAt':downloaded}))
    write('2026-11-27T13:04:37.454241928Z','2026-11-28T09:00:00.123456789Z');assert V.main(str(m),str(tmp_path/'o'),now)==0
    write('2026-11-27T13:04:37Z','2026-11-27T17:35:18Z');assert V.main(str(m),str(tmp_path/'o'),now)==1
    write('2026-11-20T13:04:37Z','2026-11-28T09:00:00Z');assert V.main(str(m),str(tmp_path/'o'),now)==1
    m.write_text('not json');assert V.main(str(m),str(tmp_path/'o'),now)==1
    assert json.loads((tmp_path/'o').read_text())['violations']

import pytest,json as _j
def test_node_lock_absent_fails_closed(tmp_path):
    with pytest.raises(SystemExit,match='refusing to substitute'):K.load_node(tmp_path/'none.json')
@pytest.mark.parametrize('ver',['1.35.8','1.36.4','1.35.10','x'])
def test_vulnerable_or_other_minor_node_rejected(tmp_path,ver):
    f=tmp_path/'l.json';f.write_text(_j.dumps({'version':ver,'image':'kindest/node@sha256:'+'a'*64,'source':'s'}))
    with pytest.raises(SystemExit,match='vulnerable/unapproved'):K.load_node(f)
def test_patched_digest_pinned_node_accepts_exact_sources_only(tmp_path):
    f=tmp_path/'l.json'
    lock={'version':'1.35.11','image':'ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:'+'a'*64,
          'source':{'build_revision':'a'*40,'materials_sha256':'b'*64,
                    'kubernetes_commit':'42b327bab2956b1f7dc113805ac73065e6a7866e',
                    'kind_commit':'407a9675e6d9af1200b5f57f9ca52ec6cdacce74'}}
    f.write_text(_j.dumps(lock))
    assert K.load_node(f)==lock
    f.write_text(_j.dumps(dict(lock,source='pretend evidence')))
    with pytest.raises(SystemExit):
        K.load_node(f)
    f.write_text(_j.dumps(dict(lock,image='kindest/node:v1.35.11')))
    with pytest.raises(SystemExit):
        K.load_node(f)


def test_kind_load_ref_retags_immutable_digest_and_verifies_image_id(monkeypatch):
    from types import SimpleNamespace
    import pytest
    digest = '9' * 64
    ref = f'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:{digest}'
    expected_id = 'sha256:' + 'f' * 64
    calls = []

    def fake_sh(*args, **kwargs):
        calls.append(args)
        if args[:3] == ('docker', 'image', 'inspect'):
            return SimpleNamespace(stdout=expected_id + '\n', stderr='', returncode=0)
        return SimpleNamespace(stdout='', stderr='', returncode=0)

    monkeypatch.setattr(K, 'sh', fake_sh)
    assert K._kind_load_ref(ref, 'valkey-core', expected_id) == f'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core:ctrl-{digest[:12]}'
    assert calls[0] == ('docker', 'tag', ref, f'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core:ctrl-{digest[:12]}')
    assert K._kind_load_ref('cloudforge-valkey-core:release', 'valkey-core', expected_id) == 'cloudforge-valkey-core:release'

    monkeypatch.setattr(K, 'sh', lambda *a, **k: SimpleNamespace(stdout='sha256:' + '0' * 64 + '\n', stderr='', returncode=0))
    with pytest.raises(RuntimeError, match='Retagged valkey-core image ID mismatch'):
        K._kind_load_ref(ref, 'valkey-core', expected_id)


def test_verify_kind_loaded_images_enforces_single_node_and_exact_crictl_id(monkeypatch):
    from types import SimpleNamespace
    import pytest
    vid = 'sha256:' + '1' * 64
    aid = 'sha256:' + '2' * 64
    crictl_out = _j.dumps({'images': [
        {'id': vid, 'repoTags': ['ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core:ctrl-aaaaaaaaaaaa']},
        {'id': aid, 'repoTags': ['docker.io/library/cloudforge-argocd:release']},
    ]})
    monkeypatch.setattr(K, 'kc', lambda *a, **k: SimpleNamespace(stdout=_j.dumps({'items': [{'metadata': {'name': 'argocd-it-control-plane'}}]})))
    monkeypatch.setattr(K, 'sh', lambda *a, **k: SimpleNamespace(stdout=crictl_out, stderr='', returncode=0))
    K._verify_kind_loaded_images({
        'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core:ctrl-aaaaaaaaaaaa': vid,
        'cloudforge-argocd:release': aid,
    })
    with pytest.raises(RuntimeError, match='missing on Kind node argocd-it-control-plane'):
        K._verify_kind_loaded_images({'ghcr.io/sufiyannadeem/cloudforge-ai/argocd@sha256:' + 'b' * 64: aid})
    for count in (0, 2):
        items = [{'metadata': {'name': f'node-{i}'}} for i in range(count)]
        monkeypatch.setattr(K, 'kc', lambda *a, items=items, **k: SimpleNamespace(stdout=_j.dumps({'items': items})))
        with pytest.raises(RuntimeError, match=f'Expected single-node Kind cluster.*got {count}'):
            K._verify_kind_loaded_images({'cloudforge-argocd:release': aid})


def test_run_loads_and_renders_digest_controllers_via_retagged_local_refs(monkeypatch, tmp_path):
    from types import SimpleNamespace
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('RUNNER_ENVIRONMENT', 'github-hosted')
    monkeypatch.setenv('ARGO_INPUTS', str(tmp_path))
    monkeypatch.setenv('RUNNER_TEMP', str(tmp_path))
    monkeypatch.setattr(K, 'operator_path', lambda p: Path(p))
    monkeypatch.setattr(K, 'authenticate_node', lambda _: None)
    monkeypatch.setitem(K.INPUT_REVIEW, 'TOOLS', {})
    monkeypatch.setattr(K, 'pki', lambda _: {r: tmp_path for r in K.ROLES})
    monkeypatch.setattr(K, 'crds_established', lambda: True)
    monkeypatch.setattr(K, 'failure_diagnostics', lambda: {'pods': []})

    v_digest, a_digest = '1' * 64, '2' * 64
    vref = f'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:{v_digest}'
    aref = f'ghcr.io/sufiyannadeem/cloudforge-ai/argocd@sha256:{a_digest}'
    vid, aid = 'sha256:' + 'a' * 64, 'sha256:' + 'b' * 64
    v_tag = f'ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core:ctrl-{v_digest[:12]}'
    a_tag = f'ghcr.io/sufiyannadeem/cloudforge-ai/argocd:ctrl-{a_digest[:12]}'
    node = K.load_node()
    sh_calls = []
    applied = []

    def fake_sh(*args, **kwargs):
        sh_calls.append(args)
        if args[:3] == ('docker', 'image', 'inspect'):
            return SimpleNamespace(stdout=(vid if args[3] in (vref, v_tag) else aid) + '\n', stderr='', returncode=0)
        if args[:4] == ('docker', 'exec', 'argocd-it-control-plane', 'crictl'):
            return SimpleNamespace(stdout=_j.dumps({'images': [
                {'id': vid, 'repoTags': [v_tag]},
                {'id': aid, 'repoTags': [a_tag]},
            ]}), stderr='', returncode=0)
        return SimpleNamespace(stdout='', stderr='', returncode=0)

    def fake_kc(*args, **kwargs):
        if args[:2] == ('version', '-o'):
            return SimpleNamespace(stdout=_j.dumps({'serverVersion': {'gitVersion': 'v' + node['version']}}), stderr='', returncode=0)
        if args[:2] == ('get', 'nodes'):
            return SimpleNamespace(stdout=_j.dumps({'items': [{'metadata': {'name': 'argocd-it-control-plane'}}]}), stderr='', returncode=0)
        if 'apply' in args and '-f' in args:
            manifest_file = Path(args[args.index('-f') + 1])
            if manifest_file.name == 'm.yaml':
                applied.append(manifest_file.read_text(encoding='utf-8'))
        if 'argocd-redis' in args and 'get' in args:
            raise RuntimeError('stop-after-apply')
        return SimpleNamespace(stdout='', stderr='', returncode=0)

    monkeypatch.setattr(K, 'sh', fake_sh)
    monkeypatch.setattr(K, 'kc', fake_kc)
    monkeypatch.setattr(K, 'wait', lambda fn, secs, what: True if what == 'CRD Established conditions' else fn())
    out = tmp_path / 'out.json'
    assert K.run(out, vref, aref) == 1
    assert any(c[1:4] == ('load', 'docker-image', '--name') and c[5:] == (v_tag, a_tag) for c in sh_calls)
    assert len(applied) == 1
    docs = [d for d in yaml.safe_load_all(applied[0]) if d and d['kind'] in ('Deployment', 'StatefulSet', 'Job')]
    imgs = {(c['image'], c.get('imagePullPolicy')) for d in docs for c in d['spec']['template']['spec'].get('initContainers', []) + d['spec']['template']['spec']['containers']}
    assert imgs == {(v_tag, 'Never'), (a_tag, 'Never')}
    ev = _j.loads(out.read_text(encoding='utf-8'))['evidence']
    assert ev['valkey_image_id'] == vid and ev['argocd_image_id'] == aid
