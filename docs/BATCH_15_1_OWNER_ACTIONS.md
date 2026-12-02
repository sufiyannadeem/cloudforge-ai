# Batch 15.1 owner actions — approval boundaries

No signing, settings writes, push, publication, merge or AWS apply was performed. Review the progress ledger and diff first. Existing unsigned c14b4a2 closure is not authorization for changed source. Do not sign it as covering this batch.

## Read-only exact state and review

```bash
cd /home/nadeem-sufiyan/Projects/cloudforge-reconciliation
git status --short
git diff --check
git diff --stat
gh pr view 73 --repo sufiyannadeem/cloudforge-ai --json headRefOid,baseRefName,statusCheckRollup
gh api repos/sufiyannadeem/cloudforge-ai/rulesets/24049172
gh api 'repos/sufiyannadeem/cloudforge-ai/dependabot/alerts?state=open'
```

## Source publication approval

The reviewed paths listed in the progress ledger are consolidated in one local unsigned source commit. Before publication approval, review `git show --stat HEAD` and the diff against c14b4a2, verify full-history/current/staged scans and the NEW unsigned closure for the final 40-character SHA. Do not create another source commit without renewing that binding. Verify retained evidence again and preserve ALL fresh remote closure entries. Owner signing commands are the reviewed renewal package's `OWNER-COMMANDS.md` only after regenerating its SHA, catalog, report hashes, timestamps, restriction digest and checksum set. Never sed-relabel or reuse the old signature. Run the current verifier against the signed new map before publication. If the trust-model proposal is not approved, continue today's exact-SHA contract; do not silently extend TTLs.

After explicit push approval and the new SHA closure is available:

```bash
cd /home/nadeem-sufiyan/Projects/cloudforge-reconciliation
git push origin HEAD:feat/batch-15-aws-capacity
gh pr checks 73 --repo sufiyannadeem/cloudforge-ai
```

Do not rerun old unchanged failures. New source push creates new PR checks. Existing current-SHA failures are missing owner closure; no code change can legitimately invent that signature.

## Trust/settings approval

Review `BATCH_15_1_HISTORICAL_DISPOSITIONS_PROPOSAL.md`. The durable evaluator (`scripts/ci/historical_dispositions.py`), inert scanner (`scripts/ci/historical_scan.py`), exact-main pre-publish check (`scripts/ci/require-main-security.py`), and disabled enrollment (`deploy/security/historical-dispositions.enrollment.json`, `activation_enabled: false`) are implemented, while production activation remains **disabled** until genuine custody enrollment and owner signature. Any settings change needs an exact fresh ruleset/settings diff for owner review; read/modify/write must preserve all existing restrictions and no bypass.

`deploy/github/batch-15-1-native-skip.UNSUPPORTED.json` records that GitHub's `commit_message_pattern` ruleset requires an Enterprise organization and is **not supported** on this public user-owned GitHub Free repository (`owner.type=User`, `plan=null`). Do **not** `POST` that payload. Under GitHub Free, enforce:
1. `deploy/github/batch-15-1-main-checks.PROPOSED.json` on ruleset `24049172` (preserves all existing main rules and adds `Verify PR Gitleaks Closure from Base Branch` via Actions app `15368` and `SonarCloud Code Analysis` via app `12526`, strict updates, zero bypass).
2. Trusted `pull_request_target` base-only bare-mirror metadata guard in `.github/workflows/pr-gitleaks-verifier.yml`.
3. Pre-publication exact-main verification in `.github/workflows/release-images.yml` (`scripts/ci/require-main-security.py`) checking exact-SHA `ci.yml`, `security.yml`, and SonarCloud completion before GHCR publication/signing.

After explicit settings approval, re-fetch main ruleset `24049172` and confirm no concurrent changes against the saved audit. Reconcile any difference before applying; the API has no atomic version guard. Then the owner may run:

```bash
cd /home/nadeem-sufiyan/Projects/cloudforge-reconciliation
gh api --method PUT repos/sufiyannadeem/cloudforge-ai/rulesets/24049172 --input deploy/github/batch-15-1-main-checks.PROPOSED.json
```

Validate the applied ruleset immediately after `PUT` and preserve all existing checks and zero-bypass protections.

### First-merge bootstrap boundary
- Because `.github/workflows/pr-gitleaks-verifier.yml` uses `pull_request_target`, PR #73's pre-merge trusted verifier executes **`origin/main` (`ad7e76b`) base-branch tooling**, not PR #73's updated `pr-gitleaks-verifier.yml` or `evaluate-gitleaks-gate.py`.
- Consequently, the new trusted skip-directive guard in `pr-gitleaks-verifier.yml`, `require-main-security.py`, and ruleset `24049172`'s new required contexts are **not active/enforced on PRs until PR #73 merges to `main`** and the owner applies `batch-15-1-main-checks.PROPOSED.json`.
- Pre-merge, `ci.yml` and `security.yml` (`pull_request`) execute PR #73's updated `evaluate-gitleaks-gate.py` (with inert exact-tree/bare-mirror scanning and zero current-tree secret enforcement), and PR #73's signed closure remains compatible with `origin/main` via `history_gitleaks_records` (`history_records_digest`).

## Zero-cost GitHub Free solo custody enrollment (optional future durable activation)

Durable activation (`deploy/security/historical-dispositions.enrollment.json`) remains disabled (`activation_enabled: false`) and is **not** required to merge PR #73 under the existing exact-SHA/24-hour contract. If the solo owner later chooses to enroll durable 30-day historical scan-only authority at **$0 cost** on GitHub Free without fabricating independent custody:
1. Create or use a separately administered public GitHub custody repository (`private: false`, `owner_id != 192711715`) so branch rulesets are available free on GitHub Free.
2. Configure an active, zero-bypass branch ruleset (`target=branch`, `enforcement=active`, `bypass_actors=[]`) on the custody branch requiring `deletion`, `non_fast_forward`, and `required_linear_history`.
3. Provision three distinct RSA keys (`owner` pinned to `OWNER_ROOT`, `custody`, and offline `recovery`), write genesis `checkpoint.json` (signed `revocation` + `policy`), and record `bootstrap_commit`, `bootstrap_digest`, `ruleset_ids`, bound `scope_sha256` / `evidence_sha256` / `restrictions_sha256`, and the owner-signed `activation` envelope (`purpose=historical-scanner-activation`, `release_authorization=false`).
4. Future changes to any of the 16 `PROTECTED_PATHS` require a recovery-key-signed `promotion` proof in `vars.GITLEAKS_HISTORICAL_PROMOTION_JSON`. Even when enrolled, `independent_review` stays `false`, `reuse` stays `UNKNOWN`, and release/AWS authorization remains separate.

## Protected merge and post-merge release evidence

Only after owner approval and all required checks:

```bash
FINAL_PR_SHA=$(gh pr view 73 --repo sufiyannadeem/cloudforge-ai --json headRefOid --jq .headRefOid)
gh pr merge 73 --repo sufiyannadeem/cloudforge-ai --merge --match-head-commit "$FINAL_PR_SHA"
```

Main merge SHA is a new authorization subject. Renew the main closure under the current contract, or activate an explicitly approved durable migration. Verify main CI/Security and SonarCloud; do not infer them from PR success.

Consolidated, semantic and release workflows already enforce same-repository/SHA/workflow/attempt evidence in sequence. After reviewing the current protected environments and acquisition/cost approvals, run hosted verification once for the final main source. Do not dispatch publication until exact current semantic verification, all real native/PostgreSQL tests and release approval are present:

```bash
gh workflow run consolidated-release-verification.yml --repo sufiyannadeem/cloudforge-ai --ref main -f runner_profile=hosted
# Set the actual successful run ID/attempt after inspecting jobs; never use stale evidence.
: "${INTEGRATION_RUN_ID:?Set verified same-SHA integration run ID}"
gh workflow run semantic-release-verification.yml --repo sufiyannadeem/cloudforge-ai --ref main -f operation=prepare -f runner_profile=hosted -f integration_run_id="$INTEGRATION_RUN_ID" -f integration_run_attempt=1
```

Preparation is not semantic verification. Candidate approval, verification and GHCR publication are further explicit gates; use current workflow input schemas after real evidence exists. No guessed IDs, fake passing receipts or blanket dispatch sequence. The historical controller handoff requires separately authenticated controller artifacts; an application-only contract cannot authorize Argo controllers. AWS remains NO-GO until actual runtime/controller trust and quota/capacity/saved-plan/cost gates pass. No AWS commands are authorized here.

## Final integrated review ordering

The private final package supersedes the earlier generic sequence: verify package hashes/final SHA; approve enumerated scope; owner-sign and validate the current-contract short-lived closure; publish it preserving every entry; apply only approved fresh settings payloads (`batch-15-1-main-checks.PROPOSED.json`); push without force; observe exact-head PR checks; run approved hosted verification subject to unchanged environment restrictions. Protected merge and subsequent main-SHA authorization remain explicit gates. Prior-commit renewals cannot authorize any later source commit.

Durable activation remains disabled until genuine custody enrollment and explicit owner approval. Rollback revokes new historical authority and returns to strict exact-SHA checks, preserves mandatory/no-bypass controls and uses protected revert commits, never rewritten history or broad suppressions.
