"""Regression and negative checks for owner-authorized Helm chart trust, controller publication gates, and signed contracts."""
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
DURABLE = runpy.run_path(str(ROOT / "scripts/durable-release.py"))

CHART_FPR = "2B8F22F57260EFA67BE1C5824B11F800CD9D2252"
CHART_UID = "Argo Helm maintainers <cncf-argo-security@lists.cncf.io>"


def _make_owner_keypair(tmp_path: Path):
    priv = tmp_path / "owner.priv.pem"
    pub = tmp_path / "owner.pub.pem"
    subprocess.run(["openssl", "genrsa", "-out", str(priv), "2048"], check=True, capture_output=True)
    subprocess.run(["openssl", "rsa", "-in", str(priv), "-pubout", "-out", str(pub)], check=True, capture_output=True)
    pub_bytes = pub.read_bytes().strip()
    return priv, pub_bytes, hashlib.sha256(pub_bytes).hexdigest()


def _sign_chart_enrollment(priv: Path, stmt: dict) -> dict:
    canonical = DURABLE["canonical"](stmt)
    sig = subprocess.run(
        ["openssl", "dgst", "-sha256", "-sign", str(priv)],
        input=canonical,
        check=True,
        capture_output=True,
    ).stdout.hex()
    return {"statement": stmt, "signature": sig}


def test_chart_trust_fails_without_owner_signature_and_accepts_signed_enrollment(tmp_path):
    priv, pub_bytes, pub_sha = _make_owner_keypair(tmp_path)
    tgz_bytes = b"fixture-chart-tarball"
    tgz_sha = hashlib.sha256(tgz_bytes).hexdigest()
    prov_text = (
        "-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA512\n\n"
        f"files:\n  argo-cd-10.20.0.tgz: {tgz_sha}\n"
        "-----BEGIN PGP SIGNATURE-----\nfixture\n-----END PGP SIGNATURE-----\n"
    )
    key_bytes = b"fixture-asc-public-key"
    stmt = {
        "schema_version": 1,
        "repository": "sufiyannadeem/cloudforge-ai",
        "owner_id": "12345",
        "purpose": "argocd-helm-chart-trust-enrollment",
        "chart_name": "argo-cd",
        "chart_version": "10.20.0",
        "chart_sha256": tgz_sha,
        "chart_bytes": len(tgz_bytes),
        "provenance_sha256": hashlib.sha256(prov_text.encode()).hexdigest(),
        "provenance_bytes": len(prov_text.encode()),
        "pgp_key_sha256": hashlib.sha256(key_bytes).hexdigest(),
        "pgp_fingerprint": CHART_FPR,
        "pgp_uid": CHART_UID,
    }
    envelope = _sign_chart_enrollment(priv, stmt)

    chart = tmp_path / "chart.tgz"
    prov = tmp_path / "chart.tgz.prov"
    key = tmp_path / "chart-key.asc"
    chart.write_bytes(tgz_bytes)
    prov.write_text(prov_text)
    key.write_bytes(key_bytes)

    def fake_gpg(cmd, **kwargs):
        if "--show-keys" in cmd:
            return subprocess.CompletedProcess(cmd, 0, f"fpr:::::::::{CHART_FPR}:\nuid:::::::::{CHART_UID}:\n", "")
        if "--import" in cmd:
            return subprocess.CompletedProcess(cmd, 0, "", "")
        if "--verify" in cmd:
            return subprocess.CompletedProcess(cmd, 0, f"[GNUPG:] VALIDSIG {CHART_FPR} 2026-01-01 0 0 4 0 1 10 00 {CHART_FPR}\n", "")
        raise AssertionError(cmd)

    receipt = CHART_MOD["verify_chart_provenance"](
        chart, prov, key,
        enrollment_envelope=envelope,
        public_key_pem=pub_bytes,
        public_key_sha256=pub_sha,
        repository="sufiyannadeem/cloudforge-ai",
        runner=fake_gpg,
    )
    assert receipt["status"] == "PASS"
    assert receipt["pgp_fingerprint"] == CHART_FPR

    # Reject wrong public key hash pin
    with pytest.raises(ValueError, match="public key pin mismatch"):
        CHART_MOD["verify_chart_provenance"](
            chart, prov, key,
            enrollment_envelope=envelope,
            public_key_pem=pub_bytes,
            public_key_sha256="0" * 64,
            repository="sufiyannadeem/cloudforge-ai",
            runner=fake_gpg,
        )

    # Reject tampered signed statement even if payload digests match
    tampered_env = json.loads(json.dumps(envelope))
    tampered_env["statement"]["owner_id"] = "99999"
    with pytest.raises(ValueError, match="Untrusted signature"):
        CHART_MOD["verify_owner_chart_enrollment"](tampered_env, pub_bytes, pub_sha, "sufiyannadeem/cloudforge-ai")

    # Reject non-UTF8 salt notation bytes only when VALIDSIG still matches; malformed/non-UTF8 without VALIDSIG fails
    def fake_gpg_salt(cmd, **kwargs):
        if "--show-keys" in cmd or "--import" in cmd:
            return fake_gpg(cmd, **kwargs)
        if "--verify" in cmd:
            assert kwargs.get("errors") == "replace"
            raw = (
                b"[GNUPG:] NOTATION_NAME salt@notations.openpgpjs.org\n"
                b"[GNUPG:] NOTATION_DATA t\xfcBR\xd1\n"
                + f"[GNUPG:] VALIDSIG {CHART_FPR} 2026-01-01 0 0 4 0 1 10 00 {CHART_FPR}\n".encode()
            )
            return subprocess.CompletedProcess(cmd, 0, raw.decode("utf-8", errors="replace"), "")
        raise AssertionError(cmd)

    dash_escaped_prov = (
        "-----BEGIN PGP SIGNED MESSAGE-----\nHash: SHA512\n\n"
        "sources:\n- - https://github.com/argoproj/argo-cd\n...\n"
        f"files:\n  argo-cd-10.20.0.tgz: sha256:{tgz_sha}\n"
        "-----BEGIN PGP SIGNATURE-----\nfixture\n-----END PGP SIGNATURE-----\n"
    )
    prov_dash = tmp_path / "dash.tgz.prov"
    prov_dash.write_text(dash_escaped_prov, encoding="utf-8")
    stmt_dash = {
        **stmt,
        "provenance_sha256": hashlib.sha256(dash_escaped_prov.encode("utf-8")).hexdigest(),
        "provenance_bytes": len(dash_escaped_prov.encode("utf-8")),
    }
    env_dash = _sign_chart_enrollment(priv, stmt_dash)
    salt_receipt = CHART_MOD["verify_chart_provenance"](
        chart, prov_dash, key,
        enrollment_envelope=env_dash,
        public_key_pem=pub_bytes,
        public_key_sha256=pub_sha,
        repository="sufiyannadeem/cloudforge-ai",
        runner=fake_gpg_salt,
    )
    assert salt_receipt["status"] == "PASS"

    # Reject fetch_and_verify when controller-acquisition lock is blocked
    blocked_lock = tmp_path / "blocked-controller-acquisition.json"
    blocked_lock.write_text(
        json.dumps({"schema_version": 1, "status": "BLOCKED_METADATA_OR_TRUST", "activation_enabled": False, "blockers": ["synthetic"]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="incomplete"):
        CHART_MOD["fetch_and_verify"](
            tmp_path / "dl",
            enrollment_envelope=envelope,
            public_key_pem=pub_bytes,
            public_key_sha256=pub_sha,
            repository="sufiyannadeem/cloudforge-ai",
            acq_lock=blocked_lock,
        )


def test_workflows_hardening_disk_floor_and_signed_controller_consumption():
    rc_raw = (ROOT / ".github/workflows/release-controllers.yml").read_text(encoding="utf-8")
    rc_wf = yaml.load(rc_raw, Loader=yaml.BaseLoader)
    assert set(rc_wf["on"]) == {"workflow_dispatch"}
    assert rc_wf["permissions"] == {"contents": "read"}
    assert "persist-credentials: false" in rc_raw
    assert "docker/build-push-action" not in rc_raw
    assert "guard-verification-environment.py" in rc_raw
    assert "--only-binary=:all: --require-hashes" in rc_raw
    assert "8589934592" in rc_raw
    assert 'rm -rf "$TRIVY_CACHE_DIR"' in rc_raw
    assert 'TRIVY_CACHE_DIR: ${{ runner.temp }}' not in rc_raw
    assert 'TRIVY_CACHE_DIR=$RUNNER_TEMP/trivy-cache' in rc_raw
    for svc in REL_MOD["SERVICES"]:
        assert f"cloudforge-{svc}:release" not in rc_raw
    for job_name, job in rc_wf["jobs"].items():
        assert job["runs-on"] == "ubuntu-24.04"
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if uses:
                assert "@" in uses and len(uses.split("@")[1].split()[0]) == 40
        if job_name == "build-and-gate":
            assert job["environment"] == "release-verification"
        elif job_name == "publish":
            assert "release-portfolio" in job["environment"]

    acc_raw = (ROOT / ".github/workflows/hosted-k8s-acceptance.yml").read_text(encoding="utf-8")
    assert "verify-controller-release" in acc_raw
    assert "render_argocd.py --deploy-render" in acc_raw
    assert "cloudforge-argocd:it" not in acc_raw
    assert "cloudforge-valkey-core:it" not in acc_raw
    assert "8589934592" in acc_raw


def test_controller_gates_and_artifact_verifier_fail_closed(tmp_path, monkeypatch):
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

    # verify_controller_artifact rejects empty Results list in scan
    folder = tmp_path / "image-valkey-core"
    folder.mkdir()
    tar = folder / "image.tar"
    tar.write_bytes(b"tar-fixture")
    img_id = "sha256:" + "3" * 64
    (folder / "metadata.json").write_text(json.dumps({
        "service": "valkey-core",
        "revision": rev,
        "local_image": "cloudforge-valkey-core:release",
        "image_id": img_id,
        "config_sha256": "4" * 64,
        "layers": ["sha256:" + "5" * 64],
        "archive_sha256": hashlib.sha256(b"tar-fixture").hexdigest(),
    }))
    bad_scan = tmp_path / "scan.json"
    bad_scan.write_text(json.dumps({"Metadata": {"ImageID": img_id}, "Results": []}))
    with pytest.raises(ValueError, match="missing Results"):
        CTRL_PUB_MOD["verify_controller_artifact"](folder, "valkey-core", rev, bad_scan)

    manifest = CTRL_PUB_MOD["build_controller_contract"](
        repository=repo,
        revision=rev,
        run_id="99",
        run_attempt="1",
        controller_images={
            "valkey-core": f"ghcr.io/{repo}/valkey-core@sha256:" + "1" * 64,
            "argocd": f"ghcr.io/{repo}/argocd@sha256:" + "2" * 64,
        },
        controller_provenance={"image_id": img_id, "archive_sha256": "4" * 64, "gates_index_sha256": "5" * 64},
        argocd_provenance={"image_id": "sha256:" + "6" * 64, "archive_sha256": "7" * 64, "gates_index_sha256": "5" * 64, "sbom_sha256": "8" * 64, "inputs_sha256": "9" * 64},
        approval_hash="a" * 64,
    )
    calls = []
    monkeypatch.setitem(REL_MOD["verify_controller_contract"].__globals__, "verify_signed_image", lambda img, expected_name, expected, opts, fields: calls.append((img, expected["workflow"]["identity"])))
    REL_MOD["verify_controller_contract"](manifest, repo, rev, "99", "1", portfolio=True)
    assert len(calls) == 2

    with pytest.raises(ValueError, match="ineligible for enterprise"):
        REL_MOD["verify_controller_contract"](manifest, repo, rev, "99", "1", portfolio=False)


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

    # Reject path traversal outside approved workspace across CLI/module boundaries
    with pytest.raises(ValueError, match="outside an approved workspace|traverse parent"):
        renderer["deployment_manifest"]("unused", "/etc/passwd", "bundle", "a" * 64, rev)
    with pytest.raises(ValueError, match="outside an approved workspace|traverse parent"):
        CHART_MOD["_mkdir_confined"](tmp_path / ".." / "escape")
    with pytest.raises(ValueError, match="outside an approved workspace|traverse parent"):
        CTRL_PUB_MOD["publish_controllers"](tmp_path / ".." / "escape", rev, tmp_path / "out.json")
