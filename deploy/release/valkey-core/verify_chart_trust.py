#!/usr/bin/env python3
"""Verify owner-enrolled Argo Helm PGP trust key and clearsigned chart provenance (.tgz + .tgz.prov)."""
import argparse
import hashlib
import json
import os
import re
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts"))
from secure_paths import operator_path

ARGO_DIR = ROOT / "deploy/release/argocd"
DEFAULT_TRUST = ARGO_DIR / "chart-trust.json"
DEFAULT_KEY = ARGO_DIR / "chart-key.asc"
DEFAULT_ROOT = ARGO_DIR / "sigstore-trusted-root.json"
ACQ_LOCK = ROOT / "ci/controller-acquisition.json"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_enrolled_key(
    trust_path: Path = DEFAULT_TRUST,
    key_path: Path = DEFAULT_KEY,
    root_path: Path = DEFAULT_ROOT,
    *,
    runner=subprocess.run,
) -> dict:
    """Validate pinned chart-trust.json, chart-key.asc PGP fingerprint/UID, and sigstore-trusted-root.json."""
    for path in (trust_path, key_path, root_path):
        if path.is_symlink() or not path.is_file():
            raise ValueError(f"Missing enrolled chart trust file: {path}")
    trust = json.loads(trust_path.read_text(encoding="utf-8"))
    if trust.get("schema_version") != 1 or trust.get("independent_third_party_review") is not False:
        raise ValueError("chart-trust.json must declare schema_version=1 and honest independent_third_party_review=false")

    key_bytes = key_path.read_bytes()
    key_cfg = trust["pgp_key"]
    if len(key_bytes) != key_cfg["bytes"] or _sha256_bytes(key_bytes) != key_cfg["sha256"]:
        raise ValueError("chart-key.asc does not match enrolled chart-trust.json hash/size")

    root_bytes = root_path.read_bytes()
    root_cfg = trust["sigstore_trusted_root"]
    if len(root_bytes) != root_cfg["bytes"] or _sha256_bytes(root_bytes) != root_cfg["sha256"]:
        raise ValueError("sigstore-trusted-root.json does not match enrolled chart-trust.json hash/size")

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
        raise ValueError(f"Failed to inspect enrolled chart PGP key: {res.stderr.strip()}")
    lines = res.stdout.splitlines()
    fprs = {line.split(":")[9] for line in lines if line.startswith("fpr:") and len(line.split(":")) > 9}
    uids = {line.split(":")[9] for line in lines if line.startswith("uid:") and len(line.split(":")) > 9}
    if key_cfg["fingerprint"] not in fprs:
        raise ValueError("Enrolled chart PGP fingerprint mismatch")
    if key_cfg["uid"] not in uids:
        raise ValueError("Enrolled chart PGP UID mismatch")
    return trust


def parse_prov_payload(prov_text: str) -> dict:
    """Extract the YAML provenance payload signed inside a Helm clearsigned .prov file."""
    begin_sig = "-----BEGIN PGP SIGNATURE-----"
    begin_msg = "-----BEGIN PGP SIGNED MESSAGE-----"
    if begin_msg not in prov_text or begin_sig not in prov_text:
        raise ValueError("Chart provenance file is not PGP clearsigned")
    header_split = prov_text.split(begin_msg, 1)[1].split(begin_sig, 1)[0]
    parts = re.split(r"\r?\n\r?\n", header_split.lstrip("\r\n"), maxsplit=1)
    if len(parts) != 2:
        raise ValueError("Malformed PGP clearsigned Helm provenance payload")
    payload = yaml.safe_load(parts[1])
    if not isinstance(payload, dict) or not isinstance(payload.get("files"), dict):
        raise ValueError("Helm provenance YAML lacks files checksum map")
    return payload


def verify_chart_provenance(
    chart_tgz: Path,
    chart_prov: Path,
    *,
    trust_path: Path = DEFAULT_TRUST,
    key_path: Path = DEFAULT_KEY,
    root_path: Path = DEFAULT_ROOT,
    runner=subprocess.run,
) -> dict:
    """Verify argo-cd .tgz and .tgz.prov hashes, GPG signature under enrolled key, and internal digest."""
    trust = verify_enrolled_key(trust_path, key_path, root_path, runner=runner)
    chart_cfg = trust["chart"]
    chart_bytes = chart_tgz.read_bytes()
    prov_bytes = chart_prov.read_bytes()
    if len(chart_bytes) != chart_cfg["bytes"] or _sha256_bytes(chart_bytes) != chart_cfg["sha256"]:
        raise ValueError("Chart tarball size/SHA256 differs from enrolled chart-trust.json")
    if len(prov_bytes) != chart_cfg["provenance_bytes"] or _sha256_bytes(prov_bytes) != chart_cfg["provenance_sha256"]:
        raise ValueError("Chart provenance size/SHA256 differs from enrolled chart-trust.json")

    with tempfile.TemporaryDirectory(prefix="cloudforge-gpg-verify-") as gpghome:
        os.chmod(gpghome, 0o700)
        env = {**os.environ, "GNUPGHOME": gpghome, "LC_ALL": "C"}
        imp = runner(["gpg", "--batch", "--import", str(key_path)], env=env, capture_output=True, text=True, timeout=30)
        if imp.returncode != 0:
            raise ValueError(f"Failed to import enrolled chart key: {imp.stderr.strip()}")
        # Clearsigned .prov verifies its own wrapped YAML block via gpg --status-fd=1 --verify.
        ver = runner(
            ["gpg", "--batch", "--status-fd", "1", "--verify", str(chart_prov)],
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )
        if ver.returncode != 0:
            raise ValueError(f"GPG signature verification failed on chart provenance: {ver.stderr.strip()}")
        expected_fpr = trust["pgp_key"]["fingerprint"]
        if not any(line.startswith("[GNUPG:] VALIDSIG ") and expected_fpr in line for line in ver.stdout.splitlines()):
            raise ValueError(f"Provenance VALIDSIG did not match enrolled fingerprint {expected_fpr}")

    payload = parse_prov_payload(prov_bytes.decode("utf-8"))
    chart_filename = f"{chart_cfg['name']}-{chart_cfg['version']}.tgz"
    prov_sha = payload["files"].get(chart_filename)
    if prov_sha != chart_cfg["sha256"]:
        raise ValueError(f"Provenance payload digest {prov_sha!r} != chart sha256 {chart_cfg['sha256']!r}")

    return {
        "gate": "argocd_helm_chart_trust",
        "status": "PASS",
        "trust_scope": trust["trust_scope"],
        "independent_third_party_review": trust["independent_third_party_review"],
        "chart_sha256": chart_cfg["sha256"],
        "provenance_sha256": chart_cfg["provenance_sha256"],
        "pgp_fingerprint": expected_fpr,
        "chart_trust_sha256": _sha256_bytes(trust_path.read_bytes()),
        "pgp_key_sha256": trust["pgp_key"]["sha256"],
    }


def fetch_and_verify(
    work_dir: Path,
    *,
    acq_lock: Path = ACQ_LOCK,
    trust_path: Path = DEFAULT_TRUST,
    key_path: Path = DEFAULT_KEY,
    root_path: Path = DEFAULT_ROOT,
) -> dict:
    """Download chart and chart-provenance using checked controller-acquisition bounds, then verify PGP trust."""
    trust = verify_enrolled_key(trust_path, key_path, root_path)
    acq_mod = runpy.run_path(str(ROOT / "scripts/ci/controller-acquisition.py"))
    lock = acq_mod["strict_json"](acq_lock.read_bytes())
    acq_mod["validate"](lock)
    by_id = {obj["id"]: obj for obj in lock["objects"]}
    work_dir.mkdir(parents=True, exist_ok=True)
    tgz_path = work_dir / f"argo-cd-{trust['chart']['version']}.tgz"
    prov_path = work_dir / f"argo-cd-{trust['chart']['version']}.tgz.prov"
    if not tgz_path.exists():
        acq_mod["download"](by_id["chart"], tgz_path)
    if not prov_path.exists():
        acq_mod["download"](by_id["chart-provenance"], prov_path)
    return verify_chart_provenance(tgz_path, prov_path, trust_path=trust_path, key_path=key_path, root_path=root_path)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--verify-enrolled", action="store_true")
    group.add_argument("--quarantine-dir", type=operator_path)
    group.add_argument("--fetch-dir", type=operator_path)
    parser.add_argument("--out", type=operator_path)
    args = parser.parse_args(argv)

    if args.verify_enrolled:
        trust = verify_enrolled_key()
        receipt = {
            "gate": "argocd_helm_chart_trust_key",
            "status": "PASS",
            "pgp_fingerprint": trust["pgp_key"]["fingerprint"],
            "pgp_key_sha256": trust["pgp_key"]["sha256"],
            "independent_third_party_review": trust["independent_third_party_review"],
        }
    elif args.quarantine_dir:
        trust = verify_enrolled_key()
        tgz = args.quarantine_dir / trust["chart"]["sha256"]
        prov = args.quarantine_dir / trust["chart"]["provenance_sha256"]
        receipt = verify_chart_provenance(tgz, prov)
    else:
        receipt = fetch_and_verify(args.fetch_dir)

    text = json.dumps(receipt, sort_keys=True, indent=2) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
