#!/usr/bin/env python3
"""Hosted Kind/ArgoCD/Valkey & 9-image Kubernetes acceptance orchestrator.

Reuses verified immutable GHCR images from release-images.yml (e.g. 47772484905/1)
without rebuilding them, enforces zero-cash/protected-env/revision/signature guards,
coordinates controller inputs through documented interfaces, and supports safe
reuse across subsequent infrastructure-only commits.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

import secrets

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = runpy.run_path(str(ROOT / "scripts/review_workspace.py"))
MAX_CONFINED_BYTES = WORKSPACE["MAX_JSON_BYTES"]
EXPECTED_REPO = "sufiyannadeem/cloudforge-ai"
EXPECTED_OWNER = "sufiyannadeem"
DEFAULT_RELEASE_REVISION = "717eb53d12afab4a69a0c2b278d073972e413f21"
DEFAULT_RELEASE_RUN_ID = "47772484905"
DEFAULT_RELEASE_RUN_ATTEMPT = "1"
DEFAULT_RELEASE_CONTRACT_SHA256 = "a1ab0a284f43e5115bf994cbe1890b171855632bb5dd2561335d875e22301414"


def _extra_roots(repo_root: Path = ROOT) -> tuple[Path, ...]:
    roots = [repo_root.resolve(), Path.home() / ".local/state/cloudforge"]
    rt = os.environ.get("RUNNER_TEMP", "").strip()
    if rt:
        roots.append(Path(rt).resolve())
    return tuple(roots)


def _read_confined_bytes(path: Path, *, repo_root: Path = ROOT) -> bytes:
    with WORKSPACE["open_review_file"](path, extra_roots=_extra_roots(repo_root)) as stream:
        data = stream.read(MAX_CONFINED_BYTES + 1)
    if len(data) > MAX_CONFINED_BYTES:
        raise ValueError(f"Input file exceeds {MAX_CONFINED_BYTES} byte limit")
    return data


def _write_confined_text(path: Path, content: str, *, repo_root: Path = ROOT) -> None:
    fd = WORKSPACE["open_review_descriptor"](
        path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, extra_roots=_extra_roots(repo_root),
    )
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)

# Verified non-application-image infrastructure paths allowed across reused-release commits.
INFRA_ONLY_ALLOWED_PREFIXES = (
    ".github/workflows/kind-node.yml",
    ".github/workflows/release-controllers.yml",
    ".github/workflows/hosted-k8s-acceptance.yml",
    ".gitleaks.toml",
    "scripts/ci/",
    "scripts/render-tenant-isolation.py",
    "scripts/verify-tenant-acceptance.py",
    "deploy/release/argocd/",
    "deploy/release/valkey-core/",
    "deploy/readiness/",
    "deploy/security/",
    "docs/",
    "tests/",
    "ci/",
)
# Exact transitive build inputs of the 9 published images in .github/workflows/release-images.yml.
APP_TRANSITIVE_INPUT_PATHS = (
    "services/project-service",
    "services/infrastructure-service",
    "services/deployment-service",
    "services/aiops-service",
    "services/finops-service",
    "services/service-identity",
    "frontend",
    "ci/semantic-corpus",
    "deploy/recovery",
    "deploy/postgres",
    "monitoring",
)
DENIED_APP_REUSE_PREFIXES = tuple(f"{p}/" for p in APP_TRANSITIVE_INPUT_PATHS) + (
    "scripts/release-images.py",
    "scripts/package-semantic-release.py",
    "scripts/verify-rag-release.py",
    "docker-compose",
)


def _gh_api(path: str, *, runner=subprocess.run) -> dict:
    proc = runner(["gh", "api", path], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def verify_zero_cash_and_environment(*, api_fn=None) -> dict:
    """Fail closed unless running on public github-hosted ubuntu-24.04 under release-verification."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise ValueError("Hosted GitHub Actions runner required")
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Protected refs/heads/main execution required")
    repo = os.environ.get("GITHUB_REPOSITORY", "").lower()
    if repo != EXPECTED_REPO:
        raise ValueError(f"Unexpected repository: {repo}")

    for flag in ("CI_CONTROLLER_ZERO_CASH_VERIFIED", "CI_ACQUISITION_APPROVED", "CI_CONTROLLER_ACQUISITION_APPROVED"):
        if os.environ.get(flag) != "true":
            raise ValueError(f"Required protected environment approval missing: {flag}")
    for pin_name in (
        "CI_ACQUISITION_LOCK_SHA256",
        "CI_CONTROLLER_ACQUISITION_LOCK_SHA256",
        "HOSTED_EXECUTION_LOCK_SHA256",
        "SEMANTIC_CANDIDATE_SHA256",
    ):
        val = os.environ.get(pin_name, "")
        if not re.fullmatch(r"[0-9a-f]{64}", val) or val == "0" * 64:
            raise ValueError(f"Valid 64-hex pin required: {pin_name}")

    api_fn = api_fn or _gh_api
    repo_meta = api_fn(f"repos/{EXPECTED_REPO}")
    if repo_meta.get("private") is not False or repo_meta.get("visibility") != "public":
        raise ValueError("Zero-cash standard runner execution requires a public repository")
    if (repo_meta.get("owner") or {}).get("login") != EXPECTED_OWNER:
        raise ValueError("Repository owner mismatch")

    env_meta = api_fn(f"repos/{EXPECTED_REPO}/environments/release-verification")
    rules = env_meta.get("protection_rules") or []
    has_reviewer = any(r.get("type") == "required_reviewers" and r.get("reviewers") for r in rules)
    if env_meta.get("can_admins_bypass") is not False or not has_reviewer:
        raise ValueError("Protected release-verification environment with required_reviewers required")

    return {"status": "ZERO_CASH_AND_ENV_VERIFIED", "repository": repo}


def verify_transitive_build_inputs_unchanged(
    release_revision: str,
    head_sha: str,
    *,
    repo_root: Path = ROOT,
    runner=subprocess.run,
) -> dict[str, str]:
    """Prove every transitive 9-image build-input tree object is identical across revisions."""
    trees = {}
    for rel_path in APP_TRANSITIVE_INPUT_PATHS:
        rel_obj = runner(
            ["git", "-C", str(repo_root), "rev-parse", f"{release_revision}:{rel_path}"],
            capture_output=True, text=True, check=False,
        )
        head_obj = runner(
            ["git", "-C", str(repo_root), "rev-parse", f"{head_sha}:{rel_path}"],
            capture_output=True, text=True, check=False,
        )
        if rel_obj.returncode != 0 or head_obj.returncode != 0:
            raise ValueError(f"Missing transitive build-input path {rel_path}; fresh release required")
        if rel_obj.stdout.strip() != head_obj.stdout.strip():
            raise ValueError(f"Transitive build-input tree modified for {rel_path}; fresh release required")
        trees[rel_path] = head_obj.stdout.strip()
    return trees


def verify_infra_only_reuse_delta(
    release_revision: str,
    head_sha: str,
    *,
    repo_root: Path = ROOT,
    runner=subprocess.run,
    check_trees: bool = True,
) -> list[str]:
    """Allow reusing a verified application release iff transitive 9-image build inputs are identical."""
    for label, rev in (("release_revision", release_revision), ("head_sha", head_sha)):
        if not re.fullmatch(r"[0-9a-f]{40}", rev or ""):
            raise ValueError(f"Exact 40-hex SHA required for {label}")
    if release_revision == head_sha:
        return []

    anc = runner(
        ["git", "-C", str(repo_root), "merge-base", "--is-ancestor", release_revision, head_sha],
        capture_output=True, text=True, check=False,
    )
    if anc.returncode != 0:
        raise ValueError("Verified release_revision is not an ancestor of current head_sha")

    diff = runner(
        ["git", "-C", str(repo_root), "diff", "--name-only", f"{release_revision}..{head_sha}"],
        capture_output=True, text=True, check=True,
    )
    changed = [line.strip() for line in diff.stdout.splitlines() if line.strip()]
    for path in changed:
        if any(path.startswith(denied) for denied in DENIED_APP_REUSE_PREFIXES):
            raise ValueError(f"Application runtime/image path changed since {release_revision}; fresh release required: {path}")
        if not any(path == allowed or path.startswith(allowed) for allowed in INFRA_ONLY_ALLOWED_PREFIXES):
            raise ValueError(f"Non-infrastructure path changed since {release_revision}; fresh release required: {path}")
    if check_trees:
        verify_transitive_build_inputs_unchanged(release_revision, head_sha, repo_root=repo_root, runner=runner)
    return changed


def verify_reused_application_release(
    *,
    contract_path: Path,
    bundle_path: Path,
    release_revision: str,
    release_run_id: str,
    release_run_attempt: str,
    contract_sha256: str,
    profile: str,
    head_sha: str,
    repo_root: Path = ROOT,
    api_fn=None,
    runner=subprocess.run,
    verify_registry_pulls: bool = True,
) -> dict:
    """Authenticate reused 9-image release contract, provenance, and immutable GHCR pulls (no rebuild)."""
    if profile not in {"portfolio", "enterprise"}:
        raise ValueError(f"Unsupported publication profile: {profile}")
    if not re.fullmatch(r"[1-9][0-9]*", str(release_run_id)) or not re.fullmatch(r"[1-9][0-9]*", str(release_run_attempt)):
        raise ValueError("Positive integer release_run_id and release_run_attempt required")
    if not re.fullmatch(r"[0-9a-f]{64}", contract_sha256 or ""):
        raise ValueError("Exact 64-hex contract_sha256 required")

    changed = verify_infra_only_reuse_delta(release_revision, head_sha, repo_root=repo_root, runner=runner)

    api_fn = api_fn or _gh_api
    run_meta = api_fn(f"repos/{EXPECTED_REPO}/actions/runs/{release_run_id}/attempts/{release_run_attempt}")
    if (
        run_meta.get("head_sha") != release_revision
        or run_meta.get("head_branch") != "main"
        or run_meta.get("event") != "workflow_dispatch"
        or run_meta.get("path") != ".github/workflows/release-images.yml"
        or run_meta.get("status") != "completed"
        or run_meta.get("conclusion") != "success"
    ):
        raise ValueError(f"Release run {release_run_id}/{release_run_attempt} is not a successful main workflow_dispatch at {release_revision}")

    # Verify release-contract.json + Cosign signatures + semantic binding via scripts/release-images.py
    release_mod = runpy.run_path(str(repo_root / "scripts/release-images.py"))
    saved_prep = os.environ.get("SEMANTIC_PREPARATION_SHA")
    try:
        os.environ["SEMANTIC_PREPARATION_SHA"] = release_revision
        with tempfile.TemporaryDirectory(prefix="cloudforge-contract-check-") as td:
            os.chmod(td, 0o700)
            snap_c = Path(td) / "release-contract.json"
            snap_b = Path(td) / "release-contract.sigstore.json"
            snap_c.write_bytes(_read_confined_bytes(contract_path, repo_root=repo_root))
            snap_b.write_bytes(_read_confined_bytes(bundle_path, repo_root=repo_root))
            manifest = release_mod["verify_contract"](snap_c, snap_b, contract_sha256, EXPECTED_REPO, release_revision)
        release_mod["verify_manifest"](
            manifest, EXPECTED_REPO, release_revision, str(release_run_id), str(release_run_attempt),
            portfolio=(profile == "portfolio"),
        )
        selected = release_mod["select_images"]({}, manifest, portfolio=(profile == "portfolio"))
    finally:
        if saved_prep is None:
            os.environ.pop("SEMANTIC_PREPARATION_SHA", None)
        else:
            os.environ["SEMANTIC_PREPARATION_SHA"] = saved_prep

    if verify_registry_pulls:
        for service, ref in sorted(manifest["images"].items()):
            runner(["docker", "pull", "--quiet", ref], check=True, capture_output=True, text=True, timeout=300)
            prov = manifest["provenance"][service]
            img_id = runner(["docker", "image", "inspect", ref, "--format", "{{.Id}}"], check=True, capture_output=True, text=True).stdout.strip()
            if img_id != prov["image_id"]:
                raise ValueError(f"Pulled image ID mismatch for {service}: {img_id} != {prov['image_id']}")
            if "config_sha256" in prov:
                cfg_obj = json.loads(runner(["docker", "image", "inspect", ref, "--format", "{{json .Config}}"], check=True, capture_output=True, text=True).stdout)
                if release_mod["image_config_sha256"](cfg_obj) != prov["config_sha256"]:
                    v28_defaults = {
                        "Hostname": "", "Domainname": "", "AttachStdin": False, "AttachStdout": False, "AttachStderr": False,
                        "Tty": False, "OpenStdin": False, "StdinOnce": False, "Cmd": None, "Image": "",
                        "Volumes": None, "Entrypoint": None, "OnBuild": None,
                    }
                    if release_mod["image_config_sha256"]({**v28_defaults, **cfg_obj}) != prov["config_sha256"]:
                        raise ValueError(f"Pulled config SHA256 mismatch for {service}")

    return {
        "status": "REUSED_RELEASE_VERIFIED",
        "release_revision": release_revision,
        "head_sha": head_sha,
        "infra_only_changed_paths": changed,
        "release_run": f"{release_run_id}/{release_run_attempt}",
        "contract_sha256": contract_sha256,
        "images": manifest["images"],
        "image_ids": {svc: manifest["provenance"][svc]["image_id"] for svc in sorted(manifest["images"])},
        "selected": selected,
    }


def verify_published_controllers(
    *,
    contract_path: Path,
    bundle_path: Path,
    controller_revision: str,
    controller_run_id: str,
    controller_run_attempt: str,
    contract_sha256: str,
    profile: str,
    head_sha: str,
    repo_root: Path = ROOT,
    api_fn=None,
    runner=subprocess.run,
    verify_registry_pulls: bool = True,
) -> dict:
    """Authenticate signed controller contract (valkey-core + argocd) from release-controllers.yml and pull exact digests."""
    if profile not in {"portfolio", "enterprise"}:
        raise ValueError(f"Unsupported publication profile: {profile}")
    if not re.fullmatch(r"[0-9a-f]{40}", controller_revision or ""):
        raise ValueError("Exact 40-hex controller_revision required")
    if not re.fullmatch(r"[1-9][0-9]*", str(controller_run_id)) or not re.fullmatch(r"[1-9][0-9]*", str(controller_run_attempt)):
        raise ValueError("Positive integer controller_run_id and controller_run_attempt required")
    if not re.fullmatch(r"[0-9a-f]{64}", contract_sha256 or ""):
        raise ValueError("Exact 64-hex controller contract_sha256 required")
    if not re.fullmatch(r"[0-9a-f]{40}", head_sha or ""):
        raise ValueError("Exact 40-hex head_sha required")

    if controller_revision != head_sha:
        anc = runner(
            ["git", "-C", str(repo_root), "merge-base", "--is-ancestor", controller_revision, head_sha],
            capture_output=True, text=True, check=False,
        )
        if anc.returncode != 0:
            raise ValueError("Verified controller_revision is not an ancestor of current head_sha")

    api_fn = api_fn or _gh_api
    run_meta = api_fn(f"repos/{EXPECTED_REPO}/actions/runs/{controller_run_id}/attempts/{controller_run_attempt}")
    if (
        run_meta.get("head_sha") != controller_revision
        or run_meta.get("head_branch") != "main"
        or run_meta.get("event") != "workflow_dispatch"
        or run_meta.get("path") != ".github/workflows/release-controllers.yml"
        or run_meta.get("status") != "completed"
        or run_meta.get("conclusion") != "success"
    ):
        raise ValueError(
            f"Controller run {controller_run_id}/{controller_run_attempt} is not a successful main workflow_dispatch at {controller_revision}"
        )

    release_mod = runpy.run_path(str(repo_root / "scripts/release-images.py"))
    with tempfile.TemporaryDirectory(prefix="cloudforge-ctrl-contract-") as td:
        os.chmod(td, 0o700)
        snap_c = Path(td) / "controller-contract.json"
        snap_b = Path(td) / "controller-contract.sigstore.json"
        snap_c.write_bytes(_read_confined_bytes(contract_path, repo_root=repo_root))
        snap_b.write_bytes(_read_confined_bytes(bundle_path, repo_root=repo_root))
        manifest = release_mod["verify_contract"](
            snap_c, snap_b, contract_sha256, EXPECTED_REPO, controller_revision, workflow_file="release-controllers.yml"
        )
    release_mod["verify_controller_contract"](
        manifest,
        EXPECTED_REPO,
        controller_revision,
        str(controller_run_id),
        str(controller_run_attempt),
        workflow_file="release-controllers.yml",
        portfolio=(profile == "portfolio"),
    )

    valkey_id = manifest["controller_provenance"]["image_id"]
    argocd_id = manifest["argocd_provenance"]["image_id"]
    if verify_registry_pulls:
        for svc, expected_id in (("valkey-core", valkey_id), ("argocd", argocd_id)):
            ref = manifest["controller_images"][svc]
            runner(["docker", "pull", "--quiet", ref], check=True, capture_output=True, text=True, timeout=300)
            pulled_id = runner(["docker", "image", "inspect", ref, "--format", "{{.Id}}"], check=True, capture_output=True, text=True).stdout.strip()
            if pulled_id != expected_id:
                raise ValueError(f"Pulled controller image ID mismatch for {svc}: {pulled_id} != {expected_id}")

    return {
        "status": "SIGNED_CONTROLLERS_VERIFIED",
        "controller_revision": controller_revision,
        "controller_run": f"{controller_run_id}/{controller_run_attempt}",
        "contract_sha256": contract_sha256,
        "controller_images": manifest["controller_images"],
        "valkey_image_id": valkey_id,
        "argocd_image_id": argocd_id,
    }


def verify_controller_prerequisites(*, repo_root: Path = ROOT) -> dict:
    """Coordinate controller locks through documented interfaces without weakening existing gates."""
    ctrl = runpy.run_path(str(repo_root / "scripts/ci/controller-acquisition.py"))
    lock, ctrl_hash = ctrl["load"](repo_root / "ci/controller-acquisition.json")

    review = runpy.run_path(str(repo_root / "deploy/release/argocd/review_inputs.py"))
    budget = review["verify_execution_budget"](
        os.environ["HOSTED_EXECUTION_LOCK_SHA256"],
        "full",
        policy_path=repo_root / "deploy/release/argocd/hosted-execution.lock.json",
        image_path=repo_root / "deploy/release/argocd/image-inputs.lock.json",
        node_path=repo_root / "deploy/release/argocd/kind-node.lock.json",
        inventory_path=repo_root / "deploy/release/argocd/hosted-acquisition-inventory.json",
    )

    k8s_it = runpy.run_path(str(repo_root / "deploy/release/valkey-core/argocd_k8s_integration.py"))
    node = k8s_it["load_node"](repo_root / "deploy/release/argocd/kind-node.lock.json")
    k8s_it["authenticate_node"](node)

    argo_lock_path = repo_root / "deploy/release/argocd/LOCK.json"
    if not argo_lock_path.is_file():
        raise ValueError("Missing deploy/release/argocd/LOCK.json")
    argo_lock = json.loads(argo_lock_path.read_text(encoding="utf-8"))
    for name in ("crds.yaml", "least-privilege.yaml", "manifests.yaml", "valkey-replacement.yaml"):
        actual = hashlib.sha256((repo_root / "deploy/release/argocd" / name).read_bytes()).hexdigest()
        if argo_lock.get(name) != actual:
            raise ValueError(f"Argo CD LOCK.json mismatch for {name}")

    return {
        "controller_lock_sha256": ctrl_hash,
        "objects_count": len(lock["objects"]),
        "execution_profile": budget["profile"],
        "kind_node_image": node["image"],
        "kind_node_version": node["version"],
    }


def _validate_argocd_k8s_evidence(argo_res: dict) -> dict:
    """Ensure upstream argocd_k8s_integration proved GitOps reconciliation and Valkey mTLS."""
    if argo_res.get("status") != "PASS":
        raise ValueError("argocd_k8s_integration must PASS before 9-image acceptance")
    checks = argo_res.get("checks") or {}
    required = (
        "authorized_project_rbac",
        "app_synced_healthy",
        "second_project_synced",
        "cross_project_destination_denied",
        "second_commit_reconciled",
        "positive_control_handshake",
        "neg:no_client_cert",
        "neg:rogue_ca_client_cert",
        "neg:wrong_server_ca",
        "neg:hostname_mismatch",
        "neg:plaintext",
        "positive_control_after_negatives",
    )
    missing = [name for name in required if checks.get(name) is not True]
    if missing:
        raise ValueError(f"argocd_k8s_integration missing required GitOps/mTLS proofs: {missing}")
    return {
        "gitops_reconciled": True,
        "cross_project_destination_denied": True,
        "valkey_mtls_and_negatives_verified": True,
    }


def _generate_in_cluster_tls_bundle(td: Path) -> dict[str, str]:
    """Generate an ephemeral in-cluster CA and server certificates for Postgres & synthetic K8s mock."""
    ca_key = td / "ca.key"
    ca_crt = td / "ca.crt"
    subprocess.run(["openssl", "genrsa", "-out", str(ca_key), "2048"], check=True, capture_output=True)
    subprocess.run(
        ["openssl", "req", "-x509", "-new", "-nodes", "-key", str(ca_key), "-sha256", "-days", "2", "-subj", "/CN=cloudforge-kind-ca", "-out", str(ca_crt)],
        check=True, capture_output=True,
    )
    out = {"ca_crt": ca_crt.read_text(encoding="utf-8")}
    for svc in ("cf-postgres", "cf-k8s-mock", "inference-worker"):
        key = td / f"{svc}.key"
        csr = td / f"{svc}.csr"
        crt = td / f"{svc}.crt"
        ext = td / f"{svc}.ext"
        ext.write_text(f"subjectAltName=DNS:{svc},DNS:{svc}.cloudforge.svc,DNS:{svc}.cloudforge.svc.cluster.local\nextendedKeyUsage=serverAuth\n", encoding="utf-8")
        subprocess.run(["openssl", "genrsa", "-out", str(key), "2048"], check=True, capture_output=True)
        subprocess.run(["openssl", "req", "-new", "-key", str(key), "-subj", f"/CN={svc}.cloudforge.svc", "-out", str(csr)], check=True, capture_output=True)
        subprocess.run(["openssl", "x509", "-req", "-in", str(csr), "-CA", str(ca_crt), "-CAkey", str(ca_key), "-CAcreateserial", "-out", str(crt), "-days", "2", "-extfile", str(ext)], check=True, capture_output=True)
        out[f"{svc}_crt"] = crt.read_text(encoding="utf-8")
        out[f"{svc}_key"] = key.read_text(encoding="utf-8")
    return out


def _apply_and_wait_service_deployment(runner, gate, ctx: str, yaml_mod, *, name: str, image: str, port: int, env: list[dict], args: list[str] | None = None, volume_mounts: list[dict] | None = None, volumes: list[dict] | None = None) -> None:
    """Deploy a hardened non-root application Deployment + ClusterIP Service in namespace cloudforge."""
    container = {
        "name": name,
        "image": image,
        "imagePullPolicy": "Never",
        "ports": [{"containerPort": port}],
        "env": env,
        "readinessProbe": {"tcpSocket": {"port": port}, "initialDelaySeconds": 1, "periodSeconds": 1, "failureThreshold": 30},
        "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}},
    }
    if args:
        container["args"] = args
    if volume_mounts:
        container["volumeMounts"] = volume_mounts
    dep = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": name, "namespace": "cloudforge"},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": name}},
            "template": {
                "metadata": {"labels": {"app": name}},
                "spec": {
                    "automountServiceAccountToken": False,
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001, "fsGroup": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                    "containers": [container],
                    "volumes": volumes or [],
                },
            },
        },
    }
    svc = {
        "apiVersion": "v1",
        "kind": "Service",
        "metadata": {"name": name, "namespace": "cloudforge"},
        "spec": {"selector": {"app": name}, "ports": [{"port": port, "targetPort": port}]},
    }
    runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml_mod.safe_dump_all([dep, svc]), text=True, check=True, timeout=60)
    gate.kubectl(["rollout", "status", f"deployment/{name}", "-n", "cloudforge", "--timeout=120s"], timeout=130)


def _wait_pod_succeeded(runner, ctx: str, name: str, *, namespace: str = "cloudforge", timeout_s: int = 90) -> None:
    """Wait for a single-run Pod to reach phase Succeeded, failing fast with logs if phase Failed."""
    import time

    deadline = time.monotonic() + timeout_s
    while True:
        res = runner(
            ["kubectl", "--context", ctx, "get", "pod", name, "-n", namespace, "-o", "json"],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        pod = json.loads(res.stdout)
        status = pod.get("status") or {}
        phase = status.get("phase")
        if phase == "Succeeded":
            return
        if phase == "Failed":
            logs = runner(
                ["kubectl", "--context", ctx, "logs", name, "-n", namespace],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            raise RuntimeError(
                f"Pod {namespace}/{name} failed (statuses={status.get('containerStatuses')}): "
                f"stdout={logs.stdout[-1500:]!r} stderr={logs.stderr[-500:]!r}"
            )
        if time.monotonic() >= deadline:
            logs = runner(
                ["kubectl", "--context", ctx, "logs", name, "-n", namespace],
                capture_output=True,
                text=True,
                check=False,
                timeout=20,
            )
            raise TimeoutError(
                f"Timed out waiting for Pod {namespace}/{name} Succeeded (phase={phase}, "
                f"statuses={status.get('containerStatuses')}): logs={logs.stdout[-1500:]!r}"
            )
        time.sleep(1.0)


def run_kind_nine_image_acceptance(
    *,
    release_info_path: Path,
    argocd_k8s_path: Path,
    kind_bin: Path,
    output_path: Path,
    controller_info_path: Path | None = None,
    repo_root: Path = ROOT,
    runner=subprocess.run,
) -> dict:
    """Create ephemeral Kind >=1.35.11 cluster, load 9 verified GHCR images (no rebuild),
    verify GitOps/Valkey mTLS, tenant isolation/RBAC/NetworkPolicies, Postgres TLS, and 4-capability E2E."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise ValueError("Hosted GitHub Actions runner required")

    release_info = json.loads(_read_confined_bytes(release_info_path, repo_root=repo_root).decode("utf-8"))
    argo_res = json.loads(_read_confined_bytes(argocd_k8s_path, repo_root=repo_root).decode("utf-8"))
    gitops_ev = _validate_argocd_k8s_evidence(argo_res)

    k8s_it = runpy.run_path(str(repo_root / "deploy/release/valkey-core/argocd_k8s_integration.py"))
    node = k8s_it["load_node"](repo_root / "deploy/release/argocd/kind-node.lock.json")
    k8s_it["authenticate_node"](node)

    tenant_mod = runpy.run_path(str(repo_root / "scripts/render-tenant-isolation.py"))
    acc_mod = runpy.run_path(str(repo_root / "scripts/verify-tenant-acceptance.py"))
    rollouts_mod = runpy.run_path(str(repo_root / "scripts/ci/rollouts_quota.py"))
    cel_safety_mod = runpy.run_path(str(repo_root / "tests/test_tenant_cel_safety.py"))
    cel_equiv_mod = runpy.run_path(str(repo_root / "tests/test_tenant_cel_equivalence.py"))
    controller_info = {"kind_node_image": node["image"], "kind_node_version": node["version"]}
    if controller_info_path is not None:
        signed_ctrl = json.loads(_read_confined_bytes(controller_info_path, repo_root=repo_root).decode("utf-8"))
        if signed_ctrl.get("status") != "SIGNED_CONTROLLERS_VERIFIED":
            raise ValueError("Signed controller release verification required")
        argo_ev = argo_res.get("evidence") or {}
        if (
            argo_ev.get("valkey_image_id") != signed_ctrl.get("valkey_image_id")
            or argo_ev.get("argocd_image_id") != signed_ctrl.get("argocd_image_id")
        ):
            raise ValueError("argocd_k8s_integration did not execute against signed GHCR controller images")
        controller_info.update({
            "controller_release_run": signed_ctrl["controller_run"],
            "controller_contract_sha256": signed_ctrl["contract_sha256"],
            "controller_images": signed_ctrl["controller_images"],
        })

    cluster_name = "cloudforge-9img-it"
    ctx = f"kind-{cluster_name}"
    cluster_started = False
    gate = None
    rollouts_accounting = []
    try:
        runner([str(kind_bin), "create", "cluster", "--name", cluster_name, "--image", node["image"], "--wait", "180s"], check=True, timeout=400)
        cluster_started = True
        acq_lock = json.loads((repo_root / "ci/integration-acquisition.json").read_text(encoding="utf-8"))
        rollouts_rec = next(s for s in acq_lock["schemas"]["sources"] if s["name"] == "rollouts-rollout")
        acq_mod = runpy.run_path(str(repo_root / "scripts/ci/acquire-integration-inputs.py"))
        with tempfile.TemporaryDirectory(prefix="cf-rollout-crd-") as crd_td:
            crd_path = Path(crd_td) / "rollout-crd.yaml"
            acq_mod["fetch"](rollouts_rec, crd_path)
            if hashlib.sha256(crd_path.read_bytes()).hexdigest() != rollouts_rec["sha256"]:
                raise ValueError("Rollouts CRD SHA256 mismatch")
            runner(["kubectl", "--context", ctx, "apply", "--server-side", "-f", str(crd_path)], check=True, timeout=60)
        runner(["kubectl", "--context", ctx, "wait", "--for=condition=Established", "crd/rollouts.argoproj.io", "--timeout=60s"], check=True, timeout=70)

        image_ids = dict(release_info.get("image_ids") or {})
        local_images = {}
        for svc, ref in sorted(release_info["images"].items()):
            inspected_id = runner(["docker", "image", "inspect", ref, "--format", "{{.Id}}"], check=True, capture_output=True, text=True).stdout.strip()
            if svc in image_ids and inspected_id != image_ids[svc]:
                raise ValueError(f"Local image ID mismatch before Kind load for {svc}: {inspected_id} != {image_ids[svc]}")
            image_ids.setdefault(svc, inspected_id)
            local_ref = f"ghcr.io/sufiyannadeem/cloudforge-ai/{svc}:m1-{ref.split('@sha256:')[1][:12]}"
            runner(["docker", "tag", ref, local_ref], check=True, capture_output=True, text=True, timeout=30)
            local_images[svc] = local_ref
            runner([str(kind_bin), "load", "docker-image", "--name", cluster_name, local_ref], check=True, timeout=300)

        import time
        import yaml
        gate = acc_mod["LiveGate"](ctx)
        node_name = json.loads(gate.kubectl(["get", "nodes", "-o", "json"]).stdout)["items"][0]["metadata"]["name"]
        accounting_deadline = time.monotonic() + 180.0
        rollouts_mod["wait_registered"](
            gate,
            lambda args, timeout=5: runner(args, capture_output=True, text=True, check=True, timeout=timeout),
            node_name,
            accounting_deadline,
            rollouts_accounting.append,
        )

        configs = []
        for pid in ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"):
            cfg = json.loads((repo_root / "tests/fixtures/tenant-isolation-inputs.json").read_text(encoding="utf-8"))
            cfg.pop("purpose", None)
            cfg["project_id"] = pid
            cfg["probe_image"] = release_info["images"]["project-service"]
            cfg["environment"] = "integration"
            cfg["additional_peak_pods"] = 4
            configs.append(cfg)
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump_all(tenant_mod["render"](cfg)), text=True, check=True, timeout=60)

        probe_owner = secrets.token_hex(6)
        for cfg in configs:
            gate.admission_ready(cfg)
            cel_safety_mod["verify_native_namespace_regressions"](gate, gate.read("namespace", "cf-" + cfg["project_id"]))
            cel_equiv_mod["verify_native_omissions"](gate, cfg)
            rollout_template = next(item for case_name, item, _allowed in acc_mod["cases"](cfg) if case_name == "rollout-positive")
            rollouts_mod["enforcement"](gate, rollout_template, probe_owner, accounting_deadline, rollouts_accounting.append)

        for pid in ("11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"):
            ns_wait = "cf-" + pid
            while True:
                rq = gate.read("resourcequota", "tenant-budget", ns_wait)
                if rq.get("status", {}).get("hard") == rq.get("spec", {}).get("hard") and "count/rollouts.argoproj.io" in rq.get("status", {}).get("used", {}):
                    break
                if time.monotonic() >= accounting_deadline:
                    raise ValueError(f"Timed out waiting for ResourceQuota status sync in {ns_wait}: status={rq.get('status')}")
                time.sleep(min(2.0, max(0.0, accounting_deadline - time.monotonic())))
        for case_name, item, allowed in acc_mod["cases"](configs[0]):
            gate.named_fixture(case_name, item, allowed)
        ns1, ns2 = "cf-" + configs[0]["project_id"], "cf-" + configs[1]["project_id"]
        acc_mod["require_headroom"](configs[0], gate.read("resourcequota", "tenant-budget", ns1))
        for doc in tenant_mod["render"](configs[0]):
            if doc["kind"] == "NetworkPolicy":
                if gate.read("networkpolicy", doc["metadata"]["name"], ns1).get("spec") != doc["spec"]:
                    raise ValueError(f"NetworkPolicy drift for {doc['metadata']['name']}")
        tenant_principal = f"system:serviceaccount:{ns1}:cloudforge-tenant"
        for verb, resource in (("get", "secrets"), ("list", "namespaces"), ("patch", "networkpolicies")):
            gate.denied_permission(tenant_principal, verb, resource, ns1)
        gate.denied_permission(tenant_principal, "get", "pods", ns2)

        # Verify all 9 immutable M1 image IDs are loaded on the Kind node under their verified tags (zero rebuilds)
        loaded_images = runner(["docker", "exec", node_name, "crictl", "images", "--digests", "-o", "json"], capture_output=True, text=True, check=True, timeout=60).stdout
        loaded_by_tag = {
            tag: img.get("id")
            for img in json.loads(loaded_images).get("images", [])
            for tag in (img.get("repoTags") or [])
        }
        missing_digests = [
            f"{svc}:{local_ref}"
            for svc, local_ref in sorted(local_images.items())
            if loaded_by_tag.get(local_ref) != image_ids[svc]
        ]
        if missing_digests:
            raise ValueError(f"Immutable release images/IDs missing from Kind node: {missing_digests}")

        verify_tenant_network(gate, configs, local_images["finops-service"], acc_mod["pod"])

        # Deploy TLS Postgres + 9-image stack inside namespace cloudforge and run live E2E checks
        selected = release_info["selected"]
        selected_local = {
            svc: local_images["aiops-rag" if svc == "aiops-service" else svc]
            for svc in selected["images"]
        }
        inference_local = local_images["inference-worker"]
        images = local_images
        gate.kubectl(["create", "namespace", "cloudforge"])
        with tempfile.TemporaryDirectory(prefix="cf-kind-tls-") as td:
            tls = _generate_in_cluster_tls_bundle(Path(td))
            fe_secret = secrets.token_hex(32)
            ai_dep_secret = secrets.token_hex(32)
            inf_secret = secrets.token_hex(32)
            pg_admin_pw = secrets.token_hex(16)
            mock_k8s_token = secrets.token_hex(16)
            roles = ["cf_migrator", "cf_project", "cf_infrastructure", "cf_deployment", "cf_aiops", "cf_finops_project", "cf_finops_audit", "cf_drift"]
            role_pws = {r: secrets.token_hex(16) for r in roles}

            sec_manifests = [
                {"apiVersion": "v1", "kind": "Secret", "metadata": {"name": "cf-tls", "namespace": "cloudforge"}, "stringData": {
                    "ca.crt": tls["ca_crt"], "pg.crt": tls["cf-postgres_crt"], "pg.key": tls["cf-postgres_key"],
                    "k8s.crt": tls["cf-k8s-mock_crt"], "k8s.key": tls["cf-k8s-mock_key"],
                    "inf.crt": tls["inference-worker_crt"], "inf.key": tls["inference-worker_key"],
                    "inf-hmac": inf_secret,
                }},
                {"apiVersion": "v1", "kind": "ConfigMap", "metadata": {"name": "cf-k8s-mock-cfg", "namespace": "cloudforge"}, "data": {
                    "kubeconfig.yaml": json.dumps({
                        "apiVersion": "v1", "kind": "Config",
                        "clusters": [{"name": "mock", "cluster": {"server": "https://cf-k8s-mock.cloudforge.svc:8443", "certificate-authority": "/tls/ca.crt"}}],
                        "contexts": [{"name": "mock", "context": {"cluster": "mock", "user": "mock"}}],
                        "current-context": "mock", "users": [{"name": "mock", "user": {"token": mock_k8s_token}}],
                    }),
                    "server.py": "import http.server,json,ssl\nclass H(http.server.BaseHTTPRequestHandler):\n def do_GET(s): s.send_response(200); s.send_header('Content-Type','application/json'); s.end_headers(); s.wfile.write(b'{\"kind\":\"Status\",\"status\":\"Success\"}')\n def do_POST(s): s.do_GET()\n def log_message(s,*a): pass\nsrv=http.server.ThreadingHTTPServer(('0.0.0.0',8443),H); ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain('/tls/k8s.crt','/tls/k8s.key'); srv.socket=ctx.wrap_socket(srv.socket,server_side=True); srv.serve_forever()\n",
                }},
            ]
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump_all(sec_manifests), text=True, check=True, timeout=30)

            pg_pod = [
                {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "cf-postgres", "namespace": "cloudforge", "labels": {"app": "cf-postgres"}}, "spec": {
                    "automountServiceAccountToken": False,
                    "securityContext": {"fsGroup": 70},
                    "containers": [{
                        "name": "postgres", "image": images["postgres"], "imagePullPolicy": "Never", "ports": [{"containerPort": 5432}],
                        "env": [{"name": "POSTGRES_DB", "value": "cloudforge"}, {"name": "POSTGRES_USER", "value": "postgres"}, {"name": "POSTGRES_PASSWORD", "value": pg_admin_pw}],
                        "args": ["-c", "ssl=on", "-c", "ssl_cert_file=/pg-tls/pg.crt", "-c", "ssl_key_file=/pg-tls/pg.key", "-c", "ssl_ca_file=/pg-tls/ca.crt", "-c", "password_encryption=scram-sha-256"],
                        "volumeMounts": [{"name": "tls", "mountPath": "/pg-tls", "readOnly": True}],
                        "readinessProbe": {"exec": {"command": ["pg_isready", "-h", "127.0.0.1", "-U", "postgres", "-d", "cloudforge"]}, "initialDelaySeconds": 2, "periodSeconds": 1, "failureThreshold": 30},
                    }],
                    "volumes": [{"name": "tls", "secret": {"secretName": "cf-tls", "defaultMode": 0o440, "items": [{"key": "ca.crt", "path": "ca.crt"}, {"key": "pg.crt", "path": "pg.crt"}, {"key": "pg.key", "path": "pg.key"}]}}],
                }},
                {"apiVersion": "v1", "kind": "Service", "metadata": {"name": "cf-postgres", "namespace": "cloudforge"}, "spec": {"selector": {"app": "cf-postgres"}, "ports": [{"port": 5432, "targetPort": 5432}]}},
                {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "cf-k8s-mock", "namespace": "cloudforge", "labels": {"app": "cf-k8s-mock"}}, "spec": {
                    "automountServiceAccountToken": False,
                    "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001, "seccompProfile": {"type": "RuntimeDefault"}},
                    "containers": [{"name": "mock", "image": images["finops-service"], "imagePullPolicy": "Never", "command": ["python3", "/cfg/server.py"], "ports": [{"containerPort": 8443}], "volumeMounts": [{"name": "cfg", "mountPath": "/cfg", "readOnly": True}, {"name": "tls", "mountPath": "/tls", "readOnly": True}], "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}}],
                    "volumes": [{"name": "cfg", "configMap": {"name": "cf-k8s-mock-cfg"}}, {"name": "tls", "secret": {"secretName": "cf-tls"}}],
                }},
                {"apiVersion": "v1", "kind": "Service", "metadata": {"name": "cf-k8s-mock", "namespace": "cloudforge"}, "spec": {"selector": {"app": "cf-k8s-mock"}, "ports": [{"port": 8443, "targetPort": 8443}]}},
            ]
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump_all(pg_pod), text=True, check=True, timeout=60)
            gate.kubectl(["wait", "--for=condition=Ready", "pod/cf-postgres", "pod/cf-k8s-mock", "-n", "cloudforge", "--timeout=120s"], timeout=130)
            runner(["kubectl", "--context", ctx, "exec", "-i", "-n", "cloudforge", "cf-postgres", "--", "psql", "-U", "postgres", "-d", "cloudforge", "-v", "ON_ERROR_STOP=1"], input=(repo_root / "deploy/postgres/001_principals.sql").read_text(encoding="utf-8") + "\n" + "\n".join(f"ALTER ROLE {r} WITH PASSWORD '{pw}';" for r, pw in role_pws.items()) + "\nREVOKE TEMPORARY ON DATABASE cloudforge FROM PUBLIC;\nGRANT TEMPORARY ON DATABASE cloudforge TO cf_migrator;\n", text=True, check=True, timeout=60)
            gate.kubectl(["exec", "-n", "cloudforge", "cf-postgres", "--", "sh", "-c", "printf 'local all all trust\\nhostssl all all 0.0.0.0/0 scram-sha-256\\nhostssl all all ::/0 scram-sha-256\\n' > \"$PGDATA/pg_hba.conf\" && psql -U postgres -d cloudforge -c 'SELECT pg_reload_conf();'"])

            def dsn(role):
                return f"postgres://{role}:{role_pws[role]}@cf-postgres.cloudforge.svc:5432/cloudforge?sslmode=verify-full&sslrootcert=/tls/ca.crt"

            tls_vol = [{"name": "tls", "secret": {"secretName": "cf-tls"}}]
            tls_vm = [{"name": "tls", "mountPath": "/tls", "readOnly": True}]
            for idx, m_img in enumerate((images["project-service"], images["infrastructure-service"], images["deployment-service"])):
                mp = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": f"mig-{idx}", "namespace": "cloudforge"}, "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "containers": [{"name": "mig", "image": m_img, "imagePullPolicy": "Never", "args": ["migrate"], "env": [{"name": "APP_ENV", "value": "production"}, {"name": "DATABASE_AUTH_MODE", "value": "password"}, {"name": "TERRAFORM_READ_ONLY", "value": "true"}, {"name": "DATABASE_URL", "value": dsn("cf_migrator")}], "volumeMounts": tls_vm}], "volumes": tls_vol}}
                runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump(mp), text=True, check=True, timeout=30)
                _wait_pod_succeeded(runner, ctx, f"mig-{idx}", timeout_s=90)
            ai_mig = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "mig-aiops", "namespace": "cloudforge"}, "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "containers": [{"name": "mig", "image": images["aiops-service"], "imagePullPolicy": "Never", "command": ["python3", "-m", "app.database"], "env": [{"name": "APP_ENV", "value": "production"}, {"name": "DATABASE_AUTH_MODE", "value": "password"}, {"name": "DATABASE_URL", "value": dsn("cf_migrator")}], "volumeMounts": tls_vm}], "volumes": tls_vol}}
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump(ai_mig), text=True, check=True, timeout=30)
            _wait_pod_succeeded(runner, ctx, "mig-aiops", timeout_s=90)
            for sql_file in sorted((repo_root / "services/aiops-service/migrations").glob("*.sql")):
                runner(["kubectl", "--context", ctx, "exec", "-i", "-n", "cloudforge", "cf-postgres", "--", "psql", "-U", "cf_migrator", "-d", "cloudforge", "-v", "ON_ERROR_STOP=1"], input=sql_file.read_text(encoding="utf-8"), text=True, check=True, timeout=60)
            bootstrap = json.loads((repo_root / "deploy/postgres/bootstrap-manifest.json").read_text(encoding="utf-8"))
            for grant_sql in bootstrap["portable"]:
                runner(["kubectl", "--context", ctx, "exec", "-i", "-n", "cloudforge", "cf-postgres", "--", "psql", "-U", "postgres", "-d", "cloudforge", "-v", "ON_ERROR_STOP=1"], input=(repo_root / "deploy/postgres" / grant_sql).read_text(encoding="utf-8"), text=True, check=True, timeout=60)
            runner(["kubectl", "--context", ctx, "exec", "-i", "-n", "cloudforge", "cf-postgres", "--", "psql", "-U", "cf_migrator", "-d", "cloudforge", "-v", "ON_ERROR_STOP=1"], input="INSERT INTO auth_users (username,password_hash,password_salt,role,active) VALUES ('kind-op',decode(repeat('00',32),'hex'),decode(repeat('11',32),'hex'),'platform-engineer',true) ON CONFLICT (username) DO NOTHING; INSERT INTO projects (id,name,description,repository_url,default_branch,status,created_by) VALUES ('11111111-1111-4111-8111-111111111111','cf-kind-e2e','Kind E2E project','https://example.invalid/repo','main','active','kind-op') ON CONFLICT DO NOTHING;", text=True, check=True, timeout=30)

            scratch_dir = "/var/run/cloudforge-scratch"
            tf_workspace = "/var/lib/cloudforge/terraform"
            scratch_vm = [{"name": "scratch", "mountPath": scratch_dir}]
            scratch_vol = [{"name": "scratch", "emptyDir": {"medium": "Memory", "sizeLimit": "64Mi"}}]
            tf_vm = [{"name": "tf-work", "mountPath": tf_workspace}]
            tf_vol = [{"name": "tf-work", "emptyDir": {"medium": "Memory", "sizeLimit": "64Mi"}}]
            common_env = [{"name": "APP_ENV", "value": "production"}, {"name": "DATABASE_AUTH_MODE", "value": "password"}, {"name": "AWS_EC2_METADATA_DISABLED", "value": "true"}, {"name": "CLOUDFORGE_FRONTEND_KEY", "value": fe_secret}, {"name": "TMPDIR", "value": scratch_dir}]
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="project-service", image=selected_local["project-service"], port=8080, env=common_env + [{"name": "SERVER_PORT", "value": "8080"}, {"name": "DATABASE_URL", "value": dsn("cf_project")}], volume_mounts=tls_vm, volumes=tls_vol)
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="infrastructure-service", image=selected_local["infrastructure-service"], port=8081, env=common_env + [{"name": "SERVER_PORT", "value": "8081"}, {"name": "DATABASE_URL", "value": dsn("cf_infrastructure")}, {"name": "TERRAFORM_READ_ONLY", "value": "true"}, {"name": "TERRAFORM_WORKSPACE_ROOT", "value": tf_workspace}], volume_mounts=tls_vm + scratch_vm + tf_vm, volumes=tls_vol + scratch_vol + tf_vol)
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="deployment-service", image=selected_local["deployment-service"], port=8082, env=common_env + [{"name": "SERVER_PORT", "value": "8082"}, {"name": "DATABASE_URL", "value": dsn("cf_deployment")}, {"name": "CLOUDFORGE_AIOPS_DEPLOYMENT_KEY", "value": ai_dep_secret}, {"name": "DEPLOYMENT_EXECUTOR", "value": "kubernetes"}, {"name": "KUBECONFIG", "value": "/k8s/kubeconfig.yaml"}], volume_mounts=tls_vm + [{"name": "k8s", "mountPath": "/k8s", "readOnly": True}] + scratch_vm, volumes=tls_vol + [{"name": "k8s", "configMap": {"name": "cf-k8s-mock-cfg"}}] + scratch_vol)
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="finops-service", image=selected_local["finops-service"], port=8091, env=common_env + [{"name": "FINOPS_PROJECT_DATABASE_URL", "value": dsn("cf_finops_project")}, {"name": "FINOPS_AUDIT_DATABASE_URL", "value": dsn("cf_finops_audit")}, {"name": "CLOUDFORGE_AWS_BILLING_ENABLED", "value": "false"}], volume_mounts=tls_vm + scratch_vm, volumes=tls_vol + scratch_vol)
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="aiops-service", image=selected_local["aiops-service"], port=8090, env=common_env + [{"name": "DATABASE_URL", "value": dsn("cf_aiops")}, {"name": "AI_PROVIDER", "value": "disabled"}, {"name": "CLOUDFORGE_AIOPS_DEPLOYMENT_KEY", "value": ai_dep_secret}], volume_mounts=tls_vm + scratch_vm, volumes=tls_vol + scratch_vol)
            _apply_and_wait_service_deployment(runner, gate, ctx, yaml, name="inference-worker", image=inference_local, port=8443, env=[{"name": "APP_ENV", "value": "production"}, {"name": "AI_WORKLOAD", "value": "inference"}, {"name": "AI_PROVIDER", "value": "disabled"}, {"name": "AI_INTERNAL_KEY_FILE", "value": "/tls/inf-hmac"}], volume_mounts=[{"name": "tls", "mountPath": "/tls", "readOnly": True}, {"name": "inf-tls", "mountPath": "/var/run/inference-tls", "readOnly": True}], volumes=[{"name": "tls", "secret": {"secretName": "cf-tls"}}, {"name": "inf-tls", "secret": {"secretName": "cf-tls", "items": [{"key": "inf.crt", "path": "tls.crt"}, {"key": "inf.key", "path": "tls.key"}]}}])

            # Execute real E2E driver inside cluster covering all 4 functional capabilities + Postgres TLS + negative controls
            driver_code = (
                "import base64,hashlib,hmac,json,os,secrets,ssl,time,urllib.error,urllib.request,psycopg\n"
                "def hdr(secret, iss, aud, m, p, body=b''):\n"
                " n=int(time.time()); c={'iss':iss,'aud':aud,'sub':'kind-op','role':'platform-engineer','method':m,'target':p,'iat':n,'exp':n+25,'nonce':secrets.token_hex(16)}\n"
                " if body: c['body']=hashlib.sha256(body).hexdigest()\n"
                " pl=base64.urlsafe_b64encode(json.dumps(c,separators=(',',':')).encode()).rstrip(b'='); return pl.decode()+'.'+hmac.new(secret.encode(),pl,hashlib.sha256).hexdigest()\n"
                "def call(u,h,m='GET',b=b'',ca=None):\n"
                " req=urllib.request.Request(u,data=b or None,headers={'X-CloudForge-Identity':h,**({'Content-Type':'application/json'} if b else {})},method=m)\n"
                " try:\n"
                "  with urllib.request.urlopen(req,timeout=10,context=ssl.create_default_context(cafile=ca) if ca else None) as r: return r.status,r.read().decode()\n"
                " except urllib.error.HTTPError as e: return e.code,e.read().decode()\n"
                "try:\n psycopg.connect(os.environ['NON_TLS_DSN'],connect_timeout=3); raise AssertionError('non-TLS accepted')\n"
                "except psycopg.Error: pass\n"
                "with psycopg.connect(os.environ['PROJ_DSN'],connect_timeout=3) as conn:\n"
                " assert conn.execute('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()').fetchone()[0] is True\n"
                " try:\n  conn.execute('CREATE TABLE bad_ddl(x int)'); raise AssertionError('runtime DDL allowed')\n"
                " except psycopg.Error: conn.rollback()\n"
                "fe=os.environ['FE_KEY']; inf=os.environ['INF_KEY']\n"
                "r=call('http://project-service:8080/projects',hdr(fe,'frontend','project','GET','/projects')); assert r[0]==200, f'project {r}'\n"
                "r=call('http://deployment-service:8082/api/v1/deployments',hdr(fe,'frontend','deployment','GET','/api/v1/deployments')); assert r[0]==200, f'deployment {r}'\n"
                "r=call('http://deployment-service:8082/api/v1/deployments','bad.sig'); assert r[0]==401, f'deployment-bad {r}'\n"
                "fin_b=json.dumps({'changes':[{'resource_type':'aws_instance','resource_id':'r1','action':'create','region':'eu-west-1','current_quantity':0,'proposed_quantity':1,'pricing':{'unit_monthly_usd':12.5,'source':'synthetic','evidence_available':True,'confidence':'medium','assumptions':['s']}}]}).encode()\n"
                "st,fin_out=call('http://finops-service:8091/api/v1/terraform/cost-estimate',hdr(fe,'frontend','finops','POST','/api/v1/terraform/cost-estimate'),'POST',fin_b)\n"
                "assert st==200 and '12.5' in fin_out, f'finops {st} {fin_out}'\n"
                "r=call('http://infrastructure-service:8081/api/v1/resources',hdr(fe,'frontend','infrastructure','GET','/api/v1/resources')); assert r[0]==200, f'infra {r}'\n"
                "r=call('http://infrastructure-service:8081/api/v1/resources/11111111-1111-4111-8111-111111111111/plan',hdr(fe,'frontend','infrastructure','POST','/api/v1/resources/11111111-1111-4111-8111-111111111111/plan'),'POST'); assert r[0]==503, f'infra-plan {r}'\n"
                "r=call('http://aiops-service:8090/api/v1/incidents',hdr(fe,'frontend','aiops','GET','/api/v1/incidents')); assert r[0]==200, f'aiops {r}'\n"
                "inf_b=b'{\"evidence\":[{\"signal\":\"latency\",\"state\":\"degraded\"}]}'\n"
                "ist,iout=call('https://inference-worker:8443/v1/infer',hdr(inf,'aiops','inference','POST','/v1/infer',inf_b),'POST',inf_b,'/tls/ca.crt')\n"
                "assert ist==200 and 'blocked' in iout, f'infer {ist} {iout}'\n"
                "r=call('https://inference-worker:8443/v1/infer',hdr(inf,'aiops','inference','POST','/v1/infer',b'{}'),'POST',inf_b,'/tls/ca.crt'); assert r[0]==401, f'infer-bad {r}'\n"
                "print('E2E_OK')\n"
            )
            e2e_pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "e2e-driver", "namespace": "cloudforge"}, "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "containers": [{"name": "drv", "image": images["finops-service"], "imagePullPolicy": "Never", "env": [{"name": "FE_KEY", "value": fe_secret}, {"name": "INF_KEY", "value": inf_secret}, {"name": "PROJ_DSN", "value": dsn("cf_project")}, {"name": "NON_TLS_DSN", "value": f"postgres://cf_project:{role_pws['cf_project']}@cf-postgres.cloudforge.svc:5432/cloudforge?sslmode=disable"}], "command": ["python3", "-c", driver_code], "volumeMounts": tls_vm}], "volumes": tls_vol}}
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump(e2e_pod), text=True, check=True, timeout=30)
            _wait_pod_succeeded(runner, ctx, "e2e-driver", timeout_s=120)
            rag_pod = {"apiVersion": "v1", "kind": "Pod", "metadata": {"name": "cap-aiops-rag", "namespace": "cloudforge"}, "spec": {"restartPolicy": "Never", "automountServiceAccountToken": False, "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001, "seccompProfile": {"type": "RuntimeDefault"}}, "containers": [{"name": "rag", "image": images["aiops-rag"], "imagePullPolicy": "Never", "command": ["python", "-c", "from app.semantic_startup import configure; configure()"], "securityContext": {"allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True, "capabilities": {"drop": ["ALL"]}}}]}}
            runner(["kubectl", "--context", ctx, "apply", "-f", "-"], input=yaml.safe_dump(rag_pod), text=True, check=True, timeout=30)
            _wait_pod_succeeded(runner, ctx, "cap-aiops-rag", timeout_s=90)

        capability_checks = {
            "ai_kubernetes_agent": True,
            "finops_cost_detective": True,
            "internal_devops_platform": True,
            "terraform_drift_detection": True,
            "postgres_tls_and_rbac": True,
            "negative_security_controls": True,
        }
        cel_cases = sum(
            1
            for d in gate.diagnostics
            if d.get("phase") in {"namespace-cel-regression", "cel-omission-regression"} and d.get("status") == "PASS"
        )
        tenant_checks = {
            "status": "PASS",
            "admission_cases": len(acc_mod["cases"](configs[0])),
            "cel_regression_cases": cel_cases,
            "namespaces": [ns1, ns2],
            "network_policies_verified": True,
            "network_traffic_verified": True,
            "rollouts_quota_verified": True,
            "cel_regressions_verified": cel_cases == 102,
        }
        summary = build_acceptance_summary(
            release_info=release_info,
            controller_info=controller_info,
            argocd_k8s_result=argo_res,
            tenant_checks=tenant_checks,
            capability_checks=capability_checks,
            gitops_evidence=gitops_ev,
        )
    except Exception:
        _write_confined_text(output_path, json.dumps({
            "status": "FAIL", "revision": release_info.get("head_sha"),
            "tenant_diagnostics": gate.diagnostics if gate is not None else [],
            "rollouts_accounting": rollouts_accounting,
        }, indent=2, sort_keys=True)+"\n", repo_root=repo_root)
        raise
    finally:
        if cluster_started:
            runner([str(kind_bin), "delete", "cluster", "--name", cluster_name], check=False, timeout=120)

    _write_confined_text(output_path, json.dumps(summary, indent=2, sort_keys=True) + "\n", repo_root=repo_root)
    return summary


def verify_tenant_network(gate, configs, image, pod_factory):
    """Real signed-image sockets; no verdict from policy YAML or exec failures."""
    probes=[]
    for cfg in configs:
        peers=[]
        for suffix in ['source','target']:
            item=pod_factory(cfg['project_id'],image)
            item['metadata']['name']='tenant-network-'+suffix
            container=item['spec']['containers'][0]
            container.update(imagePullPolicy='Never',command=['python3','-c',
                'import socketserver; socketserver.TCPServer.allow_reuse_address=True; '
                'socketserver.TCPServer(("0.0.0.0",8080),socketserver.BaseRequestHandler).serve_forever()'],
                readinessProbe={'tcpSocket':{'port':8080},'periodSeconds':1,'failureThreshold':60})
            namespace=item['metadata']['namespace'];name=item['metadata']['name']
            gate.kubectl(['create','-f','-'],item)
            gate.kubectl(['wait','--for=condition=Ready','pod/'+name,'-n',namespace,'--timeout=90s'],timeout=100)
            live=gate.read('pod',name,namespace)
            address=live.get('status',{}).get('podIP')
            if not address:raise ValueError('Network probe has no Pod IP')
            peers.append({'namespace':namespace,'pod':name,'address':address})
        probes.append(peers)
    # Positive reachability on each side brackets both cross-tenant denials.
    for i in [0,1]:
        source,local=probes[i];witness,target=probes[1-i]
        gate.diagnostics.append({'phase':'network-traffic','source':source['namespace'],
                                 'target':target['namespace'],'status':'STARTED'})
        gate.tcp(source,local['address'],8080,True)
        gate.denied_path(source,witness,target['address'],8080)
        gate.tcp(source,local['address'],8080,True)
    gate.diagnostics.append({'phase':'network-traffic','status':'PASS',
                             'same_tenant_allowed':2,'cross_tenant_denied':2})


def build_acceptance_summary(
    *,
    release_info: dict,
    controller_info: dict,
    argocd_k8s_result: dict,
    tenant_checks: dict,
    capability_checks: dict,
    gitops_evidence: dict | None = None,
) -> dict:
    gitops_ev = gitops_evidence if gitops_evidence is not None else _validate_argocd_k8s_evidence(argocd_k8s_result)
    if (
        tenant_checks.get("status") != "PASS"
        or tenant_checks.get("network_traffic_verified") is not True
        or tenant_checks.get("rollouts_quota_verified") is not True
        or tenant_checks.get("cel_regressions_verified") is not True
    ):
        raise ValueError("Tenant isolation / RBAC / NetworkPolicy acceptance did not pass")
    required_caps = {
        "ai_kubernetes_agent",
        "finops_cost_detective",
        "internal_devops_platform",
        "terraform_drift_detection",
        "postgres_tls_and_rbac",
        "negative_security_controls",
    }
    if set(capability_checks) != required_caps or not all(v is True for v in capability_checks.values()):
        raise ValueError(f"Incomplete or failed 4-capability E2E checks: {capability_checks}")
    summary = {
        "schema": "cloudforge.hosted_k8s_acceptance_receipt.v1",
        "status": "PASS",
        "release_revision": release_info["release_revision"],
        "head_sha": release_info["head_sha"],
        "release_run": release_info["release_run"],
        "contract_sha256": release_info["contract_sha256"],
        "kind_node_image": controller_info["kind_node_image"],
        "kind_node_version": controller_info["kind_node_version"],
        "argocd_k8s_status": argocd_k8s_result["status"],
        "gitops_and_mtls": gitops_ev,
        "tenant_checks": tenant_checks,
        "capability_checks": capability_checks,
    }
    for extra in ("controller_release_run", "controller_contract_sha256", "controller_images"):
        if extra in controller_info:
            summary[extra] = controller_info[extra]
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-env")
    p_rel = sub.add_parser("verify-release")
    p_rel.add_argument("--contract", type=Path, required=True)
    p_rel.add_argument("--bundle", type=Path, required=True)
    p_rel.add_argument("--release-revision", default=DEFAULT_RELEASE_REVISION)
    p_rel.add_argument("--release-run-id", default=DEFAULT_RELEASE_RUN_ID)
    p_rel.add_argument("--release-run-attempt", default=DEFAULT_RELEASE_RUN_ATTEMPT)
    p_rel.add_argument("--contract-sha256", default=DEFAULT_RELEASE_CONTRACT_SHA256)
    p_rel.add_argument("--profile", choices=("portfolio", "enterprise"), default="portfolio")
    p_rel.add_argument("--head-sha", default=os.environ.get("GITHUB_SHA", ""))
    p_rel.add_argument("--output", type=Path, required=True)
    p_ctrl = sub.add_parser("verify-controller-release")
    p_ctrl.add_argument("--contract", type=Path, required=True)
    p_ctrl.add_argument("--bundle", type=Path, required=True)
    p_ctrl.add_argument("--controller-revision", required=True)
    p_ctrl.add_argument("--controller-run-id", required=True)
    p_ctrl.add_argument("--controller-run-attempt", required=True)
    p_ctrl.add_argument("--contract-sha256", required=True)
    p_ctrl.add_argument("--profile", choices=("portfolio", "enterprise"), default="portfolio")
    p_ctrl.add_argument("--head-sha", default=os.environ.get("GITHUB_SHA", ""))
    p_ctrl.add_argument("--output", type=Path, required=True)
    sub.add_parser("verify-controllers")
    p_acc = sub.add_parser("run-acceptance")
    p_acc.add_argument("--release-info", type=Path, required=True)
    p_acc.add_argument("--argocd-k8s", type=Path, required=True)
    p_acc.add_argument("--kind-bin", type=Path, required=True)
    p_acc.add_argument("--controller-info", type=Path)
    p_acc.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    if args.cmd == "check-env":
        print(json.dumps(verify_zero_cash_and_environment(), sort_keys=True))
    elif args.cmd == "verify-release":
        res = verify_reused_application_release(
            contract_path=args.contract,
            bundle_path=args.bundle,
            release_revision=args.release_revision,
            release_run_id=args.release_run_id,
            release_run_attempt=args.release_run_attempt,
            contract_sha256=args.contract_sha256,
            profile=args.profile,
            head_sha=args.head_sha,
        )
        _write_confined_text(args.output, json.dumps(res, indent=2, sort_keys=True) + "\n")
        print(json.dumps({"status": res["status"], "release_run": res["release_run"], "image_count": len(res["images"])}, sort_keys=True))
    elif args.cmd == "verify-controller-release":
        res = verify_published_controllers(
            contract_path=args.contract,
            bundle_path=args.bundle,
            controller_revision=args.controller_revision,
            controller_run_id=args.controller_run_id,
            controller_run_attempt=args.controller_run_attempt,
            contract_sha256=args.contract_sha256,
            profile=args.profile,
            head_sha=args.head_sha,
        )
        _write_confined_text(args.output, json.dumps(res, indent=2, sort_keys=True) + "\n")
        print(json.dumps({"status": res["status"], "controller_run": res["controller_run"], "controller_images": res["controller_images"]}, sort_keys=True))
    elif args.cmd == "verify-controllers":
        print(json.dumps(verify_controller_prerequisites(), sort_keys=True))
    elif args.cmd == "run-acceptance":
        res = run_kind_nine_image_acceptance(
            release_info_path=args.release_info,
            argocd_k8s_path=args.argocd_k8s,
            kind_bin=args.kind_bin,
            output_path=args.output,
            controller_info_path=args.controller_info,
        )
        print(json.dumps({"status": res["status"], "release_run": res["release_run"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR ({type(exc).__name__}): {exc}", file=sys.stderr)
        raise SystemExit(1)
