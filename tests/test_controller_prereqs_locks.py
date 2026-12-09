"""Regression checks for resolved controller acquisition locks and fail-closed guards."""
import hashlib
import json
import runpy
from pathlib import Path

import jsonschema
import pytest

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


def test_cached_and_image_inputs_align_and_artifact_fails_closed():
    cached = json.loads((ROOT / "deploy/release/argocd/cached-inputs.lock.json").read_text(encoding="utf-8"))
    cached_schema = json.loads((ROOT / "deploy/readiness/schemas/deploy--release--argocd--cached-inputs.lock.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(cached, cached_schema)

    rev = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    lock = rev["load_lock"](ROOT / "deploy/release/argocd/image-inputs.lock.json")
    rev["verify_apk_selection"](lock)
    assert len(lock["files"]) == 106
    assert "apks/busybox-1.37.0-r32.apk" in lock["files"]
    assert "apks/libssl3-3.5.10-r0.apk" in lock["files"]
    packet = lock["hosted_packet"]
    assert packet["bytes"] == 435335589
    assert packet["sha256"] == "7adc2562b86ff16f7899335262d7da9674930c0325915b5f0651978b1db6a5d5"
    if packet["id"] is None:
        with pytest.raises(ValueError, match="artifact ID"):
            rev["artifact"](lock)
    else:
        # Post-enrollment state: pinned integer release-asset ID, same exact bytes and digest.
        assert type(packet["id"]) is int and packet["id"] > 0
        assert rev["artifact"](lock) == packet


def test_controller_acquisition_complete_for_quarantine_with_rebound_valkey_hashes():
    ctrl_path = ROOT / "ci/controller-acquisition.json"
    ctrl_data = json.loads(ctrl_path.read_text(encoding="utf-8"))
    ctrl_schema = json.loads((ROOT / "deploy/readiness/schemas/ci--controller-acquisition.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(ctrl_data, ctrl_schema)

    assert ctrl_data["activation_enabled"] is False
    assert ctrl_data["status"] == "COMPLETE_FOR_QUARANTINE_REVIEW"
    assert ctrl_data["blockers"] == []
    assert ctrl_data["complete_acquisition_bytes"] == 1242500849
    assert ctrl_data["valkey_core_candidate"]["image"]["registry_digest"] is None
    for rel, expected_sha in ctrl_data["valkey_core_candidate"]["files"].items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == expected_sha

    ctrl_mod = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    assert ctrl_mod["validate"](ctrl_data) == 1242500849

    tampered = json.loads(json.dumps(ctrl_data))
    tampered["objects"][0]["publisher_verification"]["materials"]["independently_trusted_public_key"] = None
    with pytest.raises(ValueError, match="Verification material hash missing"):
        ctrl_mod["validate"](tampered)


def test_hosted_acquisition_inventory_complete_reviewed_and_execution_lock_valid():
    inv_path = ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    assert inv["status"] == "COMPLETE_REVIEWED"
    assert inv["exact_total_transfer_bytes"] == 4482564168
    assert inv["exact_total_requests"] == 207
    for comp in ("argocd", "helm", "kustomize", "git-lfs"):
        entry = inv["argo_and_cli_sources"][comp]
        assert isinstance(entry["source_archive_bytes"], int) and entry["source_archive_bytes"] > 0
        assert len(entry["source_archive_sha256"]) == 64
    for pin in inv["go_graph"]["known_patch_pins"]:
        assert isinstance(pin["module_archive_bytes"], int) and pin["module_archive_bytes"] > 0
        assert pin["verified_h1"].startswith("h1:")
    assert inv["ui"]["bytes"] > 0 and len(inv["ui"]["sha256"]) == 64
    assert inv["staged_controller_packet"]["artifact_id"] == 850136074

    exec_path = ROOT / "deploy/release/argocd/hosted-execution.lock.json"
    exec_sha = hashlib.sha256(exec_path.read_bytes()).hexdigest()
    rev = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    policy = rev["verify_execution_budget"](
        exec_sha,
        "full",
        policy_path=exec_path,
        image_path=ROOT / "deploy/release/argocd/image-inputs.lock.json",
        node_path=ROOT / "deploy/release/argocd/kind-node.lock.json",
        inventory_path=inv_path,
    )
    assert policy["profile"] == "full"
    assert policy["packet_transfer_bytes"] == 435335589
    assert policy["total_transfer_bytes"] >= inv["exact_total_transfer_bytes"]
