#!/usr/bin/env python3
"""Fail-closed verifier for owner-authorized Argo Helm PGP key and clearsigned .tgz + .tgz.prov provenance."""
import argparse
import hashlib
import json
import os
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from review_workspace import checked_path, open_review_descriptor
from secure_paths import operator_path

ACQ_LOCK = ROOT / "ci/controller-acquisition.json"
ALLOWED_REPOS = frozenset({"sufiyannadeem/cloudforge-ai"})


def _extra_roots() -> tuple[Path, ...]:
    roots = [ROOT.resolve()]
    rt = os.environ.get("RUNNER_TEMP", "").strip()
    if rt:
        roots.append(Path(rt).resolve())
    return tuple(roots)


def _mkdir_confined(work_dir: Path) -> Path:
    resolved = checked_path(work_dir, extra_roots=_extra_roots())
    root_fd = os.open(resolved.anchor, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for part in resolved.parts[1:]:
            try:
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            except FileNotFoundError:
                os.mkdir(part, mode=0o700, dir_fd=root_fd)
                next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=root_fd)
            os.close(root_fd)
            root_fd = next_fd
    finally:
        os.close(root_fd)
    return resolved


def _write_confined_text(path: Path, content: str) -> None:
    fd = open_review_descriptor(path, os.O_WRONLY | os.O_EXCL | os.O_CREAT, extra_roots=_extra_roots())
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        stream.write(content)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_owner_chart_enrollment(
    envelope: dict,
    public_key_pem: bytes,
    public_key_sha256: str,
    repository: str,
) -> dict:
    """Verify owner RSA-SHA256 signature authorizing an exact Argo Helm chart + PGP key pin."""
    if repository not in ALLOWED_REPOS:
        raise ValueError(f"Unsupported repository for chart trust enrollment: {repository}")
    if not isinstance(envelope, dict) or set(envelope) != {"statement", "signature"}:
        raise ValueError("Owner chart trust enrollment must contain exact statement and signature fields")
    if not re.fullmatch(r"[0-9a-f]{64}", str(public_key_sha256 or "")):
        raise ValueError("Valid 64-hex public key SHA256 pin required for chart trust")
    cleaned_pem = public_key_pem.strip()
    if hashlib.sha256(cleaned_pem).hexdigest() != public_key_sha256:
        raise ValueError("Owner chart trust public key pin mismatch")

    stmt = envelope["statement"]
    expected_keys = {
        "schema_version",
        "repository",
        "owner_id",
        "purpose",
        "chart_name",
        "chart_version",
        "chart_sha256",
        "chart_bytes",
        "provenance_sha256",
        "provenance_bytes",
        "pgp_key_sha256",
        "pgp_fingerprint",
        "pgp_uid",
    }
    if (
        not isinstance(stmt, dict)
        or set(stmt) != expected_keys
        or stmt.get("schema_version") != 1
        or stmt.get("repository") != repository
        or not str(stmt.get("owner_id", "")).isdecimal()
        or stmt.get("purpose") != "argocd-helm-chart-trust-enrollment"
        or stmt.get("chart_name") != "argo-cd"
        or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", str(stmt.get("chart_version", "")))
        or type(stmt.get("chart_bytes")) is not int
        or stmt["chart_bytes"] <= 0
        or type(stmt.get("provenance_bytes")) is not int
        or stmt["provenance_bytes"] <= 0
        or not re.fullmatch(r"[0-9A-F]{40}", str(stmt.get("pgp_fingerprint", "")))
        or not stmt.get("pgp_uid")
    ):
        raise ValueError("Malformed owner chart trust statement")
    for sha_field in ("chart_sha256", "provenance_sha256", "pgp_key_sha256"):
        if not re.fullmatch(r"[0-9a-f]{64}", str(stmt.get(sha_field, ""))) or stmt[sha_field] == "0" * 64:
            raise ValueError(f"Invalid SHA256 field in chart trust statement: {sha_field}")

    durable = runpy.run_path(str(ROOT / "scripts/durable-release.py"))
    with tempfile.TemporaryDirectory(prefix="cloudforge-chart-owner-") as directory:
        pub = Path(directory) / "owner.pem"
        pub.write_bytes(cleaned_pem)
        durable["verify_signature"](durable["canonical"](stmt), bytes.fromhex(envelope["signature"]), pub)

    return {
        "statement": stmt,
        "enrollment_sha256": hashlib.sha256(durable["canonical"](envelope)).hexdigest(),
    }


def verify_enrolled_pgp_key(key_path: Path, expected_sha256: str, expected_fingerprint: str, expected_uid: str, *, runner=subprocess.run) -> None:
    if key_path.is_symlink() or not key_path.is_file():
        raise ValueError(f"Missing PGP key file: {key_path}")
    key_bytes = key_path.read_bytes()
    if _sha256_bytes(key_bytes) != expected_sha256:
        raise ValueError("PGP key SHA256 differs from owner-enrolled chart trust")
    with tempfile.TemporaryDirectory(prefix="cloudforge-gpg-key-") as gpghome:
        os.chmod(gpghome, 0o700)
        res = runner(
            ["gpg", "--batch", "--with-colons", "--show-keys", str(key_path)],
            env={**os.environ, "GNUPGHOME": gpghome, "LC_ALL": "C"},
            capture_output=True,
            text=True,
            timeout=30,
        )
    if res.returncode != 0:
        raise ValueError(f"Failed to inspect PGP key: {res.stderr.strip()}")
    lines = res.stdout.splitlines()
    fprs = {line.split(":")[9] for line in lines if line.startswith("fpr:") and len(line.split(":")) > 9}
    uids = {line.split(":")[9] for line in lines if line.startswith("uid:") and len(line.split(":")) > 9}
    if expected_fingerprint not in fprs:
        raise ValueError("PGP key fingerprint mismatch")
    if expected_uid not in uids:
        raise ValueError("PGP key UID mismatch")


def parse_prov_payload(prov_text: str) -> dict:
    """Extract YAML provenance payload wrapped inside a Helm clearsigned .prov file."""
    begin_sig = "-----BEGIN PGP SIGNATURE-----"
    begin_msg = "-----BEGIN PGP SIGNED MESSAGE-----"
    if begin_msg not in prov_text or begin_sig not in prov_text:
        raise ValueError("Chart provenance file is not PGP clearsigned")
    header_split = prov_text.split(begin_msg, 1)[1].split(begin_sig, 1)[0]
    parts = re.split(r"\r?\n\r?\n", header_split.lstrip("\r\n"), maxsplit=1)
    if len(parts) != 2:
        raise ValueError("Malformed PGP clearsigned Helm provenance payload")
    unescaped = "\n".join(line[2:] if line.startswith("- ") else line for line in parts[1].splitlines())
    unescaped = re.sub(r"(?m)^\.\.\.\s*$", "...\n---", unescaped)
    docs = [doc for doc in yaml.safe_load_all(unescaped) if doc is not None]
    merged: dict = {}
    for doc in docs:
        if not isinstance(doc, dict):
            raise ValueError("Malformed YAML document in Helm provenance payload")
        merged.update(doc)
    if not isinstance(merged.get("files"), dict):
        raise ValueError("Helm provenance YAML lacks files checksum map")
    return merged


def verify_chart_provenance(
    chart_tgz: Path,
    chart_prov: Path,
    key_path: Path,
    *,
    enrollment_envelope: dict,
    public_key_pem: bytes,
    public_key_sha256: str,
    repository: str,
    runner=subprocess.run,
    run_helm_verify: bool = False,
) -> dict:
    """Verify owner signature, PGP key pin, .tgz/.prov digests, GPG VALIDSIG, and optionally helm verify."""
    enrolled = verify_owner_chart_enrollment(enrollment_envelope, public_key_pem, public_key_sha256, repository)
    stmt = enrolled["statement"]
    verify_enrolled_pgp_key(key_path, stmt["pgp_key_sha256"], stmt["pgp_fingerprint"], stmt["pgp_uid"], runner=runner)

    chart_bytes = chart_tgz.read_bytes()
    prov_bytes = chart_prov.read_bytes()
    if len(chart_bytes) != stmt["chart_bytes"] or _sha256_bytes(chart_bytes) != stmt["chart_sha256"]:
        raise ValueError("Chart tarball size/SHA256 differs from owner-enrolled trust")
    if len(prov_bytes) != stmt["provenance_bytes"] or _sha256_bytes(prov_bytes) != stmt["provenance_sha256"]:
        raise ValueError("Chart provenance size/SHA256 differs from owner-enrolled trust")

    with tempfile.TemporaryDirectory(prefix="cloudforge-gpg-verify-") as gpghome:
        os.chmod(gpghome, 0o700)
        env = {**os.environ, "GNUPGHOME": gpghome, "LC_ALL": "C"}
        imp = runner(["gpg", "--batch", "--import", str(key_path)], env=env, capture_output=True, text=True, timeout=30)
        if imp.returncode != 0:
            raise ValueError(f"Failed to import enrolled chart key: {imp.stderr.strip()}")
        ver = runner(["gpg", "--batch", "--status-fd", "1", "--verify", str(chart_prov)], env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        if ver.returncode != 0:
            err_text = ver.stderr.decode("utf-8", errors="replace") if isinstance(ver.stderr, bytes) else (ver.stderr or "")
            raise ValueError(f"GPG verification failed on chart provenance: {err_text.strip()}")
        ver_stdout = ver.stdout.decode("utf-8", errors="replace") if isinstance(ver.stdout, bytes) else (ver.stdout or "")
        expected_fpr = stmt["pgp_fingerprint"]
        if not any(line.startswith("[GNUPG:] VALIDSIG ") and expected_fpr in line for line in ver_stdout.splitlines()):
            raise ValueError(f"Provenance VALIDSIG did not match enrolled fingerprint {expected_fpr}")
        if run_helm_verify:
            pubring = Path(gpghome) / "pubring.gpg"
            exp = runner(["gpg", "--batch", "--export", "--output", str(pubring)], env=env, capture_output=True, text=True, timeout=30)
            if exp.returncode != 0 or not pubring.is_file():
                raise ValueError("Failed to export legacy pubring.gpg for helm verify")
            hver = runner(["helm", "verify", "--keyring", str(pubring), str(chart_tgz)], env=env, capture_output=True, text=True, timeout=30)
            if hver.returncode != 0:
                raise ValueError(f"helm verify failed: {hver.stderr.strip() or hver.stdout.strip()}")

    payload = parse_prov_payload(prov_bytes.decode("utf-8"))
    chart_filename = f"{stmt['chart_name']}-{stmt['chart_version']}.tgz"
    prov_sha = payload["files"].get(chart_filename)
    normalized_prov_sha = prov_sha[7:] if isinstance(prov_sha, str) and prov_sha.startswith("sha256:") else prov_sha
    if normalized_prov_sha != stmt["chart_sha256"]:
        raise ValueError(f"Provenance payload digest {prov_sha!r} != chart sha256 {stmt['chart_sha256']!r}")

    return {
        "gate": "argocd_helm_chart_trust",
        "status": "PASS",
        "chart_sha256": stmt["chart_sha256"],
        "provenance_sha256": stmt["provenance_sha256"],
        "pgp_fingerprint": expected_fpr,
        "pgp_key_sha256": stmt["pgp_key_sha256"],
        "enrollment_sha256": enrolled["enrollment_sha256"],
    }


def fetch_and_verify(
    work_dir: Path,
    *,
    enrollment_envelope: dict,
    public_key_pem: bytes,
    public_key_sha256: str,
    repository: str,
    acq_lock: Path = ACQ_LOCK,
    run_helm_verify: bool = False,
) -> dict:
    """Download chart, .prov, and upstream pgp_keys.asc using controller-acquisition bounds after validating owner trust."""
    enrolled = verify_owner_chart_enrollment(enrollment_envelope, public_key_pem, public_key_sha256, repository)
    stmt = enrolled["statement"]
    acq_mod = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    lock = acq_mod["strict_json"](acq_lock.read_bytes())
    acq_mod["validate"](lock)
    by_id = {obj["id"]: obj for obj in lock["objects"]}
    work_dir = _mkdir_confined(work_dir)
    tgz_path = work_dir / f"{stmt['chart_name']}-{stmt['chart_version']}.tgz"
    prov_path = work_dir / f"{stmt['chart_name']}-{stmt['chart_version']}.tgz.prov"
    key_path = work_dir / "chart-key.asc"
    for oid, dst in (("chart", tgz_path), ("chart-provenance", prov_path), ("trust-input-chart-key-pinned", key_path)):
        rec = by_id[oid]
        if not dst.exists():
            acq_mod["download"](rec, dst)
    return verify_chart_provenance(
        tgz_path,
        prov_path,
        key_path,
        enrollment_envelope=enrollment_envelope,
        public_key_pem=public_key_pem,
        public_key_sha256=public_key_sha256,
        repository=repository,
        run_helm_verify=run_helm_verify,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--quarantine-dir", type=operator_path)
    group.add_argument("--fetch-dir", type=operator_path)
    parser.add_argument("--out", type=operator_path)
    parser.add_argument("--helm-verify", action="store_true")
    args = parser.parse_args(argv)

    env_json = os.environ.get("ARGOCD_CHART_TRUST_ENROLLMENT", "").strip()
    pub_pem = os.environ.get("ARGOCD_CHART_TRUST_PUBLIC_KEY", "").strip()
    pub_sha = os.environ.get("ARGOCD_CHART_TRUST_KEY_SHA256", "").strip()
    repo = os.environ.get("GITHUB_REPOSITORY", "").lower()
    if not env_json or not pub_pem or not pub_sha or not repo:
        raise ValueError("Owner-signed ARGOCD_CHART_TRUST_ENROLLMENT, ARGOCD_CHART_TRUST_PUBLIC_KEY, and ARGOCD_CHART_TRUST_KEY_SHA256 required")
    envelope = json.loads(env_json)

    if args.quarantine_dir:
        qdir = checked_path(args.quarantine_dir, extra_roots=_extra_roots())
        stmt = envelope.get("statement") or {}
        receipt = verify_chart_provenance(
            qdir / str(stmt.get("chart_sha256", "")),
            qdir / str(stmt.get("provenance_sha256", "")),
            qdir / str(stmt.get("pgp_key_sha256", "")),
            enrollment_envelope=envelope,
            public_key_pem=pub_pem.encode("utf-8"),
            public_key_sha256=pub_sha,
            repository=repo,
            run_helm_verify=args.helm_verify,
        )
    else:
        receipt = fetch_and_verify(
            args.fetch_dir,
            enrollment_envelope=envelope,
            public_key_pem=pub_pem.encode("utf-8"),
            public_key_sha256=pub_sha,
            repository=repo,
            run_helm_verify=args.helm_verify,
        )

    text = json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    if args.out:
        _write_confined_text(args.out, text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
