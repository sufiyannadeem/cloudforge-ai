#!/usr/bin/env python3
"""Fail-closed Kind >=1.35.11 node materials verifier, acquirer, and lock/predicate generator."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
WORKSPACE = runpy.run_path(str(ROOT / "scripts/review_workspace.py"))
MAX_CONFINED_BYTES = WORKSPACE["MAX_JSON_BYTES"]
DEFAULT_MATERIALS_LOCK = ROOT / "deploy/release/argocd/kind-node-materials.lock.json"
EXPECTED_K8S_COMMIT = "42b327bab2956b1f7dc113805ac73065e6a7866e"
EXPECTED_KIND_COMMIT = "407a9675e6d9af1200b5f57f9ca52ec6cdacce74"
MIN_K8S = (1, 35, 11)
NODE_PREDICATE = "https://github.com/sufiyannadeem/cloudforge-ai/attestations/kind-node/v1"
EXPECTED_OWNER = "sufiyannadeem"
EXPECTED_REPO = "sufiyannadeem/cloudforge-ai"


def _extra_roots() -> tuple[Path, ...]:
    roots = [ROOT.resolve()]
    rt = os.environ.get("RUNNER_TEMP", "").strip()
    if rt:
        roots.append(Path(rt).resolve())
    return tuple(roots)


def _read_confined_bytes(path: Path) -> bytes:
    with WORKSPACE["open_review_file"](path, extra_roots=_extra_roots()) as stream:
        data = stream.read(MAX_CONFINED_BYTES + 1)
    if len(data) > MAX_CONFINED_BYTES:
        raise ValueError(f"Input file exceeds {MAX_CONFINED_BYTES} byte limit")
    return data


def _write_confined_text(path: Path, content: str, *, overwrite: bool = False) -> None:
    flags = os.O_WRONLY | os.O_CREAT | (os.O_TRUNC if overwrite else os.O_EXCL)
    fd = WORKSPACE["open_review_descriptor"](path, flags, extra_roots=_extra_roots())
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)

REQUIRED_ARTIFACTS = (
    "kind",
    "kubectl",
    "kubelet",
    "kube_apiserver",
    "kube_controller_manager",
    "kube_scheduler",
    "kube_proxy",
    "kubeadm",
    "containerd",
    "runc",
    "crictl",
    "cni_plugins",
    "kind_source",
    "kubernetes_source",
)
REQUIRED_IMAGES = ("node_base", "etcd", "pause", "coredns")


def parse_k8s_version(version: str) -> tuple[int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(version or ""))
    if not m:
        raise ValueError(f"Invalid Kubernetes version: {version!r}")
    parsed = tuple(int(part) for part in m.groups())
    if parsed[:2] != MIN_K8S[:2] or parsed < MIN_K8S:
        raise ValueError(f"Kubernetes version {version} is below minimum {MIN_K8S}")
    return parsed


PINNED_SOURCE_ARCHIVES = {
    f"https://github.com/kubernetes-sigs/kind/archive/{EXPECTED_KIND_COMMIT}.tar.gz": (
        f"https://codeload.github.com/kubernetes-sigs/kind/tar.gz/{EXPECTED_KIND_COMMIT}"
    ),
    f"https://github.com/kubernetes/kubernetes/archive/{EXPECTED_K8S_COMMIT}.tar.gz": (
        f"https://codeload.github.com/kubernetes/kubernetes/tar.gz/{EXPECTED_K8S_COMMIT}"
    ),
}


PINNED_KUBEADM_URL = "https://dl.k8s.io/release/v1.35.11/bin/linux/amd64/kubeadm"


def checked_kind_url(value: str, ctrl: dict) -> str:
    if value in PINNED_SOURCE_ARCHIVES or value == PINNED_KUBEADM_URL:
        return value
    return ctrl["checked_url"](value)


def validate_materials_lock(lock: dict) -> list[str]:
    """Validate materials lock and return empty list iff every required pin is resolved."""
    if lock.get("schema_version") != 1 or lock.get("platform") != "linux-amd64":
        raise ValueError("Invalid Kind node materials schema/platform")
    parse_k8s_version(lock.get("kubernetes_version", ""))
    if lock.get("kubernetes_commit") != EXPECTED_K8S_COMMIT or lock.get("kind_commit") != EXPECTED_KIND_COMMIT:
        raise ValueError("Kubernetes or Kind commit differs from pinned policy")
    if lock.get("status") != "COMPLETE_REVIEWED":
        raise ValueError(f"Kind node materials lock not ready: status={lock.get('status')}")

    ctrl = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    artifacts = lock.get("artifacts") or {}
    images = lock.get("images") or {}
    missing = [name for name in REQUIRED_ARTIFACTS if name not in artifacts]
    missing.extend(f"images.{name}" for name in REQUIRED_IMAGES if name not in images)
    if missing:
        raise ValueError(f"Missing Kind materials entries: {missing}")

    total_bytes = 0
    for name in REQUIRED_ARTIFACTS:
        item = artifacts[name]
        sha = item.get("sha256")
        size = item.get("bytes")
        url = item.get("url")
        if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha) or sha == "0" * 64:
            raise ValueError(f"Unresolved sha256 for Kind material {name}")
        if type(size) is not int or not 0 < size <= 300 * 1024 * 1024:
            raise ValueError(f"Unresolved or oversized byte count for Kind material {name}")
        checked_kind_url(url, ctrl)
        total_bytes += size

    for name in REQUIRED_IMAGES:
        img = images[name]
        dig = img.get("digest")
        if not isinstance(dig, str) or not re.fullmatch(r"[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}", dig):
            raise ValueError(f"Unresolved digest-pinned image for {name}")
    if total_bytes > 2 * 1024 * 1024 * 1024:
        raise ValueError("Kind materials total byte budget exceeded")
    return []


def verify_zero_cash_and_env(*, runner=subprocess.run, api_fn=None) -> dict:
    """Fail-closed check for GitHub-hosted public-repo $0 runner, main branch, and protected env vars."""
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise ValueError("Hosted GitHub Actions runner required")
    if os.environ.get("GITHUB_REF") != "refs/heads/main":
        raise ValueError("Kind node release signing requires refs/heads/main")
    repo = os.environ.get("GITHUB_REPOSITORY", "").lower()
    if repo != EXPECTED_REPO:
        raise ValueError(f"Unexpected repository: {repo}")
    if os.environ.get("CI_CONTROLLER_ZERO_CASH_VERIFIED") != "true":
        raise ValueError("CI_CONTROLLER_ZERO_CASH_VERIFIED=true required in protected environment")

    expected_lock_sha = os.environ.get("CI_KIND_MATERIALS_LOCK_SHA256", "")
    if not re.fullmatch(r"[0-9a-f]{64}", expected_lock_sha):
        raise ValueError("CI_KIND_MATERIALS_LOCK_SHA256 pin required")
    actual_lock_sha = hashlib.sha256(DEFAULT_MATERIALS_LOCK.read_bytes()).hexdigest()
    if actual_lock_sha != expected_lock_sha:
        raise ValueError("kind-node-materials.lock.json differs from environment-approved SHA256")

    if api_fn is None:
        def _gh(path: str) -> dict:
            out = runner(["gh", "api", path], capture_output=True, text=True, check=True).stdout
            return json.loads(out)
        api_fn = _gh

    repo_meta = api_fn(f"repos/{EXPECTED_REPO}")
    if repo_meta.get("private") is not False or repo_meta.get("visibility") != "public":
        raise ValueError("Zero-cash standard runner guarantee requires a public repository")
    if (repo_meta.get("owner") or {}).get("login") != EXPECTED_OWNER:
        raise ValueError("Unexpected repository owner")

    env_meta = api_fn(f"repos/{EXPECTED_REPO}/environments/release-verification")
    rules = env_meta.get("protection_rules") or []
    has_reviewer = any(r.get("type") == "required_reviewers" and r.get("reviewers") for r in rules)
    if env_meta.get("can_admins_bypass") is not False or not has_reviewer:
        raise ValueError("Protected release-verification environment with required_reviewers and no admin bypass required")

    lock = json.loads(DEFAULT_MATERIALS_LOCK.read_text(encoding="utf-8"))
    validate_materials_lock(lock)
    return {
        "status": "ENV_OK",
        "repository": repo,
        "materials_sha256": actual_lock_sha,
        "kubernetes_version": lock["kubernetes_version"],
    }


def _make_opener(ctrl: dict):
    class KindRedirect(ctrl["Redirect"]):
        def redirect_request(self, request, fp, code, msg, headers, newurl):
            if PINNED_SOURCE_ARCHIVES.get(request.full_url) == newurl:
                return urllib.request.HTTPRedirectHandler.redirect_request(
                    self, request, fp, code, msg, headers, newurl
                )
            return super().redirect_request(request, fp, code, msg, headers, newurl)

    return urllib.request.build_opener(urllib.request.ProxyHandler({}), KindRedirect())


def acquire_materials(lock_path: Path, dest: Path, *, opener_fn=None) -> dict:
    """Download and hash-verify every pinned artifact in kind-node-materials.lock.json."""
    lock_bytes = _read_confined_bytes(lock_path)
    lock = json.loads(lock_bytes.decode("utf-8"))
    validate_materials_lock(lock)
    dest = Path(os.path.abspath(dest))
    temp_root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if any(p.is_symlink() for p in (dest, *dest.parents)) or not dest.resolve().is_relative_to(temp_root) or dest == temp_root:
        raise ValueError("Destination must be a new non-symlink directory under RUNNER_TEMP")
    dest.mkdir(mode=0o700, parents=True, exist_ok=False)

    ctrl = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    opener = opener_fn() if opener_fn is not None else _make_opener(ctrl)
    verified = {}
    for name in REQUIRED_ARTIFACTS:
        item = lock["artifacts"][name]
        url = checked_kind_url(item["url"], ctrl)
        target = dest / name
        digest = hashlib.sha256()
        count = 0
        with opener.open(urllib.request.Request(url, headers={"User-Agent": "CloudForge-kind-node-acquisition"}), timeout=60) as resp, target.open("xb") as out:
            while True:
                chunk = resp.read(min(65536, item["bytes"] - count + 1))
                if not chunk:
                    break
                count += len(chunk)
                if count > item["bytes"]:
                    raise ValueError(f"Artifact {name} exceeded pinned byte count")
                digest.update(chunk)
                out.write(chunk)
        if count != item["bytes"] or digest.hexdigest() != item["sha256"]:
            raise ValueError(f"Artifact {name} size/hash mismatch")
        os.chmod(target, 0o500 if name in ("kind", "kubectl", "kubelet", "kubeadm", "runc") else 0o400)
        verified[name] = item["sha256"]

    materials_sha = hashlib.sha256(lock_bytes).hexdigest()
    receipt = {
        "materials_sha256": materials_sha,
        "kubernetes_version": lock["kubernetes_version"],
        "kubernetes_commit": lock["kubernetes_commit"],
        "kind_commit": lock["kind_commit"],
        "artifacts": verified,
        "images": {k: lock["images"][k]["digest"] for k in REQUIRED_IMAGES},
    }
    _write_confined_text(dest / "materials-receipt.json", json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return receipt


def build_kind_node_predicate(version: str, build_revision: str, materials_sha256: str) -> dict:
    """Build exact predicate matching deploy/release/valkey-core/argocd_k8s_integration.py:authenticate_node()."""
    parse_k8s_version(version)
    if not re.fullmatch(r"[0-9a-f]{40}", build_revision):
        raise ValueError("Exact 40-hex build_revision required")
    if not re.fullmatch(r"[0-9a-f]{64}", materials_sha256):
        raise ValueError("Exact 64-hex materials_sha256 required")
    return {
        "version": version,
        "kubernetes_commit": EXPECTED_K8S_COMMIT,
        "kind_commit": EXPECTED_KIND_COMMIT,
        "build_revision": build_revision,
        "materials_sha256": materials_sha256,
    }


def generate_kind_node_lock(image_ref: str, version: str, build_revision: str, materials_sha256: str) -> dict:
    """Generate kind-node.lock.json compatible with argocd_k8s_integration.py:load_node()."""
    if not re.fullmatch(r"ghcr\.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:[0-9a-f]{64}", image_ref):
        raise ValueError("Digest-pinned GHCR kind-node image reference required")
    pred = build_kind_node_predicate(version, build_revision, materials_sha256)
    return {
        "version": pred["version"],
        "image": image_ref,
        "source": {
            "kubernetes_commit": pred["kubernetes_commit"],
            "kind_commit": pred["kind_commit"],
            "build_revision": pred["build_revision"],
            "materials_sha256": pred["materials_sha256"],
        },
    }


def generate_hosted_execution_lock(
    *,
    profile: str,
    image_lock_path: Path,
    node_lock_path: Path,
    inventory_path: Path,
    total_transfer_bytes: int,
    retained_artifact_bytes: int = 64 * 1024 * 1024,
) -> dict:
    """Deterministically build hosted-execution.lock.json without circular dependencies."""
    rev = runpy.run_path(str(ROOT / "deploy/release/argocd/review_inputs.py"))
    if profile not in rev["RUNNER_MINUTES"]:
        raise ValueError(f"Unsupported execution profile: {profile}")
    img_bytes = _read_confined_bytes(image_lock_path)
    node_bytes = _read_confined_bytes(node_lock_path)
    inv_bytes = _read_confined_bytes(inventory_path)
    img_lock = rev["load_lock"](image_lock_path)
    pkt = rev["artifact"](img_lock)
    unpacked_bytes = sum(entry["bytes"] for entry in img_lock["files"].values())
    inv = json.loads(inv_bytes.decode("utf-8"))
    if inv.get("status") != "COMPLETE_REVIEWED":
        raise ValueError("hosted-acquisition-inventory.json must be COMPLETE_REVIEWED before execution lock enrollment")
    k8s_it = runpy.run_path(str(ROOT / "deploy/release/valkey-core/argocd_k8s_integration.py"))
    k8s_it["load_node"](node_lock_path)

    min_disk = pkt["bytes"] + unpacked_bytes
    return {
        "schema_version": 1,
        "profile": profile,
        "runner": "ubuntu-24.04",
        "maximum_runner_minutes": rev["RUNNER_MINUTES"][profile],
        "total_transfer_bytes": int(total_transfer_bytes),
        "packet_transfer_bytes": pkt["bytes"],
        "retained_artifact_bytes": int(retained_artifact_bytes),
        "minimum_free_disk_bytes": min_disk,
        "image_lock_sha256": hashlib.sha256(img_bytes).hexdigest(),
        "node_lock_sha256": hashlib.sha256(node_bytes).hexdigest(),
        "inventory_sha256": hashlib.sha256(inv_bytes).hexdigest(),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check-env")
    p_acq = sub.add_parser("acquire")
    p_acq.add_argument("--lock", type=Path, default=DEFAULT_MATERIALS_LOCK)
    p_acq.add_argument("--output", type=Path, required=True)
    p_lock = sub.add_parser("emit-lock")
    p_lock.add_argument("--image", required=True)
    p_lock.add_argument("--build-revision", required=True)
    p_lock.add_argument("--materials-lock", type=Path, default=DEFAULT_MATERIALS_LOCK)
    p_lock.add_argument("--lock-out", type=Path, required=True)
    p_lock.add_argument("--predicate-out", type=Path, required=True)
    p_exec = sub.add_parser("enroll-execution-lock")
    p_exec.add_argument("--profile", choices=("controllers", "full", "publish"), default="full")
    p_exec.add_argument("--image-lock", type=Path, default=ROOT / "deploy/release/argocd/image-inputs.lock.json")
    p_exec.add_argument("--node-lock", type=Path, default=ROOT / "deploy/release/argocd/kind-node.lock.json")
    p_exec.add_argument("--inventory", type=Path, default=ROOT / "deploy/release/argocd/hosted-acquisition-inventory.json")
    p_exec.add_argument("--total-transfer-bytes", type=int, required=True)
    p_exec.add_argument("--output", type=Path, default=ROOT / "deploy/release/argocd/hosted-execution.lock.json")
    args = ap.parse_args()

    if args.cmd == "check-env":
        print(json.dumps(verify_zero_cash_and_env(), sort_keys=True))
    elif args.cmd == "acquire":
        print(json.dumps(acquire_materials(args.lock, args.output), sort_keys=True))
    elif args.cmd == "emit-lock":
        mat_bytes = _read_confined_bytes(args.materials_lock)
        lock = json.loads(mat_bytes.decode("utf-8"))
        validate_materials_lock(lock)
        mat_sha = hashlib.sha256(mat_bytes).hexdigest()
        pred = build_kind_node_predicate(lock["kubernetes_version"], args.build_revision, mat_sha)
        node_lock = generate_kind_node_lock(args.image, lock["kubernetes_version"], args.build_revision, mat_sha)
        _write_confined_text(args.predicate_out, json.dumps(pred, indent=2, sort_keys=True) + "\n")
        _write_confined_text(args.lock_out, json.dumps(node_lock, indent=2, sort_keys=True) + "\n")
        print(json.dumps(node_lock, sort_keys=True))
    elif args.cmd == "enroll-execution-lock":
        policy = generate_hosted_execution_lock(
            profile=args.profile,
            image_lock_path=args.image_lock,
            node_lock_path=args.node_lock,
            inventory_path=args.inventory,
            total_transfer_bytes=args.total_transfer_bytes,
        )
        _write_confined_text(args.output, json.dumps(policy, indent=2, sort_keys=True) + "\n", overwrite=True)
        out_sha = hashlib.sha256(_read_confined_bytes(args.output)).hexdigest()
        print(json.dumps({"sha256": out_sha, "output": str(args.output)}, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR ({type(exc).__name__}): {exc}", file=sys.stderr)
        raise SystemExit(1)
