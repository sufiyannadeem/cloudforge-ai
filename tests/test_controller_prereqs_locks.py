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


def test_controller_acquisition_stays_blocked_with_rebound_valkey_hashes():
    ctrl_path = ROOT / "ci/controller-acquisition.json"
    ctrl_data = json.loads(ctrl_path.read_text(encoding="utf-8"))
    ctrl_schema = json.loads((ROOT / "deploy/readiness/schemas/ci--controller-acquisition.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(ctrl_data, ctrl_schema)

    assert ctrl_data["activation_enabled"] is False
    assert ctrl_data["status"] == "BLOCKED_METADATA_OR_TRUST"
    assert len(ctrl_data["blockers"]) >= 5
    assert ctrl_data["valkey_core_candidate"]["image"]["registry_digest"] is None
    for rel, expected_sha in ctrl_data["valkey_core_candidate"]["files"].items():
        assert hashlib.sha256((ROOT / rel).read_bytes()).hexdigest() == expected_sha

    ctrl_mod = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    with pytest.raises(ValueError, match="incomplete"):
        ctrl_mod["validate"](ctrl_data)


def test_hosted_acquisition_inventory_validates_schema_and_stays_blocked():
    inv_path = ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json"
    inv = json.loads(inv_path.read_text(encoding="utf-8"))
    inv_schema = json.loads((ROOT / "deploy/readiness/schemas/deploy--release--argocd--hosted-acquisition-inventory.json.schema.json").read_text(encoding="utf-8"))
    jsonschema.validate(inv, inv_schema)

    assert inv["status"] == "BLOCKED_INCOMPLETE_ACQUISITION_METADATA"
    assert inv["exact_total_transfer_bytes"] is None
    assert inv["exact_total_requests"] is None
    for comp in ("argocd", "helm", "kustomize", "git-lfs"):
        entry = inv["argo_and_cli_sources"][comp]
        assert isinstance(entry["source_archive_bytes"], int) and entry["source_archive_bytes"] > 0
        assert len(entry["source_archive_sha256"]) == 64
    for pin in inv["go_graph"]["known_patch_pins"]:
        assert isinstance(pin["module_archive_bytes"], int) and pin["module_archive_bytes"] > 0
        assert pin["verified_h1"].startswith("h1:")
    assert inv["ui"]["bytes"] > 0 and len(inv["ui"]["sha256"]) == 64
    assert inv["staged_controller_packet"]["artifact_id"] == 850136074

    acct = inv["transfer_and_disk_accounting"]
    assert acct["exact_known_pinned_transfers"]["exact_known_subtotal_bytes"] == 2136586213
    assert acct["estimated_or_bounded_dynamic_transfers"]["kind_node_squashed_oci_layers_bytes"] is None
    assert acct["runner_time_limits"]["review_inputs_policy_minutes_full"] == 530
    assert acct["runner_time_limits"]["actual_required_minutes"] is None
    assert acct["minimum_working_disk_bytes_analysis"]["conservative_minimum_free_disk_bytes"] == 8589934592
    assert not (ROOT / "deploy/release/argocd/hosted-execution.lock.json").exists()
