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
MAIN_CLOSURE_MODE = "solo-portfolio-credential-closure"
PR_CLOSURE_MODE = "solo-portfolio-pr-credential-closure"
OWNER_TRUST_PIN_DIGEST = "1ea4291cb9c7f6e5136c08bd272e2e1742cd138593fddbe6db616baeab3844a5"
MAX_PR_CLOSURE_ENTRIES = 16
MAIN_CLOSURE_ENV_VARS = (
    "GITLEAKS_CLOSURE_JSON",
    "GITLEAKS_TRUST_JSON",
    "GITLEAKS_SOLO_POLICY_JSON",
    "GITLEAKS_SOLO_CLOSURE_JSON",
)
ALLOWED_PR_BASE_REFS = {"main", "develop"}
DURABLE_ENROLLMENT = ROOT / "deploy/security/historical-dispositions.enrollment.json"
HISTORICAL = runpy.run_path(str(ROOT / "scripts/ci/historical_dispositions.py"))
HISTORICAL_SCAN = runpy.run_path(str(ROOT / "scripts/ci/historical_scan.py"))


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


def run_gitleaks(report_path: Path, source_dir: Path | None = None) -> int:
    report_path = checked_path(report_path)
    scan_root = checked_path(source_dir) if source_dir is not None else ROOT
    if source_dir is not None and not scan_root.is_dir():
        raise ValueError("Scan source must be an existing directory")
    with tempfile.TemporaryDirectory(prefix="cloudforge-gitleaks-") as directory:
        proc = subprocess.run(
            [find_gitleaks(), "detect", "--source", str(scan_root),
             "--config", str(ROOT / ".gitleaks.toml"), "--redact",
             "--report-format", "json", "--report-path", "report.json", "--no-banner"],
            cwd=directory,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if proc.returncode not in (0, 1):
            raise RuntimeError(f"Gitleaks failed unexpectedly (exit {proc.returncode})")
        scanned = Path(directory) / "report.json"
        if not scanned.is_file():
            raise RuntimeError('Gitleaks did not produce a report; scan cannot be declared clean')
        raw = read_review_bytes(scanned)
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


def _verify_solo_statement(
    *,
    policy: dict,
    envelope: dict,
    public_key_pem: str,
    catalog_bytes: bytes,
    history_sha256: str,
    history_records_sha256: str | None,
    now: int | None,
    expected_source: str | None,
    expected_mode: str,
    max_policy_ttl: int,
    normalize_pubkey: bool = False,
    pinned_owner_key_sha256: str | None = None,
) -> tuple[dict, dict, set[str]]:
    """Verify policy scope, timestamps, hashes, and RSA-SHA256 signature for solo-owner closures."""
    now = int(time.time()) if now is None else now
    durable = runpy.run_path(str(DURABLE_SCRIPT))
    canonical = durable["canonical"]
    c = policy.get("conditions") or {}
    if (
        policy.get("mode") != expected_mode
        or policy.get("activation_enabled") is not True
        or type(policy.get("owner_id")) is not int
        or policy["owner_id"] <= 0
        or c.get("synthetic_data") is not True
        or c.get("customer_credentials") is not False
        or c.get("external_ai") is not False
        or c.get("protected_reserve_usd") != "50.00"
        or not 0 < int(c["expires_at"]) - int(c["not_before"]) <= max_policy_ttl
    ):
        raise ValueError("Inactive or out-of-scope solo-owner closure policy")

    pub_bytes = public_key_pem.strip().encode("utf-8") if normalize_pubkey else public_key_pem.encode("utf-8")
    pub_sha256 = hashlib.sha256(pub_bytes).hexdigest()
    if pub_sha256 != policy.get("owner_key_sha256"):
        raise ValueError("Solo-owner public key pin mismatch")
    if pinned_owner_key_sha256 is not None and pub_sha256 != pinned_owner_key_sha256:
        raise ValueError("Solo-owner public key does not match pinned key digest")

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
        stmt.get("purpose") != expected_mode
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
    return policy, stmt, set(stmt["finding_ids"])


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
    """Verify explicit owner-attested solo-portfolio closure for main without claiming independent review."""
    _, _, finding_ids = _verify_solo_statement(
        policy=policy,
        envelope=envelope,
        public_key_pem=public_key_pem,
        catalog_bytes=catalog_bytes,
        history_sha256=history_sha256,
        history_records_sha256=history_records_sha256,
        now=now,
        expected_source=expected_source,
        expected_mode=MAIN_CLOSURE_MODE,
        max_policy_ttl=345600,
    )
    return finding_ids


def verify_pr_solo_owner_closure(
    *,
    pr_closures: dict,
    public_key_pem: str,
    catalog_bytes: bytes,
    history_sha256: str,
    expected_source: str | None,
    expected_pr_number: int | None,
    expected_base_ref: str | None,
    history_records_sha256: str | None = None,
    now: int | None = None,
    pinned_owner_key_sha256: str | None = OWNER_TRUST_PIN_DIGEST,
) -> set[str]:
    """Verify non-secret, SHA-bound PR solo-owner closure without touching main's closure secrets."""
    if not expected_source or not re.fullmatch(r"[0-9a-f]{40}", expected_source):
        raise ValueError("PR solo-owner closure requires a valid 40-hex head source SHA")
    if type(expected_pr_number) is not int or expected_pr_number <= 0:
        raise ValueError("PR solo-owner closure requires a positive PR number")
    if not expected_base_ref or expected_base_ref not in ALLOWED_PR_BASE_REFS:
        raise ValueError("PR solo-owner closure requires an approved base branch")

    entries = pr_closures.get("entries")
    if (
        not isinstance(pr_closures, dict)
        or pr_closures.get("schema_version") != 1
        or not isinstance(entries, dict)
        or not 1 <= len(entries) <= MAX_PR_CLOSURE_ENTRIES
        or any(not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{40}", sha) for sha in entries)
    ):
        raise ValueError("Malformed PR solo-owner closure map")

    entry = entries.get(expected_source)
    if not isinstance(entry, dict) or not isinstance(entry.get("policy"), dict) or not isinstance(entry.get("envelope"), dict):
        raise ValueError("Missing PR solo-owner closure for checked PR head SHA")

    policy, stmt, finding_ids = _verify_solo_statement(
        policy=entry["policy"],
        envelope=entry["envelope"],
        public_key_pem=public_key_pem,
        catalog_bytes=catalog_bytes,
        history_sha256=history_sha256,
        history_records_sha256=history_records_sha256,
        now=now,
        expected_source=expected_source,
        expected_mode=PR_CLOSURE_MODE,
        max_policy_ttl=86400,
        normalize_pubkey=True,
        pinned_owner_key_sha256=pinned_owner_key_sha256,
    )
    if (
        policy.get("pr_number") != expected_pr_number
        or stmt.get("pr_number") != expected_pr_number
        or policy.get("base_ref") != expected_base_ref
        or stmt.get("base_ref") != expected_base_ref
    ):
        raise ValueError("PR solo-owner closure does not match PR number or base branch")
    return finding_ids


def _parse_positive_int(raw: str | None) -> int | None:
    if not raw or not re.fullmatch(r"[1-9][0-9]*", raw.strip()):
        return None
    return int(raw.strip())


def evaluate_gate(
    *,
    out_dir: Path,
    catalog: Path = DEFAULT_CATALOG,
    closure_path: str | None = None,
    trust_path: str | None = None,
    solo_policy_path: str | None = None,
    solo_closure_path: str | None = None,
    pr_closures_path: str | None = None,
    solo_pubkey_path: str | None = None,
    history_report: Path | None = None,
    current_report: Path | None = None,
    now: int | None = None,
    expected_source: str | None = None,
    pr_mode: bool | None = None,
    expected_pr_number: int | None = None,
    expected_base_ref: str | None = None,
    scan_source: Path | None = None,
    pinned_owner_key_sha256: str | None = OWNER_TRUST_PIN_DIGEST,
) -> tuple[int, dict]:
    is_pr_mode = (
        os.getenv("GITHUB_EVENT_NAME") == "pull_request" or os.getenv("GITLEAKS_GATE_MODE") == "pr"
        if pr_mode is None else pr_mode
    )
    if is_pr_mode:
        if any(os.environ.get(name, "").strip() for name in MAIN_CLOSURE_ENV_VARS) or any(
            x is not None for x in (closure_path, trust_path, solo_policy_path, solo_closure_path)
        ):
            raise ValueError("Main closure secrets/policies must not be exposed or used in pull_request mode")
    elif pr_closures_path is not None:
        raise ValueError("PR closure inputs cannot be used outside pull_request mode")

    reviewer = runpy.run_path(str(REVIEW_SCRIPT))
    strict_json = reviewer["strict_json"]

    config = HISTORICAL["strict_json"](read_review_bytes(DURABLE_ENROLLMENT))
    enrolled = HISTORICAL["enrollment"](config, int(time.time()) if now is None else now)
    if enrolled is not None:
        # A selected durable authority never falls back to old short-lived inputs.
        # Trusted PR tooling loads this file from the base, never the PR tree.
        clock = time.time if now is None else lambda: now
        api = HISTORICAL["GitHubAPI"](os.environ.get("GH_TOKEN"))
        checkpoint = HISTORICAL["GitHubCheckpoint"](enrolled, api)
        verifier = HISTORICAL["Evaluator"](enrolled, checkpoint, clock=clock)
        session = verifier.begin()
        source = scan_source or ROOT
        proof_raw = os.environ.get("GITLEAKS_HISTORICAL_PROMOTION_JSON", "").strip()
        proof = HISTORICAL["strict_json"](proof_raw.encode()) if proof_raw else None
        HISTORICAL["verify_promotion"](enrolled, source, expected_source, proof, int(clock()))
        repository = os.environ.get("GITHUB_REPOSITORY", "")
        if not expected_source or history_report is not None or current_report is not None:
            raise ValueError("Durable mode requires a real exact-source scan; report overrides denied")
        reports = HISTORICAL_SCAN["run_scans"](source, expected_source, ROOT / ".gitleaks.toml", find_gitleaks(), checked_path(out_dir), repository)
        history = HISTORICAL["strict_report"](read_review_bytes(reports["history"]))
        current = HISTORICAL["strict_report"](read_review_bytes(reports["current"]))
        decision = verifier.finish(session, catalog=read_review_bytes(catalog), scanner_config=read_review_bytes(ROOT / ".gitleaks.toml"),
            history=history, current=current, source_sha=expected_source, repository=repository, git_source=source)
        # Audit metadata is NOT a signed approval or a replayable scan substitute.
        WORKSPACE["write_review_text"](Path(out_dir) / "durable-decision.json", json.dumps({**decision,
            "purpose": "historical-scan-audit-only", "run_id": os.environ.get("GITHUB_RUN_ID"),
            "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT")}, sort_keys=True) + "\n")
        review = reviewer["evaluate"]([reports["history"]], catalog, now=now)
        for item in review["findings"]:
            if item["id"] in decision["closed_ids"] and item["status"] == "DENIED":
                item["status"] = "OWNER_ATTESTED_HISTORICAL_SCAN_ONLY"
        missing = [fid for fid in review["missing_findings"] if fid not in SNAPSHOT_ONLY_IDS]
        passed = not missing and all(item["status"] != "DENIED" for item in review["findings"])
        return (0 if passed else 1), {**decision, "review_complete": passed, "findings": review["findings"], "missing_findings": missing}

    if history_report is None:
        source = scan_source or ROOT
        in_actions = os.getenv("GITHUB_ACTIONS") == "true"
        revision = expected_source
        if revision is None:
            if in_actions:
                raise ValueError("Exact checked source SHA required in GitHub Actions")
            revision = subprocess.check_output(
                ["git", "-C", str(source), "rev-parse", "HEAD"],
                env=HISTORICAL["_git_env"](), text=True, timeout=15,
            ).strip()
        repository = os.environ.get("GITHUB_REPOSITORY", "").strip() or None
        if in_actions and not repository:
            raise ValueError("Enrolled GitHub repository name required")
        reports = HISTORICAL_SCAN["run_scans"](
            source, revision, ROOT / ".gitleaks.toml", find_gitleaks(), checked_path(out_dir), repository
        )
        hist_path = reports["history"]
        hist_bytes = read_review_bytes(hist_path)
        hist_findings = HISTORICAL["strict_report"](hist_bytes)
        hist_rc = 1 if hist_findings else 0
        current_findings = HISTORICAL["strict_report"](read_review_bytes(reports["current"]))
        if current_findings:
            raise ValueError("Current-tree secret findings detected; historical closure never exempts current files")
    else:
        hist_path = history_report
        hist_bytes = read_review_bytes(hist_path)
        hist_findings = HISTORICAL["strict_report"](hist_bytes)
        hist_rc = 1 if hist_findings else 0
        if current_report is not None:
            current_findings = HISTORICAL["strict_report"](read_review_bytes(current_report))
            if current_findings:
                raise ValueError("Current-tree secret findings detected; historical closure never exempts current files")

    if hist_rc == 0 and hist_findings == []:
        return 0, {
            "raw_history_exit": hist_rc,
            "history_findings": 0,
            "review_complete": True,
            "status": "CLEAN_NO_FINDINGS",
        }

    if is_pr_mode:
        review = reviewer["evaluate"]([hist_path], catalog, now=now)
        authority_kind = "none"
        independent_review = False
        pr_closures = load_optional_json(pr_closures_path, "GITLEAKS_PR_SOLO_CLOSURES_JSON", strict_json)
        solo_pub = load_optional_text(solo_pubkey_path, "GITLEAKS_SOLO_PUBLIC_KEY_PEM")
        if pr_closures and solo_pub:
            pr_num = expected_pr_number if expected_pr_number is not None else _parse_positive_int(os.getenv("GITHUB_PR_NUMBER"))
            base_ref = expected_base_ref if expected_base_ref is not None else (os.getenv("GITHUB_BASE_REF", "").strip() or None)
            pr_source = expected_source if expected_source is not None else (os.getenv("GITHUB_PR_HEAD_SHA", "").strip() or None)
            closed_solo = verify_pr_solo_owner_closure(
                pr_closures=pr_closures,
                public_key_pem=solo_pub,
                catalog_bytes=read_review_bytes(catalog),
                history_sha256=hashlib.sha256(hist_bytes).hexdigest(),
                expected_source=pr_source,
                expected_pr_number=pr_num,
                expected_base_ref=base_ref,
                history_records_sha256=history_records_digest(hist_findings),
                now=now,
                pinned_owner_key_sha256=pinned_owner_key_sha256,
            )
            authority_kind = "owner-attestation-pr"
            for item in review["findings"]:
                if item["id"] in closed_solo and item["status"] == "DENIED":
                    item["status"] = "OWNER_ATTESTED_SOLO_ONLY"
    else:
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


def main(argv: list[str] | None = None) -> int:
    in_actions = os.getenv("GITHUB_ACTIONS") == "true"
    default_pr_mode = os.getenv("GITHUB_EVENT_NAME") == "pull_request" or os.getenv("GITLEAKS_GATE_MODE") == "pr"
    default_expected_source = (
        (os.getenv("GITHUB_PR_HEAD_SHA", "").strip() or None)
        if default_pr_mode and in_actions
        else (os.getenv("GITHUB_SHA") if in_actions else None)
    )
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--closure")
    parser.add_argument("--trust")
    parser.add_argument("--solo-policy")
    parser.add_argument("--solo-closure")
    parser.add_argument("--pr-closures")
    parser.add_argument("--solo-pubkey")
    parser.add_argument("--history-report", type=Path)
    parser.add_argument("--expected-source", default=default_expected_source)
    parser.add_argument("--pr-number", type=int)
    parser.add_argument("--base-ref")
    args = parser.parse_args(argv)
    try:
        if in_actions and (
            args.catalog != DEFAULT_CATALOG
            or args.expected_source != default_expected_source
            or any(x is not None for x in (
                args.closure, args.trust, args.solo_policy, args.solo_closure,
                args.pr_closures, args.solo_pubkey, args.history_report,
                args.pr_number, args.base_ref,
            ))
        ):
            raise ValueError("CLI disposition/evidence overrides are forbidden in GitHub Actions")
        env_scan = os.environ.get("GITLEAKS_SCAN_SOURCE", "").strip()
        scan_source = Path(env_scan) if env_scan and os.getenv("GITHUB_EVENT_NAME") != "pull_request" else None
        rc, summary = evaluate_gate(
            out_dir=args.out_dir,
            catalog=args.catalog,
            closure_path=args.closure,
            trust_path=args.trust,
            solo_policy_path=args.solo_policy,
            solo_closure_path=args.solo_closure,
            pr_closures_path=args.pr_closures,
            solo_pubkey_path=args.solo_pubkey,
            history_report=args.history_report,
            expected_source=args.expected_source,
            pr_mode=default_pr_mode,
            expected_pr_number=args.pr_number,
            expected_base_ref=args.base_ref,
            scan_source=scan_source,
        )
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, subprocess.SubprocessError) as exc:
        print(json.dumps({"review_complete": False, "error": str(exc)}, indent=2), file=sys.stderr)
        return 1
    print(json.dumps(summary, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
