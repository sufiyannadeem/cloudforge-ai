"""Targeted regressions for Kind 1.35.11 node lock/build and hosted Kubernetes acceptance."""
from __future__ import annotations

import copy
import hashlib
import io
import json
from pathlib import Path
import runpy
import subprocess
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
KIND_MOD = runpy.run_path(str(ROOT / "scripts/ci/kind_node_lock.py"))
ACC_MOD = runpy.run_path(str(ROOT / "scripts/ci/hosted_k8s_acceptance.py"))
IT_MOD = runpy.run_path(str(ROOT / "deploy/release/valkey-core/argocd_k8s_integration.py"))

PUB_CONTRACT = Path("/home/nadeem-sufiyan/.local/state/cloudforge/published-portfolio-717eb53d/artifacts/release-contract.json")
PUB_BUNDLE = Path("/home/nadeem-sufiyan/.local/state/cloudforge/published-portfolio-717eb53d/artifacts/release-contract.sigstore.json")
CURRENT_PUB_CONTRACT = Path("/home/nadeem-sufiyan/.local/state/cloudforge/app-publication-41f196a3.SlwXvm/contract-verification.cnunTC/artifacts/release-contract.json")
CURRENT_PUB_BUNDLE = Path("/home/nadeem-sufiyan/.local/state/cloudforge/app-publication-41f196a3.SlwXvm/contract-verification.cnunTC/artifacts/release-contract.sigstore.json")
CURRENT_RELEASE_REVISION = "41f196a35f54aec75126b111a106b912d59d7dc8"
CURRENT_RELEASE_CONTRACT_SHA256 = "b957ef17d7b5ee17b9e55af953cdf9e8dc4f3945a5dc05e6a07c2b210beb14c1"
CURRENT_SEMANTIC_CANDIDATE_SHA256 = "57be79d47a8c2700eeb6652d367c6fbcc86a472affdab3b73e70172297917a47"


def _resolved_materials_lock() -> dict:
    lock = json.loads((ROOT / "deploy/release/argocd/kind-node-materials.lock.json").read_text())
    lock["status"] = "COMPLETE_REVIEWED"
    for name, item in lock["artifacts"].items():
        if item["sha256"] is None:
            payload = f"synthetic-{name}".encode()
            item["sha256"] = hashlib.sha256(payload).hexdigest()
            item["bytes"] = len(payload)
    for name, img in lock["images"].items():
        if img["digest"] is None:
            img["digest"] = f"{img['ref']}@sha256:{'a' * 64}"
    return lock


def test_checked_in_kind_materials_lock_is_complete_and_negative_status_fails_closed():
    lock = json.loads((ROOT / "deploy/release/argocd/kind-node-materials.lock.json").read_text())
    assert KIND_MOD["validate_materials_lock"](lock) == []
    bad = copy.deepcopy(lock)
    bad["status"] = "UNRESOLVED_INPUTS_REQUIRED"
    with pytest.raises(ValueError, match="not ready"):
        KIND_MOD["validate_materials_lock"](bad)


@pytest.mark.parametrize("attack", ["version", "commit", "null_sha", "oversize", "null_img", "bad_url"])
def test_kind_materials_validation_negative_controls(attack):
    lock = _resolved_materials_lock()
    if attack == "version":
        lock["kubernetes_version"] = "1.35.8"
    elif attack == "commit":
        lock["kind_commit"] = "0" * 40
    elif attack == "null_sha":
        lock["artifacts"]["kubeadm"]["sha256"] = None
    elif attack == "oversize":
        lock["artifacts"]["kubeadm"]["bytes"] = 301 * 1024 * 1024
    elif attack == "null_img":
        lock["images"]["etcd"]["digest"] = None
    elif attack == "bad_url":
        lock["artifacts"]["kubeadm"]["url"] = "https://evil.invalid/kubeadm"
    with pytest.raises(ValueError):
        KIND_MOD["validate_materials_lock"](lock)


def test_kind_lock_and_predicate_match_argocd_k8s_integration(tmp_path, monkeypatch):
    lock = _resolved_materials_lock()
    assert KIND_MOD["validate_materials_lock"](lock) == []
    lock_file = tmp_path / "materials.json"
    lock_file.write_text(json.dumps(lock))
    mat_sha = hashlib.sha256(lock_file.read_bytes()).hexdigest()

    # Mock acquire_materials
    for k, item in lock["artifacts"].items():
        if item["bytes"] < 64:
            pass
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))

    class FakeOpener:
        def open(self, req, timeout=60):
            for item in lock["artifacts"].values():
                if item["url"] == req.full_url:
                    return io.BytesIO(b"x" * item["bytes"])
            raise AssertionError(f"Unexpected URL {req.full_url}")

    # Test size/hash mismatch rejection on real payload vs 'x'*bytes
    with pytest.raises(ValueError, match="hash mismatch"):
        KIND_MOD["acquire_materials"](lock_file, tmp_path / "out", opener_fn=lambda: FakeOpener())

    img = f"ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:{'b' * 64}"
    node_lock = KIND_MOD["generate_kind_node_lock"](img, "1.35.11", "c" * 40, mat_sha)
    nl_path = tmp_path / "kind-node.lock.json"
    nl_path.write_text(json.dumps(node_lock))
    loaded = IT_MOD["load_node"](nl_path)
    assert loaded == node_lock
    pred = KIND_MOD["build_kind_node_predicate"]("1.35.11", "c" * 40, mat_sha)
    assert {"version": loaded["version"], **loaded["source"]} == pred


def test_kind_and_acceptance_zero_cash_and_env_guards(monkeypatch, tmp_path):
    lock = _resolved_materials_lock()
    lock_file = tmp_path / "kind-node-materials.lock.json"
    lock_file.write_text(json.dumps(lock))
    monkeypatch.setitem(KIND_MOD["verify_zero_cash_and_env"].__globals__, "DEFAULT_MATERIALS_LOCK", lock_file)

    env = {
        "GITHUB_ACTIONS": "true",
        "RUNNER_ENVIRONMENT": "github-hosted",
        "GITHUB_REF": "refs/heads/main",
        "GITHUB_REPOSITORY": "sufiyannadeem/cloudforge-ai",
        "CI_CONTROLLER_ZERO_CASH_VERIFIED": "true",
        "CI_KIND_MATERIALS_LOCK_SHA256": hashlib.sha256(lock_file.read_bytes()).hexdigest(),
        "CI_ACQUISITION_APPROVED": "true",
        "CI_CONTROLLER_ACQUISITION_APPROVED": "true",
        "CI_ACQUISITION_LOCK_SHA256": "1" * 64,
        "CI_CONTROLLER_ACQUISITION_LOCK_SHA256": "2" * 64,
        "HOSTED_EXECUTION_LOCK_SHA256": "3" * 64,
        "SEMANTIC_CANDIDATE_SHA256": "4" * 64,
    }
    for k, v in env.items():
        monkeypatch.setenv(k, v)

    def good_api(path):
        if path == "repos/sufiyannadeem/cloudforge-ai":
            return {"private": False, "visibility": "public", "owner": {"login": "sufiyannadeem"}}
        if path == "repos/sufiyannadeem/cloudforge-ai/environments/release-verification":
            return {"can_admins_bypass": False, "protection_rules": [{"type": "required_reviewers", "reviewers": [{"id": 1}]}]}
        raise AssertionError(path)

    assert KIND_MOD["verify_zero_cash_and_env"](api_fn=good_api)["status"] == "ENV_OK"
    assert ACC_MOD["verify_zero_cash_and_environment"](api_fn=good_api)["status"] == "ZERO_CASH_AND_ENV_VERIFIED"

    # Negative controls: private repo, missing zero-cash var, admin bypass enabled
    def private_api(path):
        if path == "repos/sufiyannadeem/cloudforge-ai":
            return {"private": True, "visibility": "private", "owner": {"login": "sufiyannadeem"}}
        return good_api(path)

    with pytest.raises(ValueError, match="public repository"):
        ACC_MOD["verify_zero_cash_and_environment"](api_fn=private_api)

    monkeypatch.setenv("CI_CONTROLLER_ZERO_CASH_VERIFIED", "false")
    with pytest.raises(ValueError, match="CI_CONTROLLER_ZERO_CASH_VERIFIED"):
        KIND_MOD["verify_zero_cash_and_env"](api_fn=good_api)
    monkeypatch.setenv("CI_CONTROLLER_ZERO_CASH_VERIFIED", "true")

    def bypass_api(path):
        if path.endswith("release-verification"):
            return {"can_admins_bypass": True, "protection_rules": [{"type": "required_reviewers", "reviewers": [{"id": 1}]}]}
        return good_api(path)

    with pytest.raises(ValueError, match="release-verification"):
        ACC_MOD["verify_zero_cash_and_environment"](api_fn=bypass_api)


def test_infra_only_reuse_delta_allows_infra_and_rejects_app_changes():
    rel_sha = "717eb53d12afab4a69a0c2b278d073972e413f21"
    head_sha = "a" * 40
    assert ACC_MOD["verify_infra_only_reuse_delta"](rel_sha, rel_sha) == []

    def infra_runner(cmd, **kwargs):
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 0, ".github/workflows/hosted-k8s-acceptance.yml\nscripts/ci/kind_node_lock.py\n", "")
        if "rev-parse" in cmd:
            path = cmd[-1].split(":", 1)[1]
            return subprocess.CompletedProcess(cmd, 0, hashlib.sha1(path.encode()).hexdigest() + "\n", "")
        raise AssertionError(cmd)

    assert len(ACC_MOD["verify_infra_only_reuse_delta"](rel_sha, head_sha, runner=infra_runner)) == 2

    def tree_tamper_runner(cmd, **kwargs):
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 0, ".github/workflows/hosted-k8s-acceptance.yml\n", "")
        if "rev-parse" in cmd:
            rev_arg = cmd[-1]
            if rev_arg == f"{head_sha}:services/service-identity":
                return subprocess.CompletedProcess(cmd, 0, "deadbeef" * 5 + "\n", "")
            return subprocess.CompletedProcess(cmd, 0, "1" * 40 + "\n", "")
        raise AssertionError(cmd)

    with pytest.raises(ValueError, match="Transitive build-input tree modified"):
        ACC_MOD["verify_infra_only_reuse_delta"](rel_sha, head_sha, runner=tree_tamper_runner)

    def app_runner(cmd, **kwargs):
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 0, ".github/workflows/hosted-k8s-acceptance.yml\ndeploy/recovery/Postgres.Dockerfile\n", "")
        raise AssertionError(cmd)

    with pytest.raises(ValueError, match="fresh release required"):
        ACC_MOD["verify_infra_only_reuse_delta"](rel_sha, head_sha, runner=app_runner)

    def non_ancestor_runner(cmd, **kwargs):
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(cmd, 1, "", "")
        raise AssertionError(cmd)

    with pytest.raises(ValueError, match="not an ancestor"):
        ACC_MOD["verify_infra_only_reuse_delta"](rel_sha, head_sha, runner=non_ancestor_runner)


def test_reused_47772484905_release_verification_with_mocked_cosign_and_docker(monkeypatch):
    if not PUB_CONTRACT.is_file() or not CURRENT_PUB_CONTRACT.is_file():
        pytest.skip("Published 47772484905/1 or 50080410786/3 evidence directory unavailable")

    rel_mod_path = ROOT / "scripts/release-images.py"
    orig_runpy = ACC_MOD["runpy"].run_path

    def fake_run_path(path, *args, **kwargs):
        mod = orig_runpy(path, *args, **kwargs)
        if Path(path) == rel_mod_path:
            monkeypatch.setitem(mod["verify_contract"].__globals__, "run", lambda *a: "")
            monkeypatch.setitem(mod["verify_signed_image"].__globals__, "run", lambda *a: "")
            monkeypatch.setitem(mod["verify_manifest"].__globals__, "verify_signed_image", lambda *a, **kw: None)
        return mod

    monkeypatch.setattr(ACC_MOD["runpy"], "run_path", fake_run_path)

    def make_api(run_id, attempt, rev):
        def fake_api(path):
            if path == f"repos/sufiyannadeem/cloudforge-ai/actions/runs/{run_id}/attempts/{attempt}":
                return {
                    "head_sha": rev,
                    "head_branch": "main",
                    "event": "workflow_dispatch",
                    "path": ".github/workflows/release-images.yml",
                    "status": "completed",
                    "conclusion": "success",
                }
            raise AssertionError(path)
        return fake_api

    def make_runner(contract):
        pulled = []

        def fake_runner(cmd, **kwargs):
            if cmd[:2] == ["docker", "pull"]:
                pulled.append(cmd[3])
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[:3] == ["docker", "image", "inspect"]:
                ref = cmd[3]
                svc = ref.rsplit("/", 1)[1].split("@")[0]
                if "{{.Id}}" in cmd:
                    return subprocess.CompletedProcess(cmd, 0, contract["provenance"][svc]["image_id"] + "\n", "")
                return subprocess.CompletedProcess(cmd, 0, json.dumps({"Env": []}), "")
            if "merge-base" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if "diff" in cmd:
                return subprocess.CompletedProcess(cmd, 0, ".github/workflows/hosted-k8s-acceptance.yml\n", "")
            if "rev-parse" in cmd:
                return subprocess.CompletedProcess(cmd, 0, "a" * 40 + "\n", "")
            raise AssertionError(cmd)

        return pulled, fake_runner

    # Historical 47772484905/1 carries an older integration-acquisition SHA-256 and must fail closed.
    monkeypatch.setenv("SEMANTIC_CANDIDATE_SHA256", "4ea4a11cd27f224235bb1ad0a864bd65a4e6786877d98eda174ce02672e7b835")
    _, old_runner = make_runner(json.loads(PUB_CONTRACT.read_text()))
    with pytest.raises(ValueError, match="Semantic acquisition contract mismatch"):
        ACC_MOD["verify_reused_application_release"](
            contract_path=PUB_CONTRACT,
            bundle_path=PUB_BUNDLE,
            release_revision=ACC_MOD["DEFAULT_RELEASE_REVISION"],
            release_run_id="47772484905",
            release_run_attempt="1",
            contract_sha256=ACC_MOD["DEFAULT_RELEASE_CONTRACT_SHA256"],
            profile="portfolio",
            head_sha="f" * 40,
            api_fn=make_api("47772484905", "1", ACC_MOD["DEFAULT_RELEASE_REVISION"]),
            runner=old_runner,
            verify_registry_pulls=True,
        )

    # Retained 50080410786/3 binds to the current integration-acquisition.json lock.
    monkeypatch.setenv("SEMANTIC_CANDIDATE_SHA256", CURRENT_SEMANTIC_CANDIDATE_SHA256)
    pulled, cur_runner = make_runner(json.loads(CURRENT_PUB_CONTRACT.read_text()))
    with pytest.raises(ValueError, match="config SHA256 mismatch"):
        ACC_MOD["verify_reused_application_release"](
            contract_path=CURRENT_PUB_CONTRACT,
            bundle_path=CURRENT_PUB_BUNDLE,
            release_revision=CURRENT_RELEASE_REVISION,
            release_run_id="50080410786",
            release_run_attempt="3",
            contract_sha256=CURRENT_RELEASE_CONTRACT_SHA256,
            profile="portfolio",
            head_sha="f" * 40,
            api_fn=make_api("50080410786", "3", CURRENT_RELEASE_REVISION),
            runner=cur_runner,
            verify_registry_pulls=True,
        )
    assert len(pulled) == 1

    res = ACC_MOD["verify_reused_application_release"](
        contract_path=CURRENT_PUB_CONTRACT,
        bundle_path=CURRENT_PUB_BUNDLE,
        release_revision=CURRENT_RELEASE_REVISION,
        release_run_id="50080410786",
        release_run_attempt="3",
        contract_sha256=CURRENT_RELEASE_CONTRACT_SHA256,
        profile="portfolio",
        head_sha="f" * 40,
        api_fn=make_api("50080410786", "3", CURRENT_RELEASE_REVISION),
        runner=cur_runner,
        verify_registry_pulls=False,
    )
    assert res["status"] == "REUSED_RELEASE_VERIFIED"
    assert len(res["images"]) == 9


def test_acceptance_summary_requires_gitops_mtls_and_four_capabilities():
    rel = {"release_revision": "717eb53d" + "0" * 32, "head_sha": "717eb53d" + "0" * 32, "release_run": "47772484905/1", "contract_sha256": "a" * 64}
    ctrl = {"kind_node_image": "ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:" + "b" * 64, "kind_node_version": "1.35.11"}
    good_argo = {
        "status": "PASS",
        "checks": {
            "authorized_project_rbac": True, "app_synced_healthy": True, "second_project_synced": True,
            "cross_project_destination_denied": True, "second_commit_reconciled": True,
            "positive_control_handshake": True, "neg:no_client_cert": True, "neg:rogue_ca_client_cert": True,
            "neg:wrong_server_ca": True, "neg:hostname_mismatch": True, "neg:plaintext": True,
            "positive_control_after_negatives": True,
        },
    }
    caps = {k: True for k in ("ai_kubernetes_agent", "finops_cost_detective", "internal_devops_platform", "terraform_drift_detection", "postgres_tls_and_rbac", "negative_security_controls")}
    good_tenant = {"status": "PASS", "network_traffic_verified": True, "rollouts_quota_verified": True, "cel_regressions_verified": True}
    summary = ACC_MOD["build_acceptance_summary"](release_info=rel, controller_info=ctrl, argocd_k8s_result=good_argo, tenant_checks=good_tenant, capability_checks=caps)
    assert summary["status"] == "PASS" and summary["gitops_and_mtls"]["valkey_mtls_and_negatives_verified"] is True

    for missing_key in ("network_traffic_verified", "rollouts_quota_verified", "cel_regressions_verified"):
        bad_tenant = {**good_tenant, missing_key: False}
        with pytest.raises(ValueError, match="Tenant isolation"):
            ACC_MOD["build_acceptance_summary"](release_info=rel, controller_info=ctrl, argocd_k8s_result=good_argo, tenant_checks=bad_tenant, capability_checks=caps)

    bad_argo = copy.deepcopy(good_argo)
    bad_argo["checks"]["neg:rogue_ca_client_cert"] = False
    with pytest.raises(ValueError, match="GitOps/mTLS proofs"):
        ACC_MOD["build_acceptance_summary"](release_info=rel, controller_info=ctrl, argocd_k8s_result=bad_argo, tenant_checks=good_tenant, capability_checks=caps)


def test_enroll_execution_lock_fails_closed_when_inventory_blocked(tmp_path):
    unpinned = json.loads((ROOT / "deploy/release/argocd/image-inputs.lock.json").read_text())
    unpinned["hosted_packet"]["id"] = None
    unpinned_path = tmp_path / "unpinned-image-inputs.lock.json"
    unpinned_path.write_text(json.dumps(unpinned))
    with pytest.raises(ValueError, match="hosted artifact ID"):
        KIND_MOD["generate_hosted_execution_lock"](
            profile="full",
            image_lock_path=unpinned_path,
            node_lock_path=ROOT / "deploy/release/argocd/kind-node-materials.lock.json",
            inventory_path=ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json",
            total_transfer_bytes=900_000_000,
        )
    img_lock = json.loads((ROOT / "deploy/release/argocd/image-inputs.lock.json").read_text())
    img_lock["hosted_packet"]["id"] = 12345
    img_lock["hosted_packet"]["bytes"] = 435335589
    img_lock["hosted_packet"]["sha256"] = "a" * 64
    il_path = tmp_path / "image-inputs.lock.json"
    il_path.write_text(json.dumps(img_lock))
    blocked_inv = json.loads((ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json").read_text())
    blocked_inv["status"] = "BLOCKED_INCOMPLETE_ACQUISITION_METADATA"
    blocked_inv_path = tmp_path / "blocked-inventory.json"
    blocked_inv_path.write_text(json.dumps(blocked_inv))
    with pytest.raises(ValueError, match="COMPLETE_REVIEWED"):
        KIND_MOD["generate_hosted_execution_lock"](
            profile="full",
            image_lock_path=il_path,
            node_lock_path=ROOT / "deploy/release/argocd/kind-node.lock.json",
            inventory_path=blocked_inv_path,
            total_transfer_bytes=900_000_000,
        )

    complete_inv = json.loads((ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json").read_text())
    complete_inv["status"] = "COMPLETE_REVIEWED"
    complete_inv["exact_total_transfer_bytes"] = 2_500_000_000
    complete_inv["exact_total_requests"] = 120
    complete_inv_path = tmp_path / "complete-inventory.json"
    complete_inv_path.write_text(json.dumps(complete_inv))
    real_img_lock = json.loads((ROOT / "deploy/release/argocd/image-inputs.lock.json").read_text())
    if real_img_lock["hosted_packet"]["id"] is None:
        real_img_lock["hosted_packet"]["id"] = 850136074
    real_il_path = tmp_path / "real-image-inputs.lock.json"
    real_il_path.write_text(json.dumps(real_img_lock))

    exec_lock = KIND_MOD["generate_hosted_execution_lock"](
        profile="full",
        image_lock_path=real_il_path,
        node_lock_path=ROOT / "deploy/release/argocd/kind-node.lock.json",
        inventory_path=complete_inv_path,
        total_transfer_bytes=2_600_000_000,
    )
    assert exec_lock["minimum_free_disk_bytes"] == 8 * 1024 * 1024 * 1024
    rev_mod = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    too_small = {**exec_lock, "minimum_free_disk_bytes": 1_381_445_672}
    small_path = tmp_path / "small-exec.json"
    small_path.write_text(json.dumps(too_small))
    with pytest.raises(ValueError, match="Approved disk is smaller"):
        rev_mod["verify_execution_budget"](
            hashlib.sha256(small_path.read_bytes()).hexdigest(),
            "full",
            policy_path=small_path,
            image_path=real_il_path,
            node_path=ROOT / "deploy/release/argocd/kind-node.lock.json",
            inventory_path=complete_inv_path,
        )


def test_verify_published_controllers_consumes_signed_contract_and_rejects_tamper(tmp_path, monkeypatch):
    rev = "a" * 40
    valkey_id = "sha256:" + "1" * 64
    argo_id = "sha256:" + "2" * 64
    manifest = {
        "revision": rev,
        "run_id": "555",
        "run_attempt": "1",
        "controller_images": {
            "valkey-core": "ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:" + "3" * 64,
            "argocd": "ghcr.io/sufiyannadeem/cloudforge-ai/argocd@sha256:" + "4" * 64,
        },
        "controller_provenance": {"image_id": valkey_id, "archive_sha256": "5" * 64, "gates_index_sha256": "6" * 64},
        "argocd_provenance": {"image_id": argo_id, "archive_sha256": "7" * 64, "gates_index_sha256": "6" * 64, "sbom_sha256": "8" * 64, "inputs_sha256": "9" * 64},
        "publication": {"scope": "synthetic-portfolio-only", "independent_review": False, "approval_sha256": "b" * 64},
    }
    cpath = tmp_path / "controller-contract.json"
    bpath = tmp_path / "controller-contract.sigstore.json"
    cpath.write_text(json.dumps(manifest))
    bpath.write_text("{}")
    csha = hashlib.sha256(cpath.read_bytes()).hexdigest()

    rel_mod_path = ROOT / "scripts/release-images.py"
    orig_run_path = ACC_MOD["runpy"].run_path

    def fake_run_path(path, *a, **kw):
        mod = orig_run_path(path, *a, **kw)
        if Path(path) == rel_mod_path:
            monkeypatch.setitem(mod["verify_contract"].__globals__, "run", lambda *args: "")
            monkeypatch.setitem(mod["verify_controller_contract"].__globals__, "verify_signed_image", lambda *args, **kw: None)
        return mod

    monkeypatch.setattr(ACC_MOD["runpy"], "run_path", fake_run_path)

    def good_api(path):
        return {
            "head_sha": rev,
            "head_branch": "main",
            "event": "workflow_dispatch",
            "path": ".github/workflows/release-controllers.yml",
            "status": "completed",
            "conclusion": "success",
        }

    def good_runner(cmd, **kwargs):
        if cmd[:2] == ["docker", "pull"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[:3] == ["docker", "image", "inspect"]:
            ref = cmd[3]
            return subprocess.CompletedProcess(cmd, 0, (valkey_id if "valkey-core" in ref else argo_id) + "\n", "")
        raise AssertionError(cmd)

    res = ACC_MOD["verify_published_controllers"](
        contract_path=cpath,
        bundle_path=bpath,
        controller_revision=rev,
        controller_run_id="555",
        controller_run_attempt="1",
        contract_sha256=csha,
        profile="portfolio",
        head_sha=rev,
        api_fn=good_api,
        runner=good_runner,
    )
    assert res["status"] == "SIGNED_CONTROLLERS_VERIFIED"

    def bad_id_runner(cmd, **kwargs):
        if cmd[:2] == ["docker", "pull"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[:3] == ["docker", "image", "inspect"]:
            return subprocess.CompletedProcess(cmd, 0, "sha256:" + "0" * 64 + "\n", "")
        raise AssertionError(cmd)

    with pytest.raises(ValueError, match="Pulled controller image ID mismatch"):
        ACC_MOD["verify_published_controllers"](
            contract_path=cpath,
            bundle_path=bpath,
            controller_revision=rev,
            controller_run_id="555",
            controller_run_attempt="1",
            contract_sha256=csha,
            profile="portfolio",
            head_sha=rev,
            api_fn=good_api,
            runner=bad_id_runner,
        )


def test_workflows_structure_guards_and_no_app_rebuild():
    for wf_name in ("kind-node.yml", "hosted-k8s-acceptance.yml"):
        raw = (ROOT / ".github/workflows" / wf_name).read_text()
        wf = yaml.load(raw, Loader=yaml.BaseLoader)
        assert set(wf["on"]) == {"workflow_dispatch"}
        assert wf["permissions"] == {"contents": "read"}
        assert "persist-credentials: false" in raw
        assert "docker/build-push-action" not in raw
        assert "guard-verification-environment.py" in raw
        assert "--only-binary=:all: --require-hashes" in raw
        for job in wf["jobs"].values():
            assert job["environment"] == "release-verification"
            assert job["runs-on"] == "ubuntu-24.04"
            for step in job.get("steps", []):
                uses = step.get("uses", "")
                if uses:
                    assert "@" in uses and len(uses.split("@")[1].split()[0]) == 40

    acc_wf = yaml.load((ROOT / ".github/workflows/hosted-k8s-acceptance.yml").read_text(), Loader=yaml.BaseLoader)
    inputs = acc_wf["on"]["workflow_dispatch"]["inputs"]
    assert inputs["release_revision"]["default"] == "717eb53d12afab4a69a0c2b278d073972e413f21"
    assert inputs["release_run_id"]["default"] == "47772484905"
    assert inputs["release_contract_sha256"]["default"] == "a1ab0a284f43e5115bf994cbe1890b171855632bb5dd2561335d875e22301414"


def test_confined_cli_io_rejects_traversal_symlinks_and_outside_paths(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    real_file = tmp_path / "good.json"
    real_file.write_text('{"ok": true}\n', encoding="utf-8")
    link_file = tmp_path / "link.json"
    link_file.symlink_to(real_file)

    assert json.loads(KIND_MOD["_read_confined_bytes"](real_file).decode("utf-8")) == {"ok": True}
    assert json.loads(ACC_MOD["_read_confined_bytes"](real_file).decode("utf-8")) == {"ok": True}

    for bad in (Path("/etc/passwd"), tmp_path / ".." / tmp_path.name / "good.json", link_file):
        with pytest.raises(ValueError):
            KIND_MOD["_read_confined_bytes"](bad)
        with pytest.raises(ValueError):
            ACC_MOD["_read_confined_bytes"](bad)
        with pytest.raises(ValueError):
            KIND_MOD["_write_confined_text"](bad, "{}\n")
        with pytest.raises(ValueError):
            ACC_MOD["_write_confined_text"](bad, "{}\n")

    out_lock = tmp_path / "kind-node.lock.json"
    out_pred = tmp_path / "kind-node-predicate.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "kind_node_lock.py",
            "emit-lock",
            "--image",
            f"ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:{'d' * 64}",
            "--build-revision",
            "a" * 40,
            "--lock-out",
            str(out_lock),
            "--predicate-out",
            str(out_pred),
        ],
    )
    assert KIND_MOD["main"]() == 0
    assert json.loads(out_lock.read_text(encoding="utf-8"))["version"] == "1.35.11"
    assert json.loads(out_pred.read_text(encoding="utf-8"))["build_revision"] == "a" * 40


def test_hosted_acceptance_script_has_no_hardcoded_kube_token_or_tmp_mounts():
    src = (ROOT / "scripts/ci/hosted_k8s_acceptance.py").read_text(encoding="utf-8")
    assert "synthetic-k8s-token" not in src
    assert '"/tmp"' not in src
    assert "/var/run/cloudforge-scratch" in src
    assert "/var/lib/cloudforge/terraform" in src
    assert '"fsGroup": 10001' in src


def test_kind_materials_rejects_raw_os_node_base_and_missing_transitive_images():
    lock = json.loads((ROOT / "deploy/release/argocd/kind-node-materials.lock.json").read_text(encoding="utf-8"))
    assert lock["images"]["node_base"]["ref"] == "docker.io/kindest/base:v20260820-69b56db7"
    for key in ("node_base", "kube_cross", "go_runner", "distroless_iptables", "setcap", "etcd", "pause", "coredns"):
        assert "@sha256:" in lock["images"][key]["digest"]

    bad_base = copy.deepcopy(lock)
    bad_base["images"]["node_base"] = {
        "ref": "docker.io/library/debian:trixie-slim",
        "digest": f"docker.io/library/debian@sha256:{'a' * 64}",
    }
    with pytest.raises(ValueError, match="Unexpected repository digest"):
        KIND_MOD["validate_materials_lock"](bad_base)

    missing_cross = copy.deepcopy(lock)
    del missing_cross["images"]["kube_cross"]
    with pytest.raises(ValueError, match="images.kube_cross"):
        KIND_MOD["validate_materials_lock"](missing_cross)


def test_preflight_kind_build_verifies_contract_and_rejects_incompatibilities(tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    lock = copy.deepcopy(json.loads((ROOT / "deploy/release/argocd/kind-node-materials.lock.json").read_text(encoding="utf-8")))
    kind_bytes = b"fake-kind-binary-v0.33.0"
    lock["artifacts"]["kind"]["bytes"] = len(kind_bytes)
    lock["artifacts"]["kind"]["sha256"] = hashlib.sha256(kind_bytes).hexdigest()
    lock_file = tmp_path / "materials.lock.json"
    lock_file.write_text(json.dumps(lock), encoding="utf-8")

    mat_dir = tmp_path / "materials"
    mat_dir.mkdir()
    kind_bin = mat_dir / "kind"
    kind_bin.write_bytes(kind_bytes)

    k8s_dir = tmp_path / "k8s-src"
    (k8s_dir / "build/build-image/cross").mkdir(parents=True)
    (k8s_dir / "build/build-image/cross/VERSION").write_text("v1.35.0-go1.26.11-bullseye.0\n", encoding="utf-8")
    (k8s_dir / "build/common.sh").write_text(
        "readonly __default_distroless_iptables_version=v0.9.10\n"
        "readonly __default_go_runner_version=v2.4.0-go1.26.11-bookworm.0\n"
        "readonly __default_setcap_version=bookworm-v1.0.6\n",
        encoding="utf-8",
    )
    env_out = tmp_path / "kind-build.env"

    node_base = lock["images"]["node_base"]["digest"]

    def make_runner(
        *,
        daemon_arch="x86_64",
        entrypoint=("/usr/local/bin/entrypoint", "/sbin/init"),
        probe_fail=False,
        cosign_fail=False,
    ):
        def fake_run(cmd, **kwargs):
            if cmd[:2] == ["docker", "info"]:
                return subprocess.CompletedProcess(cmd, 0, daemon_arch + "\n", "")
            if cmd[:2] == ["docker", "pull"]:
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[:3] == ["docker", "image", "inspect"]:
                dig = cmd[3]
                repo_dig = dig.removeprefix("docker.io/") if dig.startswith("docker.io/") else dig
                meta = {
                    "Os": "linux",
                    "Architecture": "amd64",
                    "RepoDigests": [repo_dig],
                    "Config": {"Entrypoint": list(entrypoint) if entrypoint is not None else None},
                }
                return subprocess.CompletedProcess(cmd, 0, json.dumps(meta), "")
            if cmd[:2] == ["docker", "run"]:
                if probe_fail:
                    raise subprocess.CalledProcessError(1, cmd, stderr="cat: /etc/containerd/config.toml: No such file or directory")
                return subprocess.CompletedProcess(cmd, 0, "", "")
            if cmd[:2] == ["cosign", "verify"]:
                if cosign_fail:
                    raise subprocess.CalledProcessError(1, cmd, stderr="no matching signatures")
                return subprocess.CompletedProcess(cmd, 0, "Verified OK\n", "")
            if cmd[0] == str(kind_bin):
                return subprocess.CompletedProcess(cmd, 0, "kind v0.33.0 go1.26 linux/amd64\n", "")
            return subprocess.CompletedProcess(cmd, 0, "ok\n", "")

        return fake_run

    res = KIND_MOD["preflight_kind_build"](
        lock_path=lock_file,
        materials_dir=mat_dir,
        k8s_src=k8s_dir,
        env_out=env_out,
        runner=make_runner(),
        host_arch="x86_64",
    )
    assert res["status"] == "PREFLIGHT_OK"
    env_text = env_out.read_text(encoding="utf-8")
    assert f"KIND_NODE_BASE_IMAGE={node_base}" in env_text
    assert "KUBE_CROSS_VERSION=v1.35.0-go1.26.11-bullseye.0@sha256:a54c536a10247803991f6c9a11f4750e2a67aa0ba1a16b3ccbd62a48bfb43f3d" in env_text
    assert f"KUBE_GORUNNER_IMAGE={lock['images']['go_runner']['digest']}" in env_text
    assert f"KUBE_PROXY_BASE_IMAGE={lock['images']['distroless_iptables']['digest']}" in env_text
    assert f"KUBE_BUILD_SETCAP_IMAGE={lock['images']['setcap']['digest']}" in env_text
    assert "KUBE_BUILD_PULL_LATEST_IMAGES=n" in env_text

    # Negative controls: wrong arch, bad entrypoint, missing /etc/containerd/config.toml, bad cosign, K8s version drift, symlink.
    with pytest.raises(ValueError, match="host architecture"):
        KIND_MOD["preflight_kind_build"](lock_path=lock_file, materials_dir=mat_dir, k8s_src=k8s_dir, runner=make_runner(), host_arch="aarch64")
    with pytest.raises(ValueError, match="Incompatible Kind base entrypoint"):
        KIND_MOD["preflight_kind_build"](lock_path=lock_file, materials_dir=mat_dir, k8s_src=k8s_dir, runner=make_runner(entrypoint=None), host_arch="x86_64")
    with pytest.raises(subprocess.CalledProcessError):
        KIND_MOD["preflight_kind_build"](lock_path=lock_file, materials_dir=mat_dir, k8s_src=k8s_dir, runner=make_runner(probe_fail=True), host_arch="x86_64")
    with pytest.raises(subprocess.CalledProcessError):
        KIND_MOD["preflight_kind_build"](lock_path=lock_file, materials_dir=mat_dir, k8s_src=k8s_dir, runner=make_runner(cosign_fail=True), host_arch="x86_64")

    (k8s_dir / "build/build-image/cross/VERSION").write_text("v1.35.0-go1.26.99-bullseye.0\n", encoding="utf-8")
    with pytest.raises(ValueError, match="kube-cross VERSION"):
        KIND_MOD["preflight_kind_build"](lock_path=lock_file, materials_dir=mat_dir, k8s_src=k8s_dir, runner=make_runner(), host_arch="x86_64")

    wf_text = (ROOT / ".github/workflows/kind-node.yml").read_text(encoding="utf-8")
    assert wf_text.index("kind_node_lock.py preflight") < wf_text.index("kind\" build node-image")
    assert "--base-image \"$KIND_NODE_BASE_IMAGE\"" in wf_text


def test_acceptance_tenant_config_labels_all_four_services_and_headroom():
    tenant_mod = runpy.run_path(str(ROOT / "scripts/render-tenant-isolation.py"))
    acc_mod = runpy.run_path(str(ROOT / "scripts/verify-tenant-acceptance.py"))
    services = []
    configs = []
    for pid in ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"):
        cfg = json.loads((ROOT / "tests/fixtures/tenant-isolation-inputs.json").read_text(encoding="utf-8"))
        cfg.pop("purpose", None)
        cfg["project_id"] = pid
        cfg["probe_image"] = "ghcr.io/sufiyannadeem/cloudforge-ai/project-service@sha256:" + "a" * 64
        cfg["environment"] = "integration"
        cfg["additional_peak_pods"] = 4
        configs.append(cfg)
        docs = tenant_mod["render"](cfg)
        services.extend(doc for doc in docs if doc["kind"] == "Service")
    assert len(services) == 4
    assert all(svc["metadata"]["labels"].get("cloudforge.ai/environment") == "integration" for svc in services)
    svc_case = [item for name, item, allowed in acc_mod["cases"](configs[0]) if name == "clusterip" and allowed]
    assert len(svc_case) == 1
    assert svc_case[0]["metadata"]["labels"]["cloudforge.ai/environment"] == "integration"

    rq = next(doc for doc in tenant_mod["render"](configs[0]) if doc["kind"] == "ResourceQuota")
    quota_obj = {
        "spec": rq["spec"],
        "status": {"hard": dict(rq["spec"]["hard"]), "used": {k: "0" for k in rq["spec"]["hard"]}},
    }
    acc_mod["require_headroom"](configs[0], quota_obj)
    tight = {**configs[0], "additional_peak_pods": 0}
    with pytest.raises(ValueError, match="headroom of at least four pods"):
        acc_mod["require_headroom"](tight, quota_obj)
    exhausted = {**quota_obj, "status": {"hard": dict(rq["spec"]["hard"]), "used": dict(rq["spec"]["hard"])}}
    with pytest.raises(ValueError, match="quota headroom"):
        acc_mod["require_headroom"](configs[0], exhausted)


def test_docker_v29_zero_value_omitempty_config_normalization_and_tamper_rejection(tmp_path, monkeypatch):
    if not CURRENT_PUB_CONTRACT.is_file():
        pytest.skip("Published 50080410786/3 evidence directory unavailable")
    contract = json.loads(CURRENT_PUB_CONTRACT.read_text(encoding="utf-8"))
    rel_mod = runpy.run_path(str(ROOT / "scripts/release-images.py"))
    v28_cfg = {
        "Hostname": "", "Domainname": "", "User": "10001", "AttachStdin": False,
        "AttachStdout": False, "AttachStderr": False, "Tty": False, "OpenStdin": False,
        "StdinOnce": False, "Env": ["PATH=/usr/bin"], "Cmd": None, "Image": "",
        "Volumes": None, "WorkingDir": "/app", "Entrypoint": None, "OnBuild": None,
    }
    v28_sha = rel_mod["image_config_sha256"](v28_cfg)
    v29_cfg = {"User": "10001", "Env": ["PATH=/usr/bin"], "WorkingDir": "/app"}
    assert rel_mod["image_config_sha256"](v29_cfg) != v28_sha

    patched = copy.deepcopy(contract)
    for prov in patched["provenance"].values():
        prov["config_sha256"] = v28_sha
    cpath = tmp_path / "release-contract.json"
    bpath = tmp_path / "release-contract.sigstore.json"
    cpath.write_text(json.dumps(patched), encoding="utf-8")
    bpath.write_text("{}", encoding="utf-8")
    csha = hashlib.sha256(cpath.read_bytes()).hexdigest()

    monkeypatch.setenv("SEMANTIC_CANDIDATE_SHA256", CURRENT_SEMANTIC_CANDIDATE_SHA256)
    rel_mod_path = ROOT / "scripts/release-images.py"
    orig_runpy = ACC_MOD["runpy"].run_path

    def fake_run_path(path, *args, **kwargs):
        mod = orig_runpy(path, *args, **kwargs)
        if Path(path) == rel_mod_path:
            monkeypatch.setitem(mod["verify_contract"].__globals__, "run", lambda *a: "")
            monkeypatch.setitem(mod["verify_signed_image"].__globals__, "run", lambda *a: "")
            monkeypatch.setitem(mod["verify_manifest"].__globals__, "verify_signed_image", lambda *a, **kw: None)
        return mod

    monkeypatch.setattr(ACC_MOD["runpy"], "run_path", fake_run_path)

    def fake_api(_path):
        return {
            "head_sha": CURRENT_RELEASE_REVISION,
            "head_branch": "main",
            "event": "workflow_dispatch",
            "path": ".github/workflows/release-images.yml",
            "status": "completed",
            "conclusion": "success",
        }

    returned_cfg = [v29_cfg]

    def fake_runner(cmd, **kwargs):
        if cmd[:2] == ["docker", "pull"]:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if cmd[:3] == ["docker", "image", "inspect"]:
            svc = cmd[3].rsplit("/", 1)[1].split("@")[0]
            if "{{.Id}}" in cmd:
                return subprocess.CompletedProcess(cmd, 0, contract["provenance"][svc]["image_id"] + "\n", "")
            return subprocess.CompletedProcess(cmd, 0, json.dumps(returned_cfg[0]), "")
        if "merge-base" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "diff" in cmd:
            return subprocess.CompletedProcess(cmd, 0, ".github/workflows/hosted-k8s-acceptance.yml\n", "")
        if "rev-parse" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "a" * 40 + "\n", "")
        raise AssertionError(cmd)

    res = ACC_MOD["verify_reused_application_release"](
        contract_path=cpath,
        bundle_path=bpath,
        release_revision=CURRENT_RELEASE_REVISION,
        release_run_id="50080410786",
        release_run_attempt="3",
        contract_sha256=csha,
        profile="portfolio",
        head_sha="f" * 40,
        api_fn=fake_api,
        runner=fake_runner,
        verify_registry_pulls=True,
    )
    assert res["status"] == "REUSED_RELEASE_VERIFIED"
    assert len(res["image_ids"]) == 9

    returned_cfg[0] = {**v29_cfg, "User": "0"}
    with pytest.raises(ValueError, match="config SHA256 mismatch"):
        ACC_MOD["verify_reused_application_release"](
            contract_path=cpath,
            bundle_path=bpath,
            release_revision=CURRENT_RELEASE_REVISION,
            release_run_id="50080410786",
            release_run_attempt="3",
            contract_sha256=csha,
            profile="portfolio",
            head_sha="f" * 40,
            api_fn=fake_api,
            runner=fake_runner,
            verify_registry_pulls=True,
        )


def test_admission_denial_accepts_kubectl_v135_invalid_format_and_empty_dir_cel_guards():
    from types import SimpleNamespace
    acc_mod = runpy.run_path(str(ROOT / "scripts/verify-tenant-acceptance.py"))
    tenant_mod = runpy.run_path(str(ROOT / "scripts/render-tenant-isolation.py"))
    gate = acc_mod["LiveGate"]("unused")
    v135_err = (
        'The pods "unbounded-volume" is invalid: : ValidatingAdmissionPolicy '
        "'cloudforge-tenant-pods' with binding 'cloudforge-tenant-pods' denied request: "
        "tenant-only-bounded-tmp-volume\n"
    )
    gate.admission_denial(
        SimpleNamespace(returncode=1, stderr=v135_err),
        "tenant-only-bounded-tmp-volume",
    )
    with pytest.raises(ValueError):
        gate.admission_denial(
            SimpleNamespace(returncode=1, stderr='The pods "bad" is invalid: spec.containers[0]: Forbidden: exceeded quota\n'),
        )

    pod_policy = next(p for p in tenant_mod["policies"]() if p["metadata"]["name"] == "cloudforge-tenant-pods")
    expr = next(v["expression"] for v in pod_policy["spec"]["validations"] if v["message"] == "tenant-only-bounded-tmp-volume")
    assert "has(v.emptyDir.medium)" in expr and "has(v.emptyDir.sizeLimit)" in expr

