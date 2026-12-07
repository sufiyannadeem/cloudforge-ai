"""Tests for active CI historical Gitleaks disposition gate and layer-content verification."""
import hashlib
import json
from pathlib import Path
import os
import runpy
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]
GATE = runpy.run_path(str(ROOT / "scripts/ci/evaluate-gitleaks-gate.py"))
HIST_REPORT = ROOT / "deploy/readiness/phase3a/history-gitleaks.redacted.json"


def test_ci_gitleaks_gate_denies_unresolved_historical_credentials(tmp_path):
    rc, summary = GATE["evaluate_gate"](out_dir=tmp_path, history_report=HIST_REPORT)
    assert rc == 1
    assert summary["review_complete"] is False
    statuses = {item["id"]: item["status"] for item in summary["findings"]}
    assert statuses["GL-5"] == "VERIFIED_NONSECRET_REVIEW_ONLY"
    assert statuses["GL-6"] == "VERIFIED_NONSECRET_REVIEW_ONLY"
    for key in ("GL-1", "GL-2", "GL-3", "GL-4"):
        assert statuses[key] == "DENIED"


def test_ci_gitleaks_gate_rejects_new_or_unknown_finding(tmp_path):
    findings = json.loads(HIST_REPORT.read_bytes())
    findings.append({"RuleID": "generic-api-key", "File": "new.py", "StartLine": 1})
    report = tmp_path / "altered.json"
    report.write_text(json.dumps(findings), encoding="utf-8")
    rc, summary = GATE["evaluate_gate"](out_dir=tmp_path, history_report=report)
    assert rc == 1
    assert summary["review_complete"] is False
    assert any(item["id"] == "UNKNOWN_OR_DUPLICATE" and item["status"] == "DENIED" for item in summary["findings"])


def test_exact_hosted_record_is_recognized_but_duplicate_is_denied(tmp_path):
    source = ROOT / "deploy/readiness/phase3a/finding-dispositions.PROPOSED.json"
    catalog = json.loads(source.read_bytes())
    original = json.loads(HIST_REPORT.read_bytes())[0]
    def record_hash(item):
        return hashlib.sha256(json.dumps(item, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    record = next(r for r in catalog["records"] if r.get("raw_record_sha256") == record_hash(original))
    hosted = {**original, "Description": "synthetic hosted metadata"}
    record["hosted_record_sha256"] = [record_hash(hosted)]
    catalog_file = tmp_path / "catalog.json"
    catalog_file.write_text(json.dumps(catalog))
    report = tmp_path / "report.json"
    report.write_text(json.dumps([hosted, original]))
    _, summary = GATE["evaluate_gate"](out_dir=tmp_path, catalog=catalog_file, history_report=report)
    assert [item["id"] for item in summary["findings"]] == [record["id"], "UNKNOWN_OR_DUPLICATE"]


def test_ci_gitleaks_gate_passes_only_with_clean_scan(tmp_path):
    clean = tmp_path / "clean.json"
    clean.write_text("[]\n", encoding="utf-8")
    rc, summary = GATE["evaluate_gate"](out_dir=tmp_path, history_report=clean)
    assert rc == 0
    assert summary["review_complete"] is True


def test_report_and_trust_paths_reject_symlinked_parent(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    (real / "input.json").write_text("[]")
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    with pytest.raises(ValueError, match="symbolic links"):
        GATE["evaluate_gate"](out_dir=tmp_path, history_report=link / "input.json")
    with pytest.raises(ValueError, match="symbolic links"):
        GATE["load_optional_json"](str(link / "input.json"), "UNUSED", json.loads)


def test_ci_gitleaks_gate_solo_mode_enforces_activation_signature_and_rejects_new(tmp_path, monkeypatch):
    import runpy, time
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.delenv("GITLEAKS_GATE_MODE", raising=False)

    durable = runpy.run_path(str(ROOT / "scripts/durable-release.py"))
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    pub_path = tmp_path / "owner.pub.pem"
    pub_path.write_bytes(pub_pem)

    now = 1000
    conditions = {
        "project": "cloudforge-local", "namespace": "cf-cloudforge-local",
        "synthetic_data": True, "customer_credentials": False, "external_ai": False,
        "protected_reserve_usd": "50.00", "not_before": 900, "expires_at": 900 + 345600,
    }
    catalog_sha = hashlib.sha256((ROOT / "deploy/readiness/phase3a/finding-dispositions.PROPOSED.json").read_bytes()).hexdigest()
    hist_sha = hashlib.sha256(HIST_REPORT.read_bytes()).hexdigest()
    policy = {
        "mode": "solo-portfolio-credential-closure", "activation_enabled": False,
        "source_sha": "a" * 40,
        "owner_id": 192711715, "issuer": "github", "subject": "sufiyannadeem",
        "owner_key_sha256": hashlib.sha256(pub_pem).hexdigest(),
        "scope_sha256": "a" * 64, "conditions": conditions,
    }
    ev = {k: {"path": f"{k}.json", "sha256": "b" * 64} for k in (
        "rotation", "revocation", "session_invalidation",
        "all_consumer_inventory", "legacy_rejection", "replacement_positive"
    )}
    stmt = {
        "purpose": "solo-portfolio-credential-closure", "authority_kind": "owner-attestation",
        "source_sha": "a" * 40,
        "independent_review": False, "owner_id": 192711715, "issuer": "github", "subject": "sufiyannadeem",
        "scope_sha256": "a" * 64,
        "restrictions_sha256": hashlib.sha256(durable["canonical"](conditions)).hexdigest(),
        "catalog_sha256": catalog_sha, "raw_report_sha256": {"history_gitleaks": hist_sha},
        "finding_ids": ["GL-1", "GL-2", "GL-3", "GL-4"], "reuse": "UNKNOWN",
        "issued_at": 950, "expires_at": 1050, "evidence": ev,
    }
    sig = priv.sign(durable["canonical"](stmt), padding.PKCS1v15(), hashes.SHA256()).hex()
    env_path = tmp_path / "closure.json"
    env_path.write_text(json.dumps({"statement": stmt, "signature": sig}))
    pol_path = tmp_path / "policy.json"
    pol_path.write_text(json.dumps(policy))

    # Inactive policy must deny
    with pytest.raises(ValueError, match="Inactive"):
        GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now)

    # Explicitly activated policy passes ONLY for exact GL-1..GL-4 and never claims independent_review
    policy["activation_enabled"] = True
    pol_path.write_text(json.dumps(policy))
    rc, summary = GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source="a" * 40)
    assert rc == 0 and summary["independent_review"] is False and summary["authority_kind"] == "owner-attestation"
    with pytest.raises(ValueError, match="checked source SHA"):
        GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source="b" * 40)

    records = json.loads(HIST_REPORT.read_bytes())
    stmt["raw_report_sha256"]["history_gitleaks_records"] = GATE["history_records_digest"](records)
    env_path.write_text(json.dumps({"statement": stmt, "signature": priv.sign(durable["canonical"](stmt), padding.PKCS1v15(), hashes.SHA256()).hex()}))
    reordered = tmp_path / "reordered.json"
    reordered.write_text(json.dumps(records[::-1]))
    rc, summary = GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=reordered, now=now, expected_source="a" * 40)
    assert rc == 0 and summary["history_findings"] == 6

    # Adding any new finding denies both via hash mismatch and even if re-signed
    altered = tmp_path / "new.json"
    items = json.loads(HIST_REPORT.read_bytes())
    items.append({"RuleID": "generic-api-key", "File": "x.py", "StartLine": 1})
    altered.write_text(json.dumps(items))
    with pytest.raises(ValueError, match="hash mismatch"):
        GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=altered, now=now)
    stmt["raw_report_sha256"]["history_gitleaks"] = hashlib.sha256(altered.read_bytes()).hexdigest()
    env_path.write_text(json.dumps({"statement": stmt, "signature": priv.sign(durable["canonical"](stmt), padding.PKCS1v15(), hashes.SHA256()).hex()}))
    rc_new, _ = GATE["evaluate_gate"](out_dir=tmp_path, solo_policy_path=str(pol_path), solo_closure_path=str(env_path), solo_pubkey_path=str(pub_path), history_report=altered, now=now)
    assert rc_new == 1


def test_publish_rejects_loaded_image_layer_mismatch(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("release_images", ROOT / "scripts/release-images.py")
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)
    meta = {
        "service": "postgres",
        "image_id": "sha256:" + "b" * 64,
        "archive_sha256": "c" * 64,
        "sbom_sha256": "d" * 64,
        "scan_sha256": "f" * 64,
        "semantic_sha256": None,
        "local_image": "cloudforge-postgres:release",
    }
    folder = tmp_path / "image-postgres"
    folder.mkdir()
    archive = folder / "image.tar"
    archive.write_bytes(b"fixture")
    (folder / "scan.json").write_text(json.dumps({
        "Metadata": {"ImageID": meta["image_id"], "DiffIDs": ["sha256:" + "1" * 64]}
    }))
    monkeypatch.setattr(release, "artifacts", lambda *_: [(archive, meta)])
    monkeypatch.setattr(release, "verify_release_environment", lambda *_: None)
    for k, v in {
        "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "RELEASE_PUBLISH_APPROVED": "true",
        "GITHUB_SHA": "a" * 40, "GITHUB_REPOSITORY": "trusted/platform",
        "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "1",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(release, "run", lambda *args: "{}" if args[0] == "gh" else "")

    def bad_docker(args, **kwargs):
        if "{{.Id}}" in args:
            return meta["image_id"]
        if "{{json .RootFS.Layers}}" in args:
            return json.dumps(["sha256:" + "9" * 64])
        return ""

    monkeypatch.setattr(release.subprocess, "check_output", bad_docker)
    with pytest.raises(ValueError, match="layer content differs"):
        release.publish(tmp_path, "a" * 40, tmp_path / "images.json")


def test_publish_binds_and_rejects_tampered_image_config_and_layers(tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("release_images", ROOT / "scripts/release-images.py")
    release = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release)

    cfg = {"Env": ["APP_ENV=production"], "User": "10001:10001"}
    cfg_raw = json.dumps(cfg)
    cfg_sha = hashlib.sha256(json.dumps(cfg, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    layers = ["sha256:" + "1" * 64, "sha256:" + "2" * 64]
    meta = {
        "service": "postgres",
        "image_id": "sha256:" + "b" * 64,
        "config_sha256": cfg_sha,
        "layers": layers,
        "archive_sha256": "c" * 64,
        "sbom_sha256": "d" * 64,
        "scan_sha256": "f" * 64,
        "semantic_sha256": None,
        "local_image": "cloudforge-postgres:release",
    }
    prov = release.provenance(meta, "trusted/platform", "a" * 40, "42", "1")
    assert prov["artifact"]["config_sha256"] == cfg_sha
    assert prov["artifact"]["layers_sha256"] == hashlib.sha256(json.dumps(layers, separators=(",", ":")).encode()).hexdigest()

    folder = tmp_path / "image-postgres"
    folder.mkdir()
    archive = folder / "image.tar"
    archive.write_bytes(b"fixture")
    (folder / "scan.json").write_text(json.dumps({"Metadata": {"ImageID": meta["image_id"], "DiffIDs": layers}, "Results": []}))
    monkeypatch.setattr(release, "artifacts", lambda *_: [(archive, meta)])
    monkeypatch.setattr(release, "verify_release_environment", lambda *_: None)
    for k, v in {
        "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "RELEASE_PUBLISH_APPROVED": "true",
        "GITHUB_SHA": "a" * 40, "GITHUB_REPOSITORY": "trusted/platform",
        "GITHUB_RUN_ID": "42", "GITHUB_RUN_ATTEMPT": "1",
    }.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(release, "run", lambda *args: "{}" if args[0] == "gh" else "")

    def tampered_config_docker(args, **kwargs):
        if "{{.Id}}" in args:
            return meta["image_id"]
        if "{{json .Config}}" in args:
            return json.dumps({"Env": ["APP_ENV=development"], "User": "0:0"})
        return ""

    monkeypatch.setattr(release.subprocess, "check_output", tampered_config_docker)
    with pytest.raises(ValueError, match="configuration differs"):
        release.publish(tmp_path, "a" * 40, tmp_path / "images.json")


def test_ci_gitleaks_gate_pr_closure_and_main_isolation(tmp_path, monkeypatch):
    import runpy
    import yaml
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding, rsa

    durable = runpy.run_path(str(ROOT / "scripts/durable-release.py"))
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pub_pem = priv.public_key().public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode("utf-8")
    pinned_sha = hashlib.sha256(pub_pem.strip().encode("utf-8")).hexdigest()

    now = 1000
    pr_sha = "c" * 40
    conditions = {
        "project": "cloudforge-local", "namespace": "cf-cloudforge-local",
        "synthetic_data": True, "customer_credentials": False, "external_ai": False,
        "protected_reserve_usd": "50.00", "not_before": 900, "expires_at": 900 + 86400,
    }
    catalog_sha = hashlib.sha256((ROOT / "deploy/readiness/phase3a/finding-dispositions.PROPOSED.json").read_bytes()).hexdigest()
    records = json.loads(HIST_REPORT.read_bytes())
    records_sha = GATE["history_records_digest"](records)
    hist_sha = hashlib.sha256(HIST_REPORT.read_bytes()).hexdigest()
    policy = {
        "mode": "solo-portfolio-pr-credential-closure", "activation_enabled": True,
        "pr_number": 67, "base_ref": "main", "source_sha": pr_sha,
        "owner_id": 192711715, "issuer": "github", "subject": "sufiyannadeem",
        "owner_key_sha256": pinned_sha,
        "scope_sha256": "a" * 64, "conditions": conditions,
    }
    ev = {k: {"path": f"{k}.json", "sha256": "b" * 64} for k in (
        "rotation", "revocation", "session_invalidation",
        "all_consumer_inventory", "legacy_rejection", "replacement_positive"
    )}
    stmt = {
        "purpose": "solo-portfolio-pr-credential-closure", "authority_kind": "owner-attestation",
        "pr_number": 67, "base_ref": "main", "source_sha": pr_sha,
        "independent_review": False, "owner_id": 192711715, "issuer": "github", "subject": "sufiyannadeem",
        "scope_sha256": "a" * 64,
        "restrictions_sha256": hashlib.sha256(durable["canonical"](conditions)).hexdigest(),
        "catalog_sha256": catalog_sha,
        "raw_report_sha256": {"history_gitleaks": hist_sha, "history_gitleaks_records": records_sha},
        "finding_ids": ["GL-1", "GL-2", "GL-3", "GL-4"], "reuse": "UNKNOWN",
        "issued_at": 950, "expires_at": 1050, "evidence": ev,
    }
    sig = priv.sign(durable["canonical"](stmt), padding.PKCS1v15(), hashes.SHA256()).hex()
    closures_path = tmp_path / "pr-closures.json"
    pub_path = tmp_path / "owner.pub.pem"
    pub_path.write_text(pub_pem, encoding="utf-8")
    closures_path.write_text(json.dumps({"schema_version": 1, "entries": {pr_sha: {"policy": policy, "envelope": {"statement": stmt, "signature": sig}}}}))

    rc, summary = GATE["evaluate_gate"](
        out_dir=tmp_path, pr_closures_path=str(closures_path), solo_pubkey_path=str(pub_path),
        history_report=HIST_REPORT, now=now, expected_source=pr_sha,
        pr_mode=True, expected_pr_number=67, expected_base_ref="main", pinned_owner_key_sha256=pinned_sha,
    )
    assert rc == 0 and summary["authority_kind"] == "owner-attestation-pr" and summary["independent_review"] is False

    # Rejects wrong SHA, wrong PR number, wrong base branch, and unpinned key
    with pytest.raises(ValueError, match="Missing PR solo-owner closure"):
        GATE["evaluate_gate"](out_dir=tmp_path, pr_closures_path=str(closures_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source="d" * 40, pr_mode=True, expected_pr_number=67, expected_base_ref="main", pinned_owner_key_sha256=pinned_sha)
    with pytest.raises(ValueError, match="PR number or base branch"):
        GATE["evaluate_gate"](out_dir=tmp_path, pr_closures_path=str(closures_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source=pr_sha, pr_mode=True, expected_pr_number=68, expected_base_ref="main", pinned_owner_key_sha256=pinned_sha)
    with pytest.raises(ValueError, match="pinned key digest"):
        GATE["evaluate_gate"](out_dir=tmp_path, pr_closures_path=str(closures_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source=pr_sha, pr_mode=True, expected_pr_number=67, expected_base_ref="main")

    # Rejects main-mode replay and leaked main closure env vars on pull_request
    main_pol = {**policy, "mode": "solo-portfolio-credential-closure"}
    closures_path.write_text(json.dumps({"schema_version": 1, "entries": {pr_sha: {"policy": main_pol, "envelope": {"statement": stmt, "signature": sig}}}}))
    with pytest.raises(ValueError, match="Inactive or out-of-scope"):
        GATE["evaluate_gate"](out_dir=tmp_path, pr_closures_path=str(closures_path), solo_pubkey_path=str(pub_path), history_report=HIST_REPORT, now=now, expected_source=pr_sha, pr_mode=True, expected_pr_number=67, expected_base_ref="main", pinned_owner_key_sha256=pinned_sha)

    monkeypatch.setenv("GITLEAKS_SOLO_CLOSURE_JSON", "{}")
    with pytest.raises(ValueError, match="must not be exposed"):
        GATE["evaluate_gate"](out_dir=tmp_path, history_report=HIST_REPORT, pr_mode=True)
    monkeypatch.delenv("GITLEAKS_SOLO_CLOSURE_JSON")

    # Rejects CLI evidence overrides when running in GitHub Actions
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_EVENT_NAME", "pull_request")
    monkeypatch.setenv("GITHUB_PR_HEAD_SHA", pr_sha)
    assert GATE["main"](["--out-dir", str(tmp_path), "--pr-closures", str(closures_path)]) == 1

    # Workflows must never reference closure secrets on pull_request steps
    for wf_rel in (".github/workflows/ci.yml", ".github/workflows/security.yml"):
        wf = yaml.safe_load((ROOT / wf_rel).read_text(encoding="utf-8"))
        for job in wf["jobs"].values():
            for step in job.get("steps", []):
                if "pull_request" in str(step.get("if", "")) and "==" in str(step.get("if", "")):
                    env_dump = json.dumps(step.get("env", {}))
                    assert "secrets." not in env_dump, f"Secret leaked into PR step in {wf_rel}"
    verifier = ROOT / ".github/workflows/pr-gitleaks-verifier.yml"
    assert verifier.exists()
    assert "secrets.GITLEAKS" not in verifier.read_text(encoding="utf-8")

def test_trusted_pr_gitleaks_installer_rejects_tampered_download(tmp_path):
    import yaml

    workflow = ROOT / ".github/workflows/pr-gitleaks-verifier.yml"
    steps = yaml.safe_load(workflow.read_text())["jobs"]["verify-pr-gitleaks"]["steps"]
    installer = next(step for step in steps if step["name"].startswith("Install checksum-pinned Gitleaks"))
    assert not installer.get("continue-on-error", False)
    assert "env" not in installer
    assert "v8.24.3" in installer["run"]

    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    curl = fake_bin / "curl"
    curl.write_text('#!/bin/bash\nprintf tampered > "${!#}"\n')
    curl.chmod(0o755)
    github_path = tmp_path / "github-path"
    env = {
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_PATH": str(github_path),
    }

    result = subprocess.run(
        ["bash", "-c", installer["run"]], env=env, capture_output=True, text=True, check=False,
    )

    assert result.returncode != 0
    assert "FAILED" in result.stdout
    assert not github_path.exists()
    assert not list(tmp_path.glob("gitleaks.*/gitleaks"))


def test_trusted_pr_verifier_history_configuration():
    import yaml
    workflow = ROOT / ".github/workflows/pr-gitleaks-verifier.yml"
    config = yaml.safe_load(workflow.read_text())
    steps = config["jobs"]["verify-pr-gitleaks"]["steps"]

    checkout = next(
        step for step in steps
        if step["name"] == "Checkout trusted base branch tooling"
    )
    assert checkout["with"]["fetch-depth"] == 0
    assert checkout["with"]["persist-credentials"] is False
    assert "ref" not in checkout["with"]

    fetch = next(
        step for step in steps
        if step["name"].startswith("Fetch PR object history")
    )["run"]

    assert 'init --bare "$bare_repo"' in fetch
    assert 'remote add origin "https://github.com/${GITHUB_REPOSITORY}.git"' in fetch
    assert 'fetch --no-tags origin "+refs/pull/${GITHUB_PR_NUMBER}/head:refs/heads/pr-head"' in fetch
    assert '[ "$fetched_sha" != "$GITHUB_PR_HEAD_SHA" ]' in fetch
    assert "core.hooksPath=/dev/null" in fetch
    assert "core.fsmonitor=false" in fetch
    assert config["permissions"] == {"contents": "read"}
    assert "secrets." not in workflow.read_text()


def test_missing_scanner_report_is_not_a_clean_scan(tmp_path,monkeypatch):
    from types import SimpleNamespace
    monkeypatch.setitem(GATE['run_gitleaks'].__globals__,'find_gitleaks',lambda:'synthetic-scanner')
    monkeypatch.setattr(subprocess,'run',lambda *a,**k:SimpleNamespace(returncode=0))
    with pytest.raises(RuntimeError,match='did not produce'):
        GATE['run_gitleaks'](tmp_path/'report.json')
    assert not (tmp_path/'report.json').exists()


def test_gitleaks_allowlist_has_no_variable_hex_patterns():
    import tomllib

    cfg = tomllib.loads((ROOT / ".gitleaks.toml").read_text(encoding="utf-8"))
    assert cfg["extend"]["useDefault"] is True
    allow = cfg["allowlist"]
    assert allow["regexTarget"] == "match"
    for pattern in allow["regexes"]:
        assert pattern.startswith("^") and pattern.endswith("$"), f"Unanchored allowlist regex: {pattern}"
        for forbidden in ("[0-9a-f]", "[0-9A-F]", "[a-f0-9]", "[A-F0-9]", "{40}", "{64}", ".*"):
            assert forbidden not in pattern, f"Variable pattern {forbidden!r} forbidden in {pattern!r}"


def test_gitleaks_allowlist_negative_controls_detect_different_hex_secrets(tmp_path):
    import hashlib
    import shutil

    pinned = Path("/home/nadeem-sufiyan/.cloudforge-rotation/tools/gitleaks-8.24.3/gitleaks")
    gitleaks_bin = str(pinned) if pinned.is_file() else shutil.which("gitleaks")
    if not gitleaks_bin:
        pytest.skip("gitleaks binary unavailable")

    def fake_hex(tag: bytes) -> str:
        return hashlib.sha256(tag).hexdigest()

    fake_secret = fake_hex(b"neg-key-sha256")
    probe = tmp_path / "probe.json"
    probe.write_text(
        json.dumps(
            {
                "key_sha256": fake_secret,
                "gpg_key_sha256": fake_hex(b"neg-gpg-key-sha256"),
                "valkey-replacement.yaml": fake_hex(b"neg-valkey-replacement"),
                "argocd-valkey-mtls-values.yaml": fake_hex(b"neg-argocd-mtls"),
                "note": f"valkey OCI sha256:{fake_secret};",
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    report = tmp_path / "neg-report.json"
    proc = subprocess.run(
        [
            gitleaks_bin,
            "detect",
            "--no-git",
            "--source",
            str(tmp_path),
            "--config",
            str(ROOT / ".gitleaks.toml"),
            "--no-banner",
            "--report-format",
            "json",
            "--report-path",
            str(report),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 1
    findings = json.loads(report.read_text(encoding="utf-8"))
    assert len(findings) == 5

