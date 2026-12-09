"""Regression checks for Helm chart PGP trust, controller release workflow, and signed controller contracts."""
import hashlib
import json
import runpy
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
CHART_MOD = runpy.run_path(str(ROOT / "deploy/release/valkey-core/verify_chart_trust.py"))
REL_MOD = runpy.run_path(str(ROOT / "scripts/release-images.py"))
CTRL_PUB_MOD = runpy.run_path(str(ROOT / "scripts/ci/release_controllers.py"))
GATES_MOD = runpy.run_path(str(ROOT / "deploy/release/valkey-core/gates.py"))


def test_enrolled_chart_key_and_sigstore_root_verify_offline():
    trust = CHART_MOD["verify_enrolled_key"]()
    assert trust["independent_third_party_review"] is False
    assert trust["trust_scope"] == "owner-enrolled-upstream-pin"
    assert trust["pgp_key"]["fingerprint"] == "2B8F22F57260EFA67BE1C5824B11F800CD9D2252"
    assert trust["pgp_key"]["sha256"] == "36366596211a1587d018be5b178687799cb2edfc3e3e3c6ccd661b33fc6305ca"


def test_chart_provenance_fails_closed_on_tampered_digest_or_missing_validsig(tmp_path):
    trust = json.loads((ROOT / "deploy/release/argocd/chart-trust.json").read_text())
    chart = tmp_path / "chart.tgz"
    prov = tmp_path / "chart.tgz.prov"
    chart.write_bytes(b"wrong-chart")
    prov.write_bytes(b"wrong-prov")

    with pytest.raises(ValueError, match="Chart tarball"):
        CHART_MOD["verify_chart_provenance"](chart, prov)

    # Create a matching-hash fake pair via temporary custom chart-trust to isolate PGP/payload checks.
    tgz_bytes = b"synthetic-chart-tarball"
    prov_text = (
        "-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA512\n\n"
        f"files:\n  argo-cd-10.20.0.tgz: {hashlib.sha256(tgz_bytes).hexdigest()}\n"
        "-----BEGIN PGP SIGNATURE-----\nfixture\n-----END PGP SIGNATURE-----\n"
    )
    chart.write_bytes(tgz_bytes)
    prov.write_text(prov_text)
    custom_trust = json.loads(json.dumps(trust))
    custom_trust["chart"]["bytes"] = len(tgz_bytes)
    custom_trust["chart"]["sha256"] = hashlib.sha256(tgz_bytes).hexdigest()
    custom_trust["chart"]["provenance_bytes"] = len(prov_text.encode())
    custom_trust["chart"]["provenance_sha256"] = hashlib.sha256(prov_text.encode()).hexdigest()
    custom_trust_path = tmp_path / "trust.json"
    custom_trust_path.write_text(json.dumps(custom_trust))

    def fake_gpg(cmd, **kwargs):
        if "--show-keys" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                "fpr:::::::::2B8F22F57260EFA67BE1C5824B11F800CD9D2252:\n"
                "uid:::::::::Argo Helm maintainers <cncf-argo-security@lists.cncf.io>:\n",
                "",
            )
        if "--import" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "--verify" in cmd:
            return subprocess.CompletedProcess(
                cmd,
                0,
                "[GNUPG:] VALIDSIG 2B8F22F57260EFA67BE1C5824B11F800CD9D2252 2026-01-01 0 0 4 0 1 10 00 2B8F22F57260EFA67BE1C5824B11F800CD9D2252\n",
                "",
            )
        raise AssertionError(cmd)

    receipt = CHART_MOD["verify_chart_provenance"](chart, prov, trust_path=custom_trust_path, runner=fake_gpg)
    assert receipt["status"] == "PASS"
    assert receipt["independent_third_party_review"] is False

    def wrong_fpr_gpg(cmd, **kwargs):
        res = fake_gpg(cmd, **kwargs)
        if "--verify" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "[GNUPG:] VALIDSIG " + "F" * 40 + "\n", "")
        return res

    with pytest.raises(ValueError, match="VALIDSIG"):
        CHART_MOD["verify_chart_provenance"](chart, prov, trust_path=custom_trust_path, runner=wrong_fpr_gpg)


def test_release_controllers_workflow_hardening_and_zero_app_rebuild():
    raw = (ROOT / ".github/workflows/release-controllers.yml").read_text(encoding="utf-8")
    wf = yaml.load(raw, Loader=yaml.BaseLoader)
    assert set(wf["on"]) == {"workflow_dispatch"}
    assert wf["permissions"] == {"contents": "read"}
    assert "persist-credentials: false" in raw
    assert "docker/build-push-action" not in raw
    assert "guard-verification-environment.py" in raw
    assert "--only-binary=:all: --require-hashes" in raw
    for svc in REL_MOD["SERVICES"]:
        assert f"cloudforge-{svc}:release" not in raw
    for job_name, job in wf["jobs"].items():
        assert job["runs-on"] == "ubuntu-24.04"
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if uses:
                assert "@" in uses and len(uses.split("@")[1].split()[0]) == 40
        if job_name == "build-and-gate":
            assert job["environment"] == "release-verification"
        elif job_name == "publish":
            assert "release-portfolio" in job["environment"]


def test_controller_gates_and_controller_contract_separation(tmp_path, monkeypatch):
    rev = "a" * 40
    repo = "sufiyannadeem/cloudforge-ai"
    env = {"GITHUB_REPOSITORY": repo, "GITHUB_RUN_ID": "99", "GITHUB_RUN_ATTEMPT": "1"}
    gate_dir = tmp_path / "gates"
    src_raw = tmp_path / "fetch.json"
    src_raw.write_text('{"requests":6}')
    GATES_MOD["record"](gate_dir, "input_acquisition", rev, None, [src_raw], None, env, workflow_file="release-controllers.yml")
    recorded = json.loads((gate_dir / "input_acquisition.json").read_text())
    assert recorded["workflow"] == f"https://github.com/{repo}/.github/workflows/release-controllers.yml@refs/heads/main"

    with pytest.raises(ValueError, match="Unsupported release workflow"):
        GATES_MOD["workflow"](repo, "untrusted.yml")

    manifest = CTRL_PUB_MOD["build_controller_contract"](
        repository=repo,
        revision=rev,
        run_id="99",
        run_attempt="1",
        controller_images={
            "valkey-core": f"ghcr.io/{repo}/valkey-core@sha256:" + "1" * 64,
            "argocd": f"ghcr.io/{repo}/argocd@sha256:" + "2" * 64,
        },
        controller_provenance={
            "image_id": "sha256:" + "3" * 64,
            "archive_sha256": "4" * 64,
            "gates_index_sha256": "5" * 64,
        },
        argocd_provenance={
            "image_id": "sha256:" + "6" * 64,
            "archive_sha256": "7" * 64,
            "gates_index_sha256": "5" * 64,
            "sbom_sha256": "8" * 64,
            "inputs_sha256": "9" * 64,
        },
        approval_hash="a" * 64,
    )
    calls = []
    monkeypatch.setitem(REL_MOD["verify_controller_contract"].__globals__, "verify_signed_image", lambda img, expected_name, expected, opts, fields: calls.append((img, expected["workflow"]["identity"])))
    REL_MOD["verify_controller_contract"](manifest, repo, rev, "99", "1", portfolio=True)
    assert len(calls) == 2
    assert all(wf_id.endswith("/.github/workflows/release-controllers.yml@refs/heads/main") for _, wf_id in calls)

    # Reject portfolio claims when enterprise mode requested
    with pytest.raises(ValueError, match="ineligible for enterprise"):
        REL_MOD["verify_controller_contract"](manifest, repo, rev, "99", "1", portfolio=False)

    # Reject mixed application + controller payload in controller-only contract check
    mixed = {**manifest, "images": {}}
    with pytest.raises(ValueError, match="must not carry application image mappings"):
        REL_MOD["verify_controller_contract"](mixed, repo, rev, "99", "1", portfolio=True)


def test_render_argocd_accepts_controller_only_contract(tmp_path, monkeypatch):
    directory = ROOT / "deploy/release/valkey-core"
    monkeypatch.syspath_prepend(str(directory))
    renderer = runpy.run_path(str(directory / "render_argocd.py"))
    contract = tmp_path / "controller-contract.json"
    rev = "a" * 40
    manifest = {
        "revision": rev,
        "run_id": "99",
        "run_attempt": "1",
        "controller_images": {
            "argocd": "ghcr.io/sufiyannadeem/cloudforge-ai/argocd@sha256:" + "1" * 64,
            "valkey-core": "ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:" + "2" * 64,
        },
        "controller_provenance": {"image_id": "sha256:" + "3" * 64, "archive_sha256": "4" * 64, "gates_index_sha256": "5" * 64},
        "argocd_provenance": {"image_id": "sha256:" + "6" * 64, "archive_sha256": "7" * 64, "gates_index_sha256": "5" * 64, "sbom_sha256": "8" * 64, "inputs_sha256": "9" * 64},
    }
    contract.write_text(json.dumps(manifest))
    calls = []
    fake_release = {
        "verify_contract": lambda *a, **kw: calls.append(("verify_contract", kw.get("workflow_file"))) or manifest,
        "verify_controller_contract": lambda *a, **kw: calls.append(("verify_controller_contract", kw.get("portfolio"))),
    }
    monkeypatch.setattr(runpy, "run_path", lambda *a: fake_release)
    crds = (ROOT / "deploy/release/argocd/crds.yaml").read_text()
    manifests = (ROOT / "deploy/release/argocd/manifests.yaml").read_text()
    monkeypatch.setitem(renderer["deployment_manifest"].__globals__, "render", lambda up: (crds, manifests, "x" * 64))
    monkeypatch.setitem(renderer["deployment_manifest"].__globals__, "review", lambda rest: [])

    out = renderer["deployment_manifest"]("unused", str(contract), "bundle", "a" * 64, rev)
    assert calls == [("verify_contract", "release-controllers.yml"), ("verify_controller_contract", False)]
    assert "ghcr.io/sufiyannadeem/cloudforge-ai/valkey-core@sha256:" + "2" * 64 in out
    assert "ghcr.io/sufiyannadeem/cloudforge-ai/argocd@sha256:" + "1" * 64 in out
