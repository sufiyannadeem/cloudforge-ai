> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Phase 3A strict closure — implementation review, no deployment authorization

2026-11-26. Supersedes the earlier scoped KSV **risk-acceptance** proposal: genuine vulnerability acceptance is prohibited. GL-1–4 remain potentially exposed, reuse UNKNOWN. No owner action, actual credential, production receipt or independent enrollment is fabricated. Existing enterprise/solo separation, application approvals, four capabilities, mTLS, strict CNI and image signing remain intact. No service, RBAC or workflow changes. Free Plan only/$50 reserve/no cash or additional accounts; offline work costs no AWS usage.

## Offline credential generation and exact owner procedure

`scripts/generate-auth-secrets.py` produces **six symmetric HMAC signing/verifying pairs** (not asymmetric image-signing/CA keys) and one independent frontend CSRF/session secret. Each pair uses the same secret at its existing caller and verifier; all seven secrets are distinct CSPRNG256-bit values encoded as64 hex characters. It writes only a Kubernetes Secret List to `credentials.json`, directory0700/file0600, exclusive creation/no overwrite, fsync, no symlink paths, owner-only parent, outside Git worktrees. No secret material is printed or passed on the command line. File contents remain plaintext at rest: use an existing encrypted local volume, never a shared/unencrypted persistent directory or public backup. No CA/image-signing keys are changed.

Future owner-run commands, **not run here**:

```sh
# PRIVATE_PARENT must already be on your encrypted local volume, outside Git.
umask 077
mkdir -m 700 "$PRIVATE_PARENT/cloudforge-rotation"
python3 scripts/generate-auth-secrets.py --output "$PRIVATE_PARENT/cloudforge-rotation/phase3a"
```

The generator requires a new output directory; it refuses an existing one. Keep stdout/stderr, shell tracing and terminal capture free of file contents. Do not cat, diff, attach or commit `credentials.json`. Use the existing protected secret-install mechanism only under separate live-change approval, without dry-run YAML output, plaintext env/CLI arguments or tool logs. Partial output after failure must be treated as secret material; no overwrite/retry into that directory. Ordinary unlink is not secure SSD erasure; rely on encrypted-volume key custody and controlled retention.

| Secret name / generated field | Exact consumers to replace and restart |
|---|---|
| `cloudforge-frontend-project` / `CLOUDFORGE_FRONTEND_PROJECT_KEY` | frontend signer; project verifier env `CLOUDFORGE_FRONTEND_KEY` |
| `cloudforge-frontend-infrastructure` / `CLOUDFORGE_FRONTEND_INFRASTRUCTURE_KEY` | frontend signer; infrastructure verifier env `CLOUDFORGE_FRONTEND_KEY` (GL-3) |
| `cloudforge-frontend-deployment` / `CLOUDFORGE_FRONTEND_DEPLOYMENT_KEY` | frontend signer; deployment verifier env `CLOUDFORGE_FRONTEND_KEY` (adjacent GL-2 exposure) |
| `cloudforge-frontend-aiops` / `CLOUDFORGE_FRONTEND_AIOPS_KEY` | frontend signer; AIOps verifier env `CLOUDFORGE_FRONTEND_KEY` |
| `cloudforge-frontend-finops` / `CLOUDFORGE_FRONTEND_FINOPS_KEY` | frontend signer; FinOps verifier env `CLOUDFORGE_FRONTEND_KEY` |
| `cloudforge-aiops-deployment` / `CLOUDFORGE_AIOPS_DEPLOYMENT_KEY` | AIOps signer; deployment verifier (GL-2) |
| `cloudforge-frontend-credentials` / `CLOUDFORGE_SESSION_SECRET` | every frontend server; GL-1 historical session/CSRF exposure |

Owner execution sequence:

1. Inventory every environment, automation, revision and secret-store version, including historical GL-4 bearer-token aliases; compare suspected values privately without printing them. UNKNOWN reuse means rotate all six pairs/session secret and every additional reused alias, not an invented non-reuse conclusion. Generate replacements offline as above.
2. Under separate approved maintenance authority, quiesce login and affected service calls. Revoke legacy bearer credentials/remove their trust and disable still-legacy revisions/endpoints. Replace both ends of every pair and the frontend secret; restart **all** consumers before resuming. Environment-loaded keys do not update merely because a Secret changed. Retire old versions/CI/local copies. Do not retain dual-key trust or roll back compromised material; recover forward with fresh secrets.
3. With login quiesced, use the existing protected project-service operator command `<project-service-binary> account revoke <username>` for **every account in the authoritative database inventory**, including inactive accounts. Record coverage/count and errors; resolve every failed revoke before resuming. It increments `auth_users.session_version`; `Resolve` requires matching version and active status. Existing rows need not be deleted for invalidation. Clear frontend cookies, require reauthentication and verify old sessions fail. If account passwords reused exposed material, run `account deactivate <username>` and keep those accounts blocked pending separately approved password recovery; the existing CLI does not implement password reset.
4. Check actual protected endpoints: old bearer, old-key signatures, old cookie/session and old CSRF fail401/403 with no backend mutation; fresh keys/login work within existing project/role/application approvals. Invalid-config503 alone is not replacement success. Cover all replicas/revisions and reused aliases, not only local fixtures. Retain the redacted inventory, rotation, revocation, session-invalidation, negative and positive receipts with source/scope/time/version references; no secret values. Resume only after checks and existing approvals.

Generating a file does not revoke anything. No production credentials were generated or installed here; tests generated only temporary synthetic secrets. The earlier authentication evidence/report remains unchanged and does not establish live closure.

## Implemented disposition verifier — no gate integration

`scripts/review-scanner-dispositions.py` is a standalone offline reviewer. It does not modify scanner exit codes, ignore files, thresholds, release workflows or approval gates. Its output always sets `execution_allowed=false` and `gate_integration_enabled=false`; KSV status is always blocked. No script invokes it from a mandatory gate.

- Exact canonical raw-record SHA256 matches, not path/rule/severity wildcards. Full original raw files remain byte-identical and their raw hashes are returned. Unknown/changed/duplicate/missing findings and duplicate JSON keys deny; unsupported report shapes (including Trivy) deny.
- Only GL-5/6 non-authentication idempotency fixtures and PF-1/2 public OpenPGP metadata receive `VERIFIED_NONSECRET_REVIEW_ONLY`. Their historical source blobs/current inventory hashes must also match the reviewed evidence. Existing fields and values remain untouched. New occurrences elsewhere do not inherit these dispositions.
- GL-1–4 deny unless a remediation receipt is verified through the **existing** durable signature and authenticated enrollment functions. A protected operator trust file supplies the pinned authority-key SHA256, reviewer key, expected issuer/scope/source/requester, revoked reviewer/receipt IDs and fresh revocation-check time (<=5minutes). This trust file is a security boundary: bundle authors cannot choose it or bootstrap their own authority. Enrollment must be current, independently authorized, non-revoked and distinct from requester. No real trust file or enrollment is supplied here.
- Signed receipt fields bind purpose `historical-credential-remediation`, reviewer/requester, exact catalog SHA256, source SHA, protected scope, receipt ID, explicit GL finding IDs and <=24hour expiry. Its `evidence` must contain exact file/hash entries for `rotation`, `revocation`, `session_invalidation`, `all_consumer_inventory`, `legacy_rejection`, `replacement_positive`; every file hash is checked. The enrolled reviewer must verify the underlying actual owner evidence, not sign test fixtures. Offline cryptography authenticates that attestation; it cannot discover unreported consumers or prove live operations itself. Missing or dishonest evidence remains a trust-boundary failure, never an inferred rotation.

Review existing reports without any remediation claim:

```sh
python3 scripts/review-scanner-dispositions.py \
  --report deploy/readiness/phase3a/history-gitleaks.redacted.json \
  --report deploy/readiness/phase3a/working-gitleaks.redacted.json
# Expected exit1: GL-1–4 unresolved; four exact non-secret records reviewable only.
```

Future authenticated review additionally takes `--closure <signed-bundle.json> --trust <protected-trust.json>`. Bundle layout is `enrollment`, hex `enrollment_signature`, `receipt`, hex `signature`; enrollment/schema/canonical signatures reuse `approval_service.verify_enrollment`/`durable-release.verify_signature`. The focused test constructs a **synthetic-only** example; it is not an enrollment or owner-action receipt. No permissive alternate workflow is supplied. Enterprise independent approval remains mandatory; separate solo portfolio authority cannot be used to forge enterprise independence or bypass failed gates. Any future actual gate integration needs explicit review/approval.

## KSV-0056/0048: genuine blocker; minimum design for approval

No least-privilege source patch can honestly close these findings while preserving the **current** dynamic lifecycle. The deployer currently needs Service create/patch (0056) and Deployment create/patch (0048); canary/blue-green also involve Rollout/status writes. RBAC cannot express field-level constraints or names for dynamic CREATE. Existing exact-name GET/PATCH candidate still flags and cannot support current first-create/watch/recovery. Existing CEL/source controls reduce abuse but are not evidence that compromised deployment credentials cannot mutate every authorized workload across bound projects. Therefore no risk acceptance, scanner disposition, RBAC removal, suppression or claimed closure is applied.

Minimum architectural design **for approval before implementation**, using existing components rather than a new broker/service:

1. Keep the application deployer read-only for Services and general PodTemplate/Deployment/Rollout mutation. Stable active/preview Services must be pre-created with immutable identity/selectors and no runtime service-writer credential.
2. Move lifecycle intent into the existing immutable signed release contract: exact project/resource UID, source/image digest, bounded revision/replica/traffic transition and rollback target. A short-lived, independently approved transaction must authorize only the exact allowed object-field transition, with fail-closed admission enforcing that contract. It must not confer an equivalent broad writer identity on a pipeline, controller, owner daemon or alternate workflow. Existing installed controllers require an explicit privilege-delta review; their privileges cannot silently grow.
3. Before source implementation, prove how first creation, reconciliation, canary, blue-green promotion and rollback all operate with those immutable Services and bounded transitions. Current Argo blue-green selector reconciliation conflicts with immutable Service selectors; an alternative transition mapping is an unresolved design item, not a claimed compatible implementation. Creation/bootstrap authority must be one-shot under genuine existing approval, with no retained equivalent dangerous principal. Exact-name PATCH alone is insufficient and remains flagged0048.
4. Require adversarial proof that arbitrary service/selector/template/status mutation and cross-project operations are impossible even with compromised application credentials; then re-run raw scanners on actual generated authorization. No scanner-clean outcome is promised: if the minimal design still needs the prohibited equivalent authority or genuine finding, remain NO-GO. Do not reclassify it as a false positive or accept the risk to finish the batch.

This is an approval boundary, not an implemented workaround or a complete proven architecture. Both findings remain unresolved. The old `ksv0056-risk-proposal.json` is explicitly superseded/prohibited, and both catalog records now require genuine remediation rather than acceptance. All existing deployment capabilities remain present because RBAC/executors were not changed.

## Focused results and exact changed files

`python3 -m pytest -q tests/test_strict_credential_closure.py`: **15 passed**. Coverage: entropy/distinct contract, private permissions, no overwrite/output, symlink/public-parent/repository rejection; exact four nonsecret matches and four credential denials; new/altered/duplicate/missing findings; unsupported KSV reports; synthetic signed-receipt positive with execution still denied; self-approval/revoked/stale/pin/signature/expiry/source/changed-evidence/no-trust negatives; duplicate JSON fields and changed false-positive evidence. System Python uses already cached cryptography; the repo virtualenv lacks that dependency, so nothing was installed. Raw-report review exits1 as expected. `git diff --check` passed. No broad audit or authentication re-audit was repeated.

Changed/added in this strict follow-up only:

- `scripts/generate-auth-secrets.py`
- `scripts/review-scanner-dispositions.py`
- `tests/test_strict_credential_closure.py`
- `deploy/readiness/phase3a/finding-dispositions.PROPOSED.json`
- `deploy/security/ksv0056-risk-proposal.json`
- `docs/BATCH_11_8_PHASE3A_STRICT_CLOSURE.md`

Local verification outputs: `/tmp/phase3a-strict-tests.log`, `/tmp/phase3a-strict-review.json`. Prior raw Gitleaks files are preserved in `deploy/readiness/phase3a/`; prior raw Trivy report/hash remains as recorded in the catalog. No actual live credential changes, AWS calls, downloads, provisioning, history changes, commits or pushes. Remaining blockers are owner credential action/actual evidence, real independent enrollment, prohibited genuine KSV authority, approval of any necessary architecture work, and unchanged mandatory failed gates. Stop for review; no deployment authorization.
