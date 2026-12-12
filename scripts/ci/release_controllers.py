#!/usr/bin/env python3
"""Verify all 9 controller release gates + chart trust, publish signed immutable valkey-core & argocd images without rebuilding app images."""
import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from review_workspace import checked_path, open_review_descriptor
from secure_paths import operator_path

RELEASE_MOD_PATH = ROOT / "scripts/release-images.py"
CHART_TRUST_VERIFIER = ROOT / "deploy/release/valkey-core/verify_chart_trust.py"
WORKFLOW_FILE = "release-controllers.yml"
CONTROLLER_SERVICES = ("valkey-core", "argocd")


def _extra_roots() -> tuple[Path, ...]:
    roots = [ROOT.resolve()]
    rt = os.environ.get("RUNNER_TEMP", "").strip()
    if rt:
        roots.append(Path(rt).resolve())
    return tuple(roots)


def _write_confined_text(path: Path, content: str) -> None:
    fd = open_review_descriptor(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, extra_roots=_extra_roots())
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)


def _sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_controller_artifact(folder: Path, service: str, revision: str, scan_path: Path) -> tuple[Path, dict]:
    """Validate saved OCI tarball metadata and layers against its unsuppressed raw Trivy scan."""
    if service not in CONTROLLER_SERVICES:
        raise ValueError(f"Unsupported controller service: {service}")
    archive = folder / "image.tar"
    meta_file = folder / "metadata.json"
    for p in (folder, archive, meta_file, scan_path):
        if p.is_symlink() or not p.exists():
            raise ValueError(f"Missing or symlinked controller artifact: {p}")

    meta = json.loads(meta_file.read_text(encoding="utf-8"))
    if (
        meta.get("service") != service
        or meta.get("revision") != revision
        or meta.get("archive_sha256") != _sha256_file(archive)
        or meta.get("local_image") != f"cloudforge-{service}:release"
        or not re.fullmatch(r"sha256:[0-9a-f]{64}", str(meta.get("image_id", "")))
    ):
        raise ValueError(f"Controller artifact binding mismatch for {service}")

    scan = json.loads(scan_path.read_bytes())
    if not isinstance(scan.get("Results"), list) or not scan.get("Results") or scan.get("Metadata", {}).get("ImageID") != meta["image_id"]:
        raise ValueError(f"Controller scan is missing Results or not bound to exact image for {service}")
    if any(
        item.get("Severity") in {"HIGH", "CRITICAL"}
        for result in scan.get("Results", [])
        for category in ("Vulnerabilities", "Misconfigurations", "Secrets")
        for item in result.get(category, []) or []
    ) or any(result.get("Secrets") for result in scan.get("Results", [])):
        raise ValueError(f"Unresolved scanner findings for {service}")

    if not re.fullmatch(r"[0-9a-f]{64}", str(meta.get("config_sha256", ""))):
        raise ValueError(f"Invalid config_sha256 for {service}")
    layers = meta.get("layers")
    if (
        not isinstance(layers, list)
        or not layers
        or any(not isinstance(layer, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", layer) for layer in layers)
    ):
        raise ValueError(f"Invalid layers list for {service}")
    scanned_layers = scan.get("Metadata", {}).get("DiffIDs") or scan.get("Metadata", {}).get("ImageConfig", {}).get("rootfs", {}).get("diff_ids")
    if scanned_layers is not None and layers != scanned_layers:
        raise ValueError(f"Metadata layers differ from scanned image layers for {service}")
    return archive, meta


def _load_and_verify_docker_image(release_mod: dict, archive: Path, meta: dict, scan_path: Path, docker=subprocess.check_output) -> None:
    docker(["docker", "load", "--input", str(archive)], stderr=subprocess.DEVNULL, text=True)
    loaded_id = docker(["docker", "image", "inspect", meta["local_image"], "--format", "{{.Id}}"], stderr=subprocess.DEVNULL, text=True).strip()
    if loaded_id != meta["image_id"]:
        raise ValueError(f"Loaded controller image differs from scanned image for {meta['service']}")
    cfg_raw = docker(["docker", "image", "inspect", meta["image_id"], "--format", "{{json .Config}}"], stderr=subprocess.DEVNULL, text=True).strip()
    if release_mod["image_config_sha256"](json.loads(cfg_raw)) != meta["config_sha256"]:
        raise ValueError(f"Loaded controller config differs from scanned image for {meta['service']}")
    loaded_layers = json.loads(docker(["docker", "image", "inspect", meta["image_id"], "--format", "{{json .RootFS.Layers}}"], stderr=subprocess.DEVNULL, text=True))
    if loaded_layers != meta["layers"]:
        raise ValueError(f"Loaded controller layers differ from metadata for {meta['service']}")
    scan_meta = json.loads(scan_path.read_bytes()).get("Metadata", {})
    scanned_layers = scan_meta.get("DiffIDs") or scan_meta.get("ImageConfig", {}).get("rootfs", {}).get("diff_ids")
    if scanned_layers is not None and loaded_layers != scanned_layers:
        raise ValueError(f"Loaded controller layers differ from scan metadata for {meta['service']}")


def build_controller_contract(
    *,
    repository: str,
    revision: str,
    run_id: str,
    run_attempt: str,
    controller_images: dict[str, str],
    controller_provenance: dict[str, str],
    argocd_provenance: dict[str, str],
    approval_hash: str | None = None,
) -> dict:
    """Build deterministic controller-only contract payload."""
    manifest: dict = {
        "revision": revision,
        "run_id": run_id,
        "run_attempt": run_attempt,
        "controller_images": controller_images,
        "controller_provenance": controller_provenance,
        "argocd_provenance": argocd_provenance,
    }
    if approval_hash is not None:
        manifest["publication"] = {
            "scope": "synthetic-portfolio-only",
            "independent_review": False,
            "approval_sha256": approval_hash,
        }
    return manifest


def publish_controllers(root: Path, revision: str, output: Path) -> None:
    root = checked_path(root, extra_roots=_extra_roots())
    output = checked_path(output, extra_roots=_extra_roots())
    if (
        os.getenv("GITHUB_ACTIONS") != "true"
        or os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch"
        or os.getenv("GITHUB_REF") != "refs/heads/main"
        or os.getenv("RELEASE_PUBLISH_APPROVED") != "true"
        or os.getenv("CI_CONTROLLER_ZERO_CASH_VERIFIED") != "true"
    ):
        raise ValueError("Controller publishing requires protected manual main release job with zero-cash verification")

    repository = os.environ["GITHUB_REPOSITORY"].lower()
    if not re.fullmatch(r"[a-z0-9_.-]+/[a-z0-9_.-]+", repository):
        raise ValueError("Invalid repository")
    if not re.fullmatch(r"[0-9a-f]{40}", revision) or os.getenv("GITHUB_SHA") != revision:
        raise ValueError("Controller publication source differs from hosted source")

    profile = os.getenv("RELEASE_PUBLICATION_PROFILE", "portfolio")
    if profile not in {"enterprise", "portfolio"}:
        raise ValueError("Unknown publication profile")
    portfolio = profile == "portfolio"

    release_mod = runpy.run_path(str(RELEASE_MOD_PATH))
    run_cmd = release_mod["run"]
    env_name = "release-portfolio" if portfolio else "release"
    approval_hash = None
    if portfolio:
        approval_hash = release_mod["verify_portfolio_approval"](revision, repository)
        release_mod["verify_portfolio_branch"](repository)
    env_payload = json.loads(run_cmd("gh", "api", f"repos/{repository}/environments/{env_name}"))
    release_mod["verify_release_environment"](env_payload, portfolio=portfolio)

    run_id = os.environ["GITHUB_RUN_ID"]
    run_attempt = os.environ["GITHUB_RUN_ATTEMPT"]

    valkey_scan = root / "release-gates/raw/valkey-core-scan.json"
    argo_scan = root / "release-gates/raw/argocd-image-scan.json"
    valkey_archive, valkey_meta = verify_controller_artifact(root / "image-valkey-core", "valkey-core", revision, valkey_scan)
    argo_archive, argo_meta = verify_controller_artifact(root / "image-argocd", "argocd", revision, argo_scan)

    release_mod["verify_release_gates"](
        root,
        revision,
        repository,
        run_id,
        run_attempt,
        controller_image_id=valkey_meta["image_id"],
        argo_image_id=argo_meta["image_id"],
        workflow_file=WORKFLOW_FILE,
    )

    # Recheck the controller-only run/scan DB binding after authenticating all gates.
    intelligence = runpy.run_path(str(ROOT / "deploy/release/valkey-core/trivy_evidence.py"))
    intelligence["verify"](root / "release-gates/raw")

    chart_receipt_path = root / "release-gates/raw/argocd-chart-trust.json"
    if chart_receipt_path.is_symlink() or not chart_receipt_path.is_file():
        raise ValueError("Missing raw argocd-chart-trust.json evidence")
    chart_mod = runpy.run_path(str(CHART_TRUST_VERIFIER))
    chart_env_raw = os.environ.get("ARGOCD_CHART_TRUST_ENROLLMENT", "").strip()
    chart_pub_raw = os.environ.get("ARGOCD_CHART_TRUST_PUBLIC_KEY", "").strip()
    chart_pub_sha = os.environ.get("ARGOCD_CHART_TRUST_KEY_SHA256", "").strip()
    if not chart_env_raw or not chart_pub_raw or not chart_pub_sha:
        raise ValueError("Owner-signed ARGOCD_CHART_TRUST_* enrollment required for publish verification")
    verified_chart_enrollment = chart_mod["verify_owner_chart_enrollment"](
        json.loads(chart_env_raw),
        chart_pub_raw.encode("utf-8"),
        chart_pub_sha,
        repository,
    )
    chart_receipt = json.loads(chart_receipt_path.read_bytes())
    stmt = verified_chart_enrollment["statement"]
    if (
        chart_receipt.get("gate") != "argocd_helm_chart_trust"
        or chart_receipt.get("status") != "PASS"
        or chart_receipt.get("enrollment_sha256") != verified_chart_enrollment["enrollment_sha256"]
        or chart_receipt.get("chart_sha256") != stmt["chart_sha256"]
        or chart_receipt.get("provenance_sha256") != stmt["provenance_sha256"]
        or chart_receipt.get("pgp_fingerprint") != stmt["pgp_fingerprint"]
        or chart_receipt.get("pgp_key_sha256") != stmt["pgp_key_sha256"]
    ):
        raise ValueError("Chart trust evidence does not match owner-signed enrollment")

    _load_and_verify_docker_image(release_mod, valkey_archive, valkey_meta, valkey_scan)
    _load_and_verify_docker_image(release_mod, argo_archive, argo_meta, argo_scan)

    gates_index_sha256 = _sha256_file(root / "release-gates/release-gates.json")
    valkey_evidence = {
        "image_id": valkey_meta["image_id"],
        "archive_sha256": valkey_meta["archive_sha256"],
        "gates_index_sha256": gates_index_sha256,
    }
    argo_evidence = {
        "image_id": argo_meta["image_id"],
        "archive_sha256": argo_meta["archive_sha256"],
        "gates_index_sha256": gates_index_sha256,
        "sbom_sha256": _sha256_file(root / "release-gates/raw/argocd-sbom.json"),
        "inputs_sha256": _sha256_file(ROOT / "deploy/release/argocd/image-inputs.lock.json"),
    }

    controller_images = {}
    for service, meta, ev in (
        ("valkey-core", valkey_meta, valkey_evidence),
        ("argocd", argo_meta, argo_evidence),
    ):
        predicate = release_mod["controller_provenance"](
            ev, repository, revision, run_id, run_attempt, service, workflow_file=WORKFLOW_FILE
        )
        repo = f"ghcr.io/{repository}/{service}"
        tag = f"{repo}:controller-{revision}-{run_id}-{run_attempt}"
        subprocess.check_output(["docker", "tag", meta["image_id"], tag], stderr=subprocess.DEVNULL, text=True)
        push_out = subprocess.check_output(["docker", "push", tag], stderr=subprocess.DEVNULL, text=True)
        pushed = set(re.findall(r"digest:\s*(sha256:[0-9a-f]{64})", push_out))
        if len(pushed) != 1:
            raise ValueError(f"Published registry digest unavailable for {service}")
        published_ref = f"{repo}@{next(iter(pushed))}"
        repo_digests = json.loads(
            subprocess.check_output(["docker", "image", "inspect", tag, "--format", "{{json .RepoDigests}}"], stderr=subprocess.DEVNULL, text=True)
        )
        if not release_mod["DIGEST"].fullmatch(published_ref) or published_ref not in repo_digests:
            raise ValueError(f"Published registry digest mismatch for {service}")
        controller_images[service] = published_ref

        predicate_file = root / f"image-{service}" / "provenance.json"
        if predicate_file.exists() or predicate_file.is_symlink():
            raise ValueError(f"Refusing to overwrite pre-existing provenance file: {predicate_file}")
        _write_confined_text(predicate_file, json.dumps(predicate, sort_keys=True))
        run_cmd("cosign", "sign", "--yes", published_ref)
        run_cmd("cosign", "attest", "--yes", "--type", release_mod["PREDICATE"], "--predicate", str(predicate_file), published_ref)

    manifest = build_controller_contract(
        repository=repository,
        revision=revision,
        run_id=run_id,
        run_attempt=run_attempt,
        controller_images=controller_images,
        controller_provenance=valkey_evidence,
        argocd_provenance=argo_evidence,
        approval_hash=approval_hash,
    )
    release_mod["verify_controller_contract"](
        manifest, repository, revision, run_id, run_attempt, workflow_file=WORKFLOW_FILE, portfolio=portfolio
    )

    contract = root / "controller-contract.json"
    bundle = root / "controller-contract.sigstore.json"
    for p in (contract, bundle, output):
        if p.exists() or p.is_symlink():
            raise ValueError(f"Refusing to overwrite pre-existing or symlinked output: {p}")
    contract_text = json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n"
    _write_confined_text(contract, contract_text)
    run_cmd("cosign", "sign-blob", "--yes", "--bundle", str(bundle), str(contract))
    run_cmd(
        "cosign",
        "verify-blob",
        "--certificate-identity",
        release_mod["workflow_identity"](repository, WORKFLOW_FILE),
        "--certificate-oidc-issuer",
        release_mod["ISSUER"],
        "--certificate-github-workflow-sha",
        revision,
        "--certificate-github-workflow-repository",
        repository,
        "--certificate-github-workflow-ref",
        "refs/heads/main",
        "--certificate-github-workflow-trigger",
        "workflow_dispatch",
        "--bundle",
        str(bundle),
        str(contract),
    )
    _write_confined_text(output, contract_text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=operator_path, required=True)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--output", type=operator_path, required=True)
    parser.add_argument("--publish", action="store_true", required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        parser.error("Refusing to overwrite an existing output")
    publish_controllers(args.artifacts, args.revision, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
