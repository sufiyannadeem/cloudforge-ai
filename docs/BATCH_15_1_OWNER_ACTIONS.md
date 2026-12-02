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

Review BATCH_15_1_HISTORICAL_DISPOSITIONS_PROPOSAL.md. The durable model is deliberately inactive. Any settings change needs an exact fresh ruleset/settings diff for owner review; read/modify/write must preserve all existing restrictions and no bypass. Validate trusted PR check association before adding required contexts. Enforce native skip prevention and SonarCloud/trusted verification without removing mandatory CI or Security. Two exact inactive payloads are prepared under deploy/github: batch-15-1-main-checks.PROPOSED.json preserves every current main rule and adds the observed trusted verifier (Actions app 15368) and SonarCloud (app 12526); batch-15-1-native-skip.PROPOSED.json proposes a separate all-branch, no-bypass native-directive rejection rule. Both checks were observed on c14b4a2; SonarCloud passed. These JSON files do not change settings by existing in Git.

After explicit settings approval, re-fetch main ruleset 24049172 and confirm no concurrent changes against the saved audit. Reconcile any difference before applying; the API has no atomic version guard. Then the owner may run:

```bash
cd /home/nadeem-sufiyan/Projects/cloudforge-reconciliation
gh api --method PUT repos/sufiyannadeem/cloudforge-ai/rulesets/24049172 --input deploy/github/batch-15-1-main-checks.PROPOSED.json
gh api --method POST repos/sufiyannadeem/cloudforge-ai/rulesets --input deploy/github/batch-15-1-native-skip.PROPOSED.json
```

Do not repeat POST blindly; inspect existing rulesets first. Validate rule support and a negative skip-directive PR/update before claiming enforcement. All-branch scope intentionally includes main, feature, dependabot and temporary branches; owner must approve that scope. Existing two aggregate requirements and no-bypass restrictions are preserved.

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

The private final package supersedes the earlier generic sequence: verify package hashes/final SHA; approve enumerated scope; owner-sign and validate the current-contract short-lived closure; publish it preserving every entry; apply only approved fresh settings payloads; push without force; observe exact-head PR checks; run approved hosted verification subject to unchanged environment restrictions. Protected merge and subsequent main-SHA authorization remain explicit gates. The 6eb7a87 renewal cannot authorize any later source commit.

Durable design approval is not activation. The production evaluator and external monotonic revocation custody are not enrolled. Rollback revokes new historical authority and returns to strict exact-SHA checks, preserves mandatory/no-bypass controls and uses protected revert commits, never rewritten history or broad suppressions.
