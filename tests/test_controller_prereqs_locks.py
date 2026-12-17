"""Regression checks for enrolled controller acquisition locks and fail-closed guards."""
import hashlib
import json
import runpy
from pathlib import Path

import jsonschema

ROOT = Path(__file__).resolve().parents[1]


def test_argocd_lock_matches_exact_workspace_files_and_schema():
    argo = ROOT / "deploy/release/argocd"
    lock = json.loads((argo / "LOCK.json").read_text(encoding="utf-8"))
    schema = json.loads((ROOT / "deploy/readiness/schemas/deploy--release--argocd--LOCK.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(lock, schema)
    assert lock["trust"] == "UNTRUSTED_UNTIL_UPSTREAM_AUTHENTICATED_CONTENT_VERIFIED"
    for name in ("crds.yaml", "least-privilege.yaml", "manifests.yaml", "valkey-replacement.yaml"):
        assert lock[name] == hashlib.sha256((argo / name).read_bytes()).hexdigest()
    assert lock["upstream_install_yaml_sha256"] == "22b404352546b3bd000cd8354de793e8ca748fc8f3b2798cefe397dc4cafef27"


def test_cached_and_image_inputs_align_and_artifact_enrolled():
    cached = json.loads((ROOT / "deploy/release/argocd/cached-inputs.lock.json").read_text(encoding="utf-8"))
    cached_schema = json.loads((ROOT / "deploy/readiness/schemas/deploy--release--argocd--cached-inputs.lock.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(cached, cached_schema)

    rev = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    lock = rev["load_lock"](ROOT / "deploy/release/argocd/image-inputs.lock.json")
    rev["verify_apk_selection"](lock)
    assert len(lock["files"]) == 109
    packet = lock["hosted_packet"]
    assert packet["bytes"] == 437080370
    assert packet["sha256"] == "ad20ffc6fc29f07ae114d8fbf0eff15f8b25590418b5e0e3fc9fd57eaf39661a"
    assert type(packet["id"]) is int and packet["id"] > 0
    assert rev["artifact"](lock) == packet


def test_controller_acquisition_complete_for_quarantine_review():
    ctrl_data = json.loads((ROOT / "ci/controller-acquisition.json").read_text(encoding="utf-8"))
    ctrl_schema = json.loads((ROOT / "deploy/readiness/schemas/ci--controller-acquisition.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(ctrl_data, ctrl_schema)
    assert ctrl_data["activation_enabled"] is False
    assert ctrl_data["status"] == "COMPLETE_FOR_QUARANTINE_REVIEW"
    assert ctrl_data["blockers"] == []
    by_id = {o["id"]: o for o in ctrl_data["objects"]}
    assert by_id["chart"]["publisher_verification"]["materials"]["independently_trusted_public_key"] == "36366596211a1587d018be5b178687799cb2edfc3e3e3c6ccd661b33fc6305ca"
    assert by_id["trust-input-chart-key-pinned"]["publisher_verification"]["materials"]["independent_trust_enrollment"] == "4c2f9a5629004e33f2e2df397d9d6cf5c9a8b785f7f2050be510f2c8a3e23f07"
    ctrl_mod = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    assert ctrl_mod["validate"](ctrl_data) == 864265978


def test_hosted_acquisition_inventory_and_execution_budget_enrolled():
    inv_path = ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    inv_schema = json.loads((ROOT / "deploy/readiness/schemas/deploy--release--argocd--hosted-acquisition-inventory.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(inv, inv_schema)
    assert inv["status"] == "COMPLETE_REVIEWED"
    packet = json.loads((inv_path.parent / "image-inputs.lock.json").read_text())["hosted_packet"]
    assert inv["staged_controller_packet"]["artifact_id"] == packet["id"]
    assert inv["staged_controller_packet"]["zip_sha256"] == packet["sha256"]
    assert inv["staged_controller_packet"]["zip_bytes"] == packet["bytes"]
    assert inv["transfer_and_disk_accounting"]["exact_known_pinned_transfers"]["staged_controller_packet"]["artifact_id"] == packet["id"]
    assert inv["exact_total_transfer_bytes"] == 4707882443
    assert inv["exact_total_requests"] == 454
    acct = inv["transfer_and_disk_accounting"]
    assert acct["exact_known_pinned_transfers"]["exact_known_subtotal_bytes"] == 3984592868
    assert acct["exact_known_pinned_transfers"]["exact_known_requests_min"] == 103
    assert acct["exact_known_pinned_transfers"]["exact_known_requests_max_capped"] == 262
    assert acct["minimum_working_disk_bytes_analysis"]["exact_known_concurrent_baseline_bytes"] == 5246859743
    exec_p = ROOT / "deploy/release/argocd/hosted-execution.lock.json"
    assert exec_p.is_file()
    exec_sha = hashlib.sha256(exec_p.read_bytes()).hexdigest()
    rev = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    policy = rev["verify_execution_budget"](exec_sha, "full")
    assert policy["minimum_free_disk_bytes"] >= 10 * 1024 * 1024 * 1024
