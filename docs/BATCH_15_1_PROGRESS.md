# Batch 15.1 progress ledger

Base: PR #73, c14b4a210efb346c5c25da0edc454dfd92f93c1e. No publication or AWS authority.

## Plan
1. Verify current closure, exact PR/head, failed logs, ruleset and dependency alerts.
2. Repair clean-checkout tests with synthetic inputs, keeping real release authority fail-closed.
3. Regress event/gate behavior; document native skip and durable disposition approval boundaries.
4. Validate release/publication/GitOps contracts and run consolidated local checks.
5. Present explicit paths and owner commands; do not sign, publish, merge or provision.

## Verified findings
- Exact PR head and clean starting tree confirmed; unsigned 23-hour closure preflight passes.
- Current CI 46865765079, Security 46865765176 and trusted verifier 46865765245 fail on missing exact-head closure. No unchanged reruns requested.
- All six current hosted application image scans, filesystem/IaC scans, SBOM and service/Terraform jobs succeeded. This is not a production release authorization.
- Active main ruleset 24049172 requires Security Gate and All CI Checks Passed (Actions app 15368), strict base updates, no bypass actors. Trusted PR verifier and SonarCloud are not currently required by that ruleset. Legacy branch protection endpoint returns 404 because rulesets govern protection.
- Current feature-push CI/Security collisions removed in starting HEAD. Separate scoped AWS benchmark remains.
- Native skip directives are interpreted before jobs execute. Removing job-level skip conditions does not override GitHub native skipping. Required missing checks should block merge; an independently enforced commit-message restriction / required workflow requires owner settings approval.
- Open Dependabot alert #1 is cross-spawn on main. Branch already locks cross-spawn 7.1.2 (patched minimum 7.1.0); current hosted frontend image scan succeeded. Alert closure requires reviewed merge/re-index, not a new suppression.
- Reconciliation JSON has refined tiers (8 PUBLIC_SAFE, 4 SANITIZE, 3 REGENERATE, 6 PRIVATE_ONLY); older Markdown table is stale. Never restore stale APK locks or private scan dumps from it.

## Corrections / verification in progress
- Replace missing private execution receipt assertion with direct synthetic confinement-probe negative tests.
- Use synthetic acquisition approval, cache and APK selection fixtures; production missing trust/locks remain blocked.
- Generate synthetic PF records/catalog for historical disposition attack tests; never publish private working reports.

## Authorization blockers
- Durable historical dispositions are a trust-model proposal only; active exact-SHA/24-hour limits remain unchanged.
- Any source commit invalidates c14b4a2 closure for the new SHA. Consolidate edits before renewal/signature.
- Owner approval required for trust model, signing, sensitive GitHub settings, push/publication and protected merge. No AWS provisioning.

## Completed safe corrections
- Missing private working-scan dependencies replaced with test-only PF records/catalog; signed adversarial suites retain their negative assertions. Controller lock, cached rand and patched APK-selection tests now construct inert inputs; stale private acquisition locks remain excluded.
- Confinement tests call the actual probe verifier instead of asserting a private success receipt. Missing scanner output now raises rather than yielding a clean result.
- Both aggregate workflow scripts are executed against failed, cancelled, skipped and missing dependency results. Feature-event routing and unique required names are regressed. New coverage is included in the existing hosted security-policy job.
- Trusted base-only native-skip metadata guard uses a bare Git store and handles PR edits as well as synchronization; no PR code or main closure secrets are executed/exposed. Server-side enforcement remains owner-blocked.
- Argo consumer previously accepted self-asserted auth.json identity/hash fields. It now reruns the existing pinned publisher signature → signed commit → Git blob chain and compares bytes/source identity. This strengthens the existing trust contract without enrolling a new identity. Unavailable publisher verification fails closed.
- Application-only signed image contracts now produce an explicit controller-authority rejection before rendering. Real controller release inputs remain absent; no fixture substitutes for them.
- Positive executable ownership test now uses an owned hierarchy; production ownership/permissions checks remain intact.

## Test environment findings
- Initial broad run: 1587 passed, 55 failed, 5 errors, 2 skipped. Failures were grouped into missing private fixtures, historical-zero-findings assertion, socket sandbox restrictions, undeclared local psycopg/FastAPI availability and /tmp ancestry ownership. No unexplained reruns.
- Historical disposition / lifecycle targeted run after fixture fixes: 81 passed. Separate runtime run before complete declared dependencies: 570 passed, 5 missing-FastAPI failures, 1 offline-provider skip; declared hash-locked dependencies were then installed into /tmp only.
- Final consolidated results are appended below after execution. A skipped native provider validation is BLOCKED, never production PASS.

## End-to-end evidence boundary
- Current source already chains consolidated integration → semantic verification → manual protected-main publication via require-same-sha.py with exact repository, SHA, workflow, run/attempt and successful gate checks. Retained preparation is not verification. Image provenance, Cosign identity and immutable digest verification remain active.
- Argo deployment renderer verifies signed contract and images before manifest equivalence and digest binding. Current application-only releases cannot authorize the historical controller artifact set. Authenticated controller artifacts, real hosted runtime evidence and approved policy inputs remain external blockers.
- Latest hosted success applies to starting c14b4a2 only. Local Batch 15.1 changes are not published or hosted-verified. No readiness claim.

## Consolidated result
- Repository suite with declared hash-locked dependencies, pinned Gitleaks and loopback permission: **1678 passed, 2 skipped, 10 subtests passed** (102.89 s). No failing tests. Skips are missing cached native/schema inputs and offline Terraform provider mirror; real native release verification remains BLOCKED.
- Release/lifecycle/controller contract selection: **125 passed**. Negative/tamper/forged/new-secret/revocation/expiry tests passed. Real publisher network verification and real hosted PostgreSQL/controller runtime were not executed for this unpushed batch.
- Checksum-pinned actionlint 1.7.12: every workflow passed. Terraform formatting was included in the repository suite.
- Pinned Gitleaks 8.24.3: working source zero findings; full history same six canonical records as retained baseline. History remains subject to owner closure, never claimed clean.
- Current remote PR remains c14b4a2 against ad7e76b, merge blocked. SonarCloud Code Analysis succeeded (app 12526). Existing failed aggregate/trusted gates are missing the current SHA owner closure. No reruns/dispatches or GitHub writes performed.
- Prepared owner-only ruleset payloads preserve all existing main controls and propose the observed trusted/Sonar contexts plus a separate all-branch native-skip rule. Inactive pending explicit approval and GitHub enforcement validation.

## Explicit reviewed paths
- `.github/workflows/ci.yml`
- `.github/workflows/pr-gitleaks-verifier.yml`
- `deploy/github/batch-15-1-main-checks.PROPOSED.json`
- `deploy/github/batch-15-1-native-skip.PROPOSED.json`
- `deploy/release/valkey-core/render_argocd.py`
- `deploy/release/valkey-core/verify_argocd_manifests.py`
- `docs/BATCH_15_1_HISTORICAL_DISPOSITIONS_PROPOSAL.md`
- `docs/BATCH_15_1_OWNER_ACTIONS.md`
- `docs/BATCH_15_1_PROGRESS.md`
- `scripts/ci/check-ci-skip-directives.py`
- `scripts/ci/evaluate-gitleaks-gate.py`
- `tests/synthetic_dispositions.py`
- `tests/test_batch_11_8c_dispositions.py`
- `tests/test_ci_gitleaks_gate.py`
- `tests/test_ci_lifecycle.py`
- `tests/test_ci_pipeline_hardening.py`
- `tests/test_controller_acquisition.py`
- `tests/test_controller_trust.py`
- `tests/test_gitops.py`
- `tests/test_isolated_validation.py`
- `tests/test_pki_argument_security.py`
- `tests/test_release_gates_publish.py`
- `tests/test_solo_credential_closure_review.py`
- `tests/test_strict_credential_closure.py`
- `tests/test_unchanged_input_guard.py`

## Final integrated review continuation (from 6eb7a87)
- All original 25 paths reviewed; original full diff exported privately. Added 24 actual skip-step adversarial cases. Initial harness lacked Python on PATH; corrected it to the test interpreter and required the precise denial message. All 24 then passed.
- Both previously skipped checks passed: native monitoring/schema with checksum-verified public tools/schema; offline bootstrap/dev Terraform validation with pinned Terraform 1.17.2 and a cached provider checked against existing readonly locks. No backend, plan, apply or AWS credentials used.
- Manifest accounts for 474 files: 227 integrated paths remain present; 131 stale conflicts, 93 generated records, 2 sensitive probes and 36 ignored exclusions are not restored. The public-safe metric exception canary is restored and included in mandatory CI. Seven remaining public-safe entries are historical docs/checklists with stale instructions; four SANITIZE, three REGENERATE and six PRIVATE_ONLY entries keep explicit dispositions in the private review package. No missing newer application implementation was identified in the stale-source set.
- Durable-model review covers replay, tampering, revocation delay/rollback, expiry, compromise and current-tree new-secret rejection. Production activation remains blocked on reviewed implementation and authenticated external custody. Current trust contract is unchanged.
- Final private package contains full exports, policy changes, ordered owner commands, security implications and fail-closed rollback. No signing, remote settings, publication or AWS operations performed.

### Final continuation verification
- Consolidated integrated repository suite: **1705 passed, 10 subtests passed, zero skips** (124.87 s). Both former native/provider blockers are resolved for local validation; this does not attest a production AWS plan or runtime.
- Actionlint and current-source Gitleaks passed. Source history still requires the exact six canonical historical dispositions; no new findings were introduced.
- Live verification environment permits only main and requires owner review with admin bypass disabled. Preserve it: pre-merge automatic PR checks, then separately approved protected merge/fresh main authorization before consolidated hosted dispatch. No feature-branch environment expansion proposed.
- Final owner package covers exact-SHA signing/publication, source push, observed-context settings, hosted sequencing and fail-closed rollback. Durable activation is explicitly non-executable until the reviewed evaluator and authenticated monotonic checkpoint/revocation delivery exist.

## Durable CI/CD security stabilization (continuation from da727ea)
- Replaced unsupported `deploy/github/batch-15-1-native-skip.PROPOSED.json` (`commit_message_pattern` rulesets require GitHub Enterprise) with `deploy/github/batch-15-1-native-skip.UNSUPPORTED.json` and added pre-publication exact-main verification (`scripts/ci/require-main-security.py`, `tests/test_main_security.py`, wired in `.github/workflows/release-images.yml`) requiring exact-SHA `ci.yml`, `security.yml`, and SonarCloud success before GHCR publishing/signing.
- Implemented durable historical disposition evaluator (`scripts/ci/historical_dispositions.py`), inert exact-tree/bare-mirror scanner (`scripts/ci/historical_scan.py`), recovery-authorized trust-root promotion check (`verify_promotion`), and disabled enrollment (`deploy/security/historical-dispositions.enrollment.json`, `activation_enabled: false`) with adversarial coverage (`tests/test_historical_dispositions.py`).
- Fixed `python` -> `python3` in `.github/workflows/pr-gitleaks-verifier.yml` skip-directive guard step, pinned checksum-verified Gitleaks 8.24.3 in `.github/workflows/ci.yml` and `.github/workflows/security.yml`, and isolated git subprocess env (`_git_env()`) in `Evaluator.finish`.
- Updated owner action/proposal docs to clarify GitHub Free controls and zero-cost solo custody enrollment boundaries (`activation_enabled` remains `false` until real external custody enrollment and owner activation signature).
- Applied hardened inert exact-tree and bare-mirror scanning (`historical_scan.run_scans`) and mandatory zero current-tree secret enforcement to the existing disabled-durable exact-SHA path in `scripts/ci/evaluate-gitleaks-gate.py`.
- Added explicit `checks: read` permission to `.github/workflows/release-images.yml` `publish` job and replaced `--slurp` with explicit bounded `page=` pagination in `scripts/ci/require-main-security.py` (`gh 2.45.0` compatible).
- Documented first-merge bootstrap boundary: `pr-gitleaks-verifier.yml` (`pull_request_target`) runs `origin/main` base tooling until PR #73 merges to `main`, so new trusted-base protections are not claimed active pre-merge.
