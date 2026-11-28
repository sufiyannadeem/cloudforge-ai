#!/usr/bin/env python3
"""Evaluate raw Gitleaks scans against exact historical dispositions and closure evidence.

Never modifies .gitleaks.toml, never rewrites Git history, and always preserves raw
redacted Gitleaks reports and non-zero failure behavior for new or unresolved findings.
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
import time

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CATALOG = ROOT / "deploy/readiness/phase3a/finding-dispositions.PROPOSED.json"
REVIEW_SCRIPT = ROOT / "scripts/review-scanner-dispositions.py"
DURABLE_SCRIPT = ROOT / "scripts/durable-release.py"
WORKSPACE = runpy.run_path(str(ROOT / "scripts/review_workspace.py"))
checked_path = WORKSPACE["checked_path"]
read_review_bytes = WORKSPACE["read_review_bytes"]
SNAPSHOT_ONLY_IDS = {"PF-1", "PF-2"}
GL_CREDENTIAL_IDS = {"GL-1", "GL-2", "GL-3", "GL-4"}
EVIDENCE_KINDS = {
    "rotation", "revocation", "session_invalidation",
    "all_consumer_inventory", "legacy_rejection", "replacement_positive",
}


def find_gitleaks() -> str:
    found = shutil.which("gitleaks")
    if found:
        return found
    tool_cache = os.environ.get("RUNNER_TOOL_CACHE")
    if tool_cache:
        for candidate in sorted(Path(tool_cache).glob("gitleaks/**/gitleaks")):
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    raise FileNotFoundError("gitleaks binary not found on PATH or RUNNER_TOOL_CACHE")


def run_gitleaks(report_path: Path) -> int:
    report_path = checked_path(report_path)
    with tempfile.TemporaryDirectory(prefix="cloudforge-gitleaks-") as directory:
        proc = subprocess.run(
            [find_gitleaks(), "detect", "--source", str(ROOT),
             "--config", str(ROOT / ".gitleaks.toml"), "--redact",
             "--report-format", "json", "--report-path", "report.json", "--no-banner"],
            cwd=directory,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if proc.returncode not in (0, 1):
            raise RuntimeError(f"Gitleaks failed unexpectedly (exit {proc.returncode})")
        scanned = Path(directory) / "report.json"
        raw = read_review_bytes(scanned) if scanned.exists() else b"[]\n"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    fd = WORKSPACE["open_review_descriptor"](report_path, os.O_WRONLY | os.O_EXCL | os.O_CREAT)
    with os.fdopen(fd, "wb") as output:
        output.write(raw)
    return proc.returncode


def load_optional_json(path_str: str | None, env_name: str, strict_json) -> dict | None:
    if path_str:
        return strict_json(read_review_bytes(path_str))
    raw_env = os.environ.get(env_name, "").strip()
    if raw_env:
        return strict_json(raw_env.encode("utf-8"))
    return None


def load_optional_text(path_str: str | None, env_name: str) -> str | None:
    if path_str:
        return read_review_bytes(path_str).decode("utf-8")
    raw_env = os.environ.get(env_name, "").strip()
    return raw_env or None


def verify_solo_owner_closure(
    *,
    policy: dict,
    envelope: dict,
    public_key_pem: str,
    catalog_bytes: bytes,
    history_sha256: str,
    history_records_sha256: str | None = None,
    now: int | None = None,
    expected_source: str | None = None,
) -> set[str]:
    """Verify explicit owner-attested solo-portfolio closure without claiming independent review."""
    now = int(time.time()) if now is None else now
    durable = runpy.run_path(str(DURABLE_SCRIPT))
    canonical = durable["canonical"]
    c = policy.get("conditions") or {}
    if (
        policy.get("mode") != "solo-portfolio-credential-closure"
        or policy.get("activation_enabled") is not True
        or type(policy.get("owner_id")) is not int
        or policy["owner_id"] <= 0
        or c.get("synthetic_data") is not True
        or c.get("customer_credentials") is not False
        or c.get("external_ai") is not False
        or c.get("protected_reserve_usd") != "50.00"
        or not 0 < int(c["expires_at"]) - int(c["not_before"]) <= 345600
    ):
        raise ValueError("Inactive or out-of-scope solo-owner closure policy")

    pub_bytes = public_key_pem.encode("utf-8")
    if hashlib.sha256(pub_bytes).hexdigest() != policy.get("owner_key_sha256"):
        raise ValueError("Solo-owner public key pin mismatch")

    stmt = envelope.get("statement") or {}
    report_hashes = stmt.get("raw_report_sha256") or {}
    original_report = report_hashes.get("history_gitleaks", "")
    equivalent_report = (
        history_records_sha256 is not None
        and re.fullmatch(r"[0-9a-f]{64}", original_report)
        and report_hashes.get("history_gitleaks_records") == history_records_sha256
    )
    if expected_source is not None and (
        not re.fullmatch(r"[0-9a-f]{40}", expected_source)
        or policy.get("source_sha") != expected_source
        or stmt.get("source_sha") != expected_source
    ):
        raise ValueError("Solo-owner closure does not match checked source SHA")
    if (
        stmt.get("purpose") != "solo-portfolio-credential-closure"
        or stmt.get("authority_kind") != "owner-attestation"
        or stmt.get("independent_review") is not False
        or stmt.get("owner_id") != policy["owner_id"]
        or stmt.get("issuer") != policy.get("issuer")
        or stmt.get("subject") != policy.get("subject")
        or stmt.get("scope_sha256") != policy.get("scope_sha256")
        or stmt.get("restrictions_sha256") != hashlib.sha256(canonical(c)).hexdigest()
        or stmt.get("catalog_sha256") != hashlib.sha256(catalog_bytes).hexdigest()
        or (original_report != history_sha256 and not equivalent_report)
        or set(stmt.get("finding_ids") or []) != GL_CREDENTIAL_IDS
        or stmt.get("reuse") != "UNKNOWN"
        or not int(c["not_before"]) <= int(stmt["issued_at"]) <= now < int(stmt["expires_at"]) <= int(c["expires_at"])
        or not 0 < int(stmt["expires_at"]) - int(stmt["issued_at"]) <= 86400
    ):
        raise ValueError("Solo-owner closure statement scope/time/hash mismatch")

    ev = stmt.get("evidence") or {}
    if set(ev) != EVIDENCE_KINDS or any(
        not isinstance(v, dict) or not re.fullmatch(r"[0-9a-f]{64}", v.get("sha256", ""))
        for v in ev.values()
    ):
        raise ValueError("Incomplete solo-owner evidence hashes")

    with tempfile.TemporaryDirectory(prefix="cloudforge-solo-key-") as td:
        key_path = Path(td) / "owner.pub.pem"
        key_path.write_bytes(pub_bytes)
        durable["verify_signature"](canonical(stmt), bytes.fromhex(envelope["signature"]), key_path)
    return set(stmt["finding_ids"])


def evaluate_gate(
    *,
    out_dir: Path,
    catalog: Path = DEFAULT_CATALOG,
    closure_path: str | None = None,
    trust_path: str | None = None,
    solo_policy_path: str | None = None,
    solo_closure_path: str | None = None,
    solo_pubkey_path: str | None = None,
    history_report: Path | None = None,
    now: int | None = None,
    expected_source: str | None = None,
) -> tuple[int, dict]:
    reviewer = runpy.run_path(str(REVIEW_SCRIPT))
    strict_json = reviewer["strict_json"]

    hist_path = history_report or (out_dir / "gitleaks-history.redacted.json")
    if history_report is None:
        hist_rc = run_gitleaks(hist_path)
    else:
        hist_rc = 1 if strict_json(read_review_bytes(hist_path)) else 0

    hist_bytes = read_review_bytes(hist_path)
    hist_findings = strict_json(hist_bytes)
    if hist_rc == 0 and hist_findings == []:
        return 0, {
            "raw_history_exit": hist_rc,
            "history_findings": 0,
            "review_complete": True,
            "status": "CLEAN_NO_FINDINGS",
        }

    closure = load_optional_json(closure_path, "GITLEAKS_CLOSURE_JSON", strict_json)
    trust = load_optional_json(trust_path, "GITLEAKS_TRUST_JSON", strict_json)
    review = reviewer["evaluate"]([hist_path], catalog, closure=closure, trust=trust, now=now)

    authority_kind = "independent-reviewer" if (closure and trust) else "none"
    independent_review = bool(closure and trust)

    if not (closure and trust):
        solo_policy = load_optional_json(solo_policy_path, "GITLEAKS_SOLO_POLICY_JSON", strict_json)
        solo_env = load_optional_json(solo_closure_path, "GITLEAKS_SOLO_CLOSURE_JSON", strict_json)
        solo_pub = load_optional_text(solo_pubkey_path, "GITLEAKS_SOLO_PUBLIC_KEY_PEM")
        if solo_policy and solo_env and solo_pub:
            closed_solo = verify_solo_owner_closure(
                policy=solo_policy,
                envelope=solo_env,
                public_key_pem=solo_pub,
                catalog_bytes=read_review_bytes(catalog),
                history_sha256=hashlib.sha256(hist_bytes).hexdigest(),
                history_records_sha256=history_records_digest(hist_findings),
                now=now,
                expected_source=expected_source,
            )
            authority_kind = "owner-attestation"
            independent_review = False
            for item in review["findings"]:
                if item["id"] in closed_solo and item["status"] == "DENIED":
                    item["status"] = "OWNER_ATTESTED_SOLO_ONLY"

    denied = [item for item in review["findings"] if item["status"] == "DENIED"]
    missing = [fid for fid in review["missing_findings"] if fid not in SNAPSHOT_ONLY_IDS]
    passed = not denied and not missing

    summary = {
        "raw_history_exit": hist_rc,
        "history_findings": len(hist_findings),
        "review_complete": passed,
        "authority_kind": authority_kind,
        "independent_review": independent_review,
        "missing_findings": missing,
        "findings": review["findings"],
        "raw_report_sha256": review["raw_report_sha256"],
    }
    return (0 if passed else 1), summary


def history_records_digest(findings: list) -> str:
    records = sorted(json.dumps(item, sort_keys=True, separators=(",", ":")) for item in findings)
    return hashlib.sha256(("\n".join(records) + "\n").encode()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--closure")
    parser.add_argument("--trust")
    parser.add_argument("--solo-policy")
    parser.add_argument("--solo-closure")
    parser.add_argument("--solo-pubkey")
    parser.add_argument("--history-report", type=Path)
    parser.add_argument("--expected-source", default=os.getenv("GITHUB_SHA") if os.getenv("GITHUB_ACTIONS") == "true" else None)
    args = parser.parse_args()
    try:
        rc, summary = evaluate_gate(
            out_dir=args.out_dir,
            catalog=args.catalog,
            closure_path=args.closure,
            trust_path=args.trust,
            solo_policy_path=args.solo_policy,
            solo_closure_path=args.solo_closure,
            solo_pubkey_path=args.solo_pubkey,
            history_report=args.history_report,
            expected_source=args.expected_source,
        )
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"review_complete": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
