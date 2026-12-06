> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch11.9 — owner checklist and separately authorized staging

**No payload staging/build/hosted execution authorized or performed.** Existing executable acquisition lock stays denied. No gates, permissions, credentials, accounts, AWS resources, history or repository settings changed. All four capabilities, separate governance, $0 out-of-pocket and $50 protected AWS reserve remain required.

## 1. Confirm license, public trust and the actual account prerequisites

- **Owner:** confirm AGPLv3 as the Redis build's license selection. Prepared `deploy/readiness/redis-agpl-compliance.PROPOSED.json` binds exact Redis8.6.8/four module commits, existing license text and85 Alpine source-recipe references. It is an incomplete Corresponding Source checklist, not source delivery. Actual sources/vendor pins/notices and image/source-bundle digests must come from acquisition/build results, never placeholders. Retain all original notices and per-file exceptions; include patches with change notices, bundled/linked/covered module/vendor sources, actual build/install scripts and locks. Check actual conveyed runtime package licenses separately from build-only compiler/system-library exceptions. Do not automatically relicense independent Redis clients or claim a portfolio exemption.
- **Owner:** choose the existing public repository/release location for the eventual no-charge exact Corresponding Source bundle and prominent modified-program network source offer. No publication now. Before conveying binaries, satisfy the chosen [AGPL6(d) source-access route](https://www.gnu.org/licenses/agpl-3.0.html); before modified network operation, verify the section13 opportunity reaches covered remote users. Source must remain available with distributed versions, without private credentials or unpacking restrictions. Prove source bundle→image digest linkage and offer accessibility. A README placeholder or this license proposal does not fulfill that obligation. No new hosting service/account is necessary.
- **Owner:** authenticate the already retrieved public chart key and Alpine key via an authenticated independent upstream channel; approve exact bytes and verifier tool hashes. This public trust check does not require inventing an enterprise reviewer. Use the existing Sigstore root/chain, with genuinely authenticated bootstrap and persisted rollback floors; no download refresh while current metadata is valid. Timestamp expiry is2026-12-03 07:21:51UTC; root expiry2027-04-22. Refresh only expiring/stale verification material before actual verification, then review its new hashes and root rotations. Do not edit old evidence to appear fresh.

Exact local public-material checks (no payload/network operation):

```bash
PUB=deploy/readiness/batch-11-8d-inputs
sha256sum "$PUB/chart-key.asc" "$PUB/alpine-signing-key.pem" "$PUB/sigstore-root.json" "$PUB/sigstore-trusted-root.json"
gpg --batch --no-options --show-keys --with-colons "$PUB/chart-key.asc"
python3 - <<'PY'
import datetime,json
from pathlib import Path
for n in ['sigstore-root.json','sigstore-timestamp.json','sigstore-snapshot.json','sigstore-targets.json']:
    expires=json.loads((Path('deploy/readiness/batch-11-8d-inputs')/n).read_bytes())['signed']['expires']
    assert datetime.datetime.now(datetime.timezone.utc)<datetime.datetime.fromisoformat(expires.replace('Z','+00:00')),n
    print(n,expires)
PY
```

Expected SHA256s: chart key `36366596211a1587d018be5b178687799cb2edfc3e3e3c6ccd661b33fc6305ca`; Alpine key `207e4696d3c05f7cb05966aee557307151f1f00217af4143c1bcaf33b8df733f`; TUFroot `27aea7e372aa7864065174f0661784fcf8b0e28b1dbfebeada31a0f1fb19167f`; trusted-root target `6494e21ea73fa7ee769f85f57d5a3e6a08725eae1e38c755fc3517c9e6bc0b66`. Compare the chart fingerprint against the preserved original inventory/upstream channel. Existing11.8D conditional TUF/index signature checks do not constitute bootstrap enrollment.

After separately authorized acquisition only, verify chart and Sigstore artifacts using existing tools:

```bash
gpg --dearmor --output "$PRIVATE_REVIEW/chart-keyring.gpg" "$PUB/chart-key.asc"
helm verify "$CHART_ARCHIVE" --keyring "$PRIVATE_REVIEW/chart-keyring.gpg"
cosign verify-blob --bundle "$PUBLISHER_BUNDLE" --trusted-root "$PUB/sigstore-trusted-root.json" \
  --certificate-identity "$EXACT_APPROVED_PUBLISHER_IDENTITY" \
  --certificate-oidc-issuer "$EXACT_APPROVED_ISSUER" "$SIGNED_STATEMENT"
```

Require exact index/platform/source/builder/workflow/subject bindings and certificate/transparency/provenance verification. No generic generator identity or ignore flags. Real signature absence or mismatch remains a blocker.

**Actual read-only GitHub results,2026-11-27:** `sufiyannadeem/cloudforge-ai` is **public**; authenticated identity is the owner. `release-verification` exists, permits only `main`, and disallows administrator bypass. Its sole reviewer is the owner and `prevent_self_review=false`. Collaborators list contains only the owner. Active main ruleset has no bypass actors; strict required `Security Gate` and `All CI Checks Passed` checks; PR approving-review count0. Default workflow token is read-only and cannot approve PRs. Account Actions settings allow all actions and do not globally require SHA pinning; preserve existing workflow pins, and review repository-policy strengthening separately. These facts do not prove enterprise independence. Detailed read evidence: `deploy/readiness/batch-11-9-github-readonly.json`.

Billing GET was denied404/missing `user` scope. **No scope expansion or credential change attempted.** Owner must inspect existing Billing/usage/budgets UI for included storage/cache/log usage, retention and enforceable zero paid usage. Public standard-Linux runner compute is eligible for free execution; [that fact is not account-specific storage/budget verification](https://docs.github.com/en/billing/concepts/product-billing/github-actions). Keep larger/paid runners and upgrades disabled. The public repository removes the earlier hypothetical private-Free environment restriction; actual independent reviewer availability is still absent. Read-only recheck commands, if needed:

```bash
gh api repos/sufiyannadeem/cloudforge-ai/environments/release-verification
gh api repos/sufiyannadeem/cloudforge-ai/environments/release-verification/deployment-branch-policies
gh api repos/sufiyannadeem/cloudforge-ai/rulesets/24049172
gh api users/sufiyannadeem/settings/billing/usage/summary
```

The last command remains permission-limited; prefer owner UI confirmation rather than granting broader access for this task. No paid upgrade or visibility change is needed/requested.

## 2. Authorize one input stage at a time, not deployment

| Stage | Payload/object budget | Time/execution boundary |
|---|---|---|
| Public trust/tool bootstrap | Existing public material; native verifier still needs an already trusted absolute path and approved binary/dependency hashes | Owner public enrollment only. No new private key. If trusted native APK verifier is unavailable, stop and separately authorize a verified bootstrap; do not run an unverified downloaded verifier. |
| APK01 | **80 objects;524,269,850 bytes**;500MiB stage cap | Local verification only;600s hard timeout; explicit authorization for exact plan hash |
| APK02 | **53 objects;175,065,030 bytes**;500MiB stage cap | Separate authorization after APK01 receipt;600s hard timeout |
| Redis source |1 archive;<=300MiB ceiling;actual size derived after fetch | Separate source/publisher-binding approval;600s cap;no extraction/execution in download stage |
| Module/toolchain/vendor inputs | Complete exact source/vendor manifests first;each reviewed batch<=2GiB,256 objects,300MiB/object | No floating pip/Cargo resolution or recursive automatic clones. Each populated plan gets separate hash/budget approval. Current total UNKNOWN. |
| Controller/runtime/harness input batches | Existing80-object candidate1,242,500,849 bytes is NOT approved;75 non-obsolete records subtotal864,265,978 bytes;new current harness closure UNKNOWN | Exclude old planning-only kind1.35.8 when proposing executable batches;do not delete prior evidence. Per batch same existing limits;no automatic approval. |
| Reproducible builds | Proposed serialized Redis2×60min;runtime2×20min;inputs preloaded;network-none | Explicit build/hosted approval later. Caps are proposals,not measured completion guarantees;stop on capacity/timeout. No cash authorization. |
| Real API and final verification | Proposed API<=45min;existing hosted-profile configured job-cap sum62min | Later separate hosted approval;combined proposed compute caps267min before vendor preparation/retries. Full runner/storage requirement UNKNOWN. |

Do not combine all inventory into a single2GiB quarantine or silently raise limits. Persist completed verified inputs in an existing owner-controlled private evidence/cache path with disk checks; never upload payloads into Actions artifacts or turn hash receipts into approvals. Unknown archives/vendors may require more independently approved batches, not an unbounded authorization. No automatic retries or reauthorization from a changed plan. Existing workflow checksum receipt retention1day remains; retain hash-bound evidence before expiry. Raw mandatory reports must stay complete, not truncated to save storage. No retention or workflow change here.

**Prepared APK plan hashes:**

- `deploy/readiness/batch-11-9-staging-plans/apk-01.json`: `ace20c62f5478b700a84a0064f589c7b7634bee613739d0a8f31cfd6da252f28`.
- `deploy/readiness/batch-11-9-staging-plans/apk-02.json`: `8c20a5f9b35ace892fe51b6c0b00891cc470c0ccea56f701d2b6571eeba725c0`.

These plans explicitly require approval and permit no package/application execution. The new helper is **offline only**: it prepares plans, checks native-index identity against the signed snapshot and derives raw SHA256 receipts. `publisher_authenticated=false` and `execution_allowed=false` remain in receipts. It cannot fetch, install, approve, update any executable lock or bypass CI. Hashing alone never establishes authenticity.

## 3. Exact APK staging commands — DO NOT RUN before explicit authorization

Prerequisites: owner-approved exact plan hash; authenticated Alpine key/index enrollment; already trusted native `apk` verifier and its complete execution environment; private staging path; sufficient existing disk; no live application/cloud credentials. Native verifier must support `--no-network verify` and v2 `APKINDEX` generation (`apk index --output`); check its pinned help/version before approval. No verifier exists in this checkout, so that public tool pin/environment is a concrete hard prerequisite, not an instruction to download/execute one ad hoc.

Set public parameters to **reviewed values**; do not derive an approval by assigning its hash automatically:

```bash
# Only after authorizing this exact stage;use an absolute,pinned trusted APK path.
PLAN="$PWD/deploy/readiness/batch-11-9-staging-plans/apk-01.json"
APPROVED_PLAN_SHA256=ace20c62f5478b700a84a0064f589c7b7634bee613739d0a8f31cfd6da252f28
# APK=/absolute/already-trusted/apk
# APPROVED_APK_SHA256=<owner-authenticated-verifier-sha256>
# STAGE=/absolute/private/unused/staging-apk-01
```

The following downloads only exact fixed-CDN APK URLs, does not follow redirects, rejects non200/short/oversized bodies and runs only the pre-enrolled verifier. Native `verify` checks package signatures/data; native `index` plus the helper binds name/version/architecture/control checksum/size to the already signed snapshot. `Q1`/legacy signatures are publisher metadata, never substitutes for the newly derived SHA256 pins. Any signature/metadata/tool failure stops and produces no successful receipt. The checksum guard is an operator safeguard for this separately authorized local acquisition, **not enterprise application approval**.

```bash
set -euo pipefail
umask 077
: "${APK:?trusted verifier required}" "${APPROVED_APK_SHA256:?public verifier pin required}" "${STAGE:?private unused path required}"
printf '%s  %s\n' "$APPROVED_PLAN_SHA256" "$PLAN" | sha256sum --check --status
printf '%s  %s\n' "$APPROVED_APK_SHA256" "$APK" | sha256sum --check --status
mkdir -m 700 "$STAGE"
mkdir -m 700 "$STAGE/files" "$STAGE/keys"
cp deploy/readiness/batch-11-8d-inputs/alpine-signing-key.pem \
  "$STAGE/keys/PRIVATE_EMAIL_REDACTED"
printf '%s  %s\n' 207e4696d3c05f7cb05966aee557307151f1f00217af4143c1bcaf33b8df733f \
  "$STAGE/keys/PRIVATE_EMAIL_REDACTED" | sha256sum --check --status
python3 scripts/ci/prepare-input-staging.py list --plan "$PLAN" > "$STAGE/objects.tsv"
timeout --signal=KILL 600s env -i PATH=/usr/bin:/bin STAGE="$STAGE" APK="$APK" \
  bash --noprofile --norc <<'SH'
set -euo pipefail
while IFS=$'\t' read -r filename size url; do
  status=$(curl -q --fail --silent --show-error --proto '=https' \
    --connect-timeout 10 --max-time 120 --max-filesize "$size" \
    --output "$STAGE/files/$filename.partial" --write-out '%{http_code}' "$url")
  test "$status" = 200
  test "$(stat -c %s "$STAGE/files/$filename.partial")" = "$size"
  mv "$STAGE/files/$filename.partial" "$STAGE/files/$filename"
  "$APK" --keys-dir "$STAGE/keys" --no-network verify "$STAGE/files/$filename" >> "$STAGE/native-verification.log" 2>&1
done < "$STAGE/objects.tsv"
"$APK" --keys-dir "$STAGE/keys" --no-network index --output "$STAGE/native-index.tar.gz" "$STAGE/files/"*.apk >> "$STAGE/native-verification.log" 2>&1
SH
python3 scripts/ci/prepare-input-staging.py hash-apks --plan "$PLAN" \
  --directory "$STAGE/files" --native-index "$STAGE/native-index.tar.gz" \
  --output "$STAGE/raw-derived-pins.json"
sha256sum "$PLAN" "$APK" "$STAGE/native-verification.log" "$STAGE/native-index.tar.gz" "$STAGE/raw-derived-pins.json"
```

Do not continue automatically on partial files/timeouts, mutate the plan, use `--allow-untrusted`, install APKs, or execute package scripts. Before using results, review actual native signature/tool/index evidence, hash and retain those raw records and issue the existing protected verification/approval receipt. The raw-derived receipt alone stays untrusted. APK02 requires its separate listed plan/hash and a new unused private path. No mandatory executable lock is edited by this process.

## 4. Source → vendor → builds → API → KSV → release, without circular proof

After separately approving Redis source acquisition and authenticated upstream binding, this exact checksum-bound archive download can learn its actual size (no extraction here):

```bash
# $SOURCE_STAGE must be a new private owner-approved path;no ambient curl config/tokens.
mkdir -m 700 "$SOURCE_STAGE"
timeout --signal=KILL 600s env -i PATH=/usr/bin:/bin SOURCE_STAGE="$SOURCE_STAGE" \
  bash --noprofile --norc <<'SH'
set -euo pipefail
curl -q --fail --proto '=https' --proto-redir '=https' --location --max-redirs 2 \
  --connect-timeout 10 --max-time 120 --max-filesize 314572800 \
  --output "$SOURCE_STAGE/redis-8.6.8.tar.gz" \
  https://github.com/redis/redis/archive/refs/tags/8.6.8.tar.gz
printf '%s  %s\n' decabd6a6b910ee2a3a01286c7dc2c05f544d111388819f55a8ccc5d066eddf9 \
  "$SOURCE_STAGE/redis-8.6.8.tar.gz" | sha256sum --check --status
stat -c %s "$SOURCE_STAGE/redis-8.6.8.tar.gz"
sha256sum "$SOURCE_STAGE/redis-8.6.8.tar.gz"
SH
```

This proves matching pinned bytes, not an unsigned commit's maintainer signature. Missing approved source/publisher binding still denies use. Modules must match the four exact commits in the compliance inventory. **No unbounded recursive Git clone, Cargo fetch or floating pip upgrade command is authorized.** Actual source trees reveal recursive submodules/Cargo.lock/Python requirements. Populate distinct capped vendor manifests, authenticate their publisher/content bindings, approve/fetch them separately, and derive actual hashes/sizes/licenses. Unknown module/vendor/harness hashes remain hard stops until that staging occurs; do not invent an executable complete vendor command now.

Then, in order:

1. Native offline package solve/version/conflict/install_if/ELF acceptance against exact signed snapshot; finalize actual APK and source/vendor pins. Keep fixed OpenSSL/zlib minimums. Raw signature/index receipts and reviewed pins precede any install/build. Input staging does **not** need already generated schemas, build outputs or production approval.
2. Approve exact complete staged-input batches/source revision separately; reproduce Redis and runtime twice, serialized, credential-free/network-none using the11.8D recipe. Preserve official module profile/TLS/protected-mode security. Verify binary/module/library and deterministic OCI equality; produce actual SBOM, unsuppressed scans, licenses/Corresponding Source, honest build provenance and signatures. Any mismatch/vulnerability denies; no trusted-output flag from synthetic tests.
3. Acquire the complete current1.35.11 harness closure. Individual component/OpenAPI pins exist; full kind node remains missing. Do not use old1.35.8 or API-only mocks. Derived schemas/renders are separately reviewed after authenticated CRD/controller inputs, not required before those inputs can be staged.
4. Actual hosted API tests require later explicit authorization, $0/storage proof and protected reviewed source. Test every lifecycle, generated objects/defaulting/status/scale/AnalysisRun, independent observation, fresh revocation, outages/replay/crash/recovery/cross-project denial. Only passing real acceptance can justify minimal permission changes closing KSV-0056/0048. No shared write authority removed/transferred beforehand.
5. **Credential path remains distinct and mandatory:** separately authorize real owner rotation/revocation/session invalidation/all-consumer positive+negative proof; independently verify the existing six-artifact historical closure and exact catalog. Historical reuse stays UNKNOWN. Both raw findings and genuine vulnerabilities remain visible. Reviewed hosted raw-history disposition producer integration is still unactivated; a fresh run must attest raw exit/findings and separate exact disposition evaluation, not retrospectively mark failed CI successful. The local acquisition procedure cannot substitute for any of this.
6. Normal protected source review/required CI must pass before merge/hosted release use. Current main-only environment plus dirty source is not release-ready; do not add an alternate workflow or bypass failed CI. Use genuine independent reviewer enrollment for enterprise protected review and historical-credential closure, including prevent-self-review and adequate actual approving reviews where required; owner performs settings changes only under later authorization. Source/build/image/schema/contract/SBOM/signature/provenance/raw security/hosted gate evidence must bind exact revision/run/attempt/digests. Keep final execution disabled pending genuine approvals and later AWS/live acceptance.

**Governance separation:** solo portfolio can use the existing bounded owner-enrolled policy and local ledger, without inventing enterprise independence or an independent remote witness; its rollback/custody limitations, synthetic-data restrictions, four-day expiry, teardown, revocation and reserve rules remain. Enterprise needs actual independent reviewer/witness custody beyond owner/application control. Existing historical-credential closure independently requires a real reviewer and remains required for both paths; neither portfolio nor enterprise can accept genuine KSV/image vulnerabilities. Currently only owner access is listed, so these independent dependencies cannot be satisfied by the owner. An already existing consenting person/account may be used; no new account or service is required. No enrollment/invitation/contact occurred.

## Result and exact next authorization

- **12 targeted tests passed**, no skips (`/tmp/119-tests.log`); only new helper code tested. Plans exercise limits/identity/URL/path/duplicate denials, native snapshot mismatch, raw-hash non-authentication and missing/extra/size/symlink rejection. `git diff --check` passed. No actual APK/native verifier or build/API acceptance inferred.
- Existing executable lock still denies. No security scan repeated; raw reports/catalog/mandatory workflows unchanged. No payload or real credential was read/generated/changed. Public/account checks were read-only; billing access stayed permission-limited.
- Changed: `scripts/ci/prepare-input-staging.py`; `tests/test_input_staging_preparation.py`; the two files in `deploy/readiness/batch-11-9-staging-plans/`; `deploy/readiness/redis-agpl-compliance.PROPOSED.json`; `deploy/readiness/batch-11-9-github-readonly.json`; this report.

**Owner decision requested:** confirm proposed AGPLv3 and public trust/bootstrap/verifier pins; confirm $0/storage settings. Then explicitly authorize **APK01 only**, exact plan SHA256 `ace20c62f5478b700a84a0064f589c7b7634bee613739d0a8f31cfd6da252f28`,80 objects/524,269,850 bytes/600s, local download+native verification only, contingent on the trusted verifier prerequisites. APK02, source/vendor staging, credentials, builds, hosted API tests, policy/settings changes and release each require their own later authorization. No deployment authorization requested.
