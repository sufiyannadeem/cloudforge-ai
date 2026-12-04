> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch11.9 continuation — APK01 results and inactive solo closure

## Actual acquisition result

**Bootstrap authenticated; APK01 downloaded/native-signature verified, but final exact-plan acceptance DENIED. No installation, builds, APK02, hosted dispatch, AWS calls, real credential changes, paid usage, commits or pushes. All four capabilities and existing gates remain intact.**

- Official standalone `apk-tools-static3.0.9-r0`:2,225,910-byte APK; complete bootstrap transfer2,325,589 bytes /2.998seconds, within25MiB/300s. Official Alpine HTTPS key matched retained SHA256; signed index and package control signature verified with OpenSSL; control checksum matched signed snapshot; signed compressed payload SHA256 matched. Native self-verification also passed after authentication.
- Verifier SHA256 `9de54b4e3ea869a999842e716c9342e1b359566b161879d5002b715ed1c3a2f3`; APK archive SHA256 `0a1a0682375f66a83b7b903f6e4638ccfe312547d50d336b5f2be9fc391281be`. ELF inspection before execution found x86-64 static code with no interpreter/DT_NEEDED libraries; no external runtime dependency resolution required. Embedded OpenSSL3.5.9 was subsequently observed. This is authenticated publisher content/runtime inspection, not a full dependency SBOM or vulnerability-free scanner claim. Vendor legacy RSA/SHA1 signatures/control checksums and signed SHA256 payload hashes are recorded distinctly; no SHA1 value was represented as an artifact SHA256.
- Publisher trust anchor: exact official `alpinelinux.org` key over system-CA-verified HTTPS, cross-checked with retained key and immutable signed index snapshot. This is not an independent human review or owner signing identity. Fresh authoritative Alpine security metadata listed no newer apk-tools fix than the selected version; no broad audit or scanner waiver occurred.
- APK01 exact original plan SHA256 `ace20c62f5478b700a84a0064f589c7b7634bee613739d0a8f31cfd6da252f28`: **80/80 downloads and native signature checks;524,269,850 bytes;180.331seconds**. Private0700 staging, verified0400 payloads, sufficient local disk, no ambient application/cloud credentials/proxy/config, no redirects, exact HTTP sizes and600s hard wall limit. Native `verify`/`index` only; no APK scripts/install operations.
- Final snapshot identity check rejected7 packages whose signed native architecture is `noarch`, while the original plan says `x86_64`: autoconf, automake, bsd-compat-headers, build-base, busybox-binsh, ca-certificates-bundle, fortify-headers. Their names/versions/control checksums/sizes match. Raw failure and per-package SHA256 observations are retained. **No normalization, automatic approval, re-download or accepted executable lock resulted.**

Exact evidence: `deploy/readiness/batch-11-9-apk-bootstrap.json`, `deploy/readiness/batch-11-9-apk01-result.json`. Private cache `/tmp/cloudforge-apk01-e1l6qoze/files`; raw native log/index/original failure/derived pins in its parent. Bootstrap verifier/archive/proofs in `/tmp/cloudforge-apk-bootstrap-6e2tb4tz`. These temporary paths need existing owner-controlled private retention before reboot/cleanup; no new storage service or publication was used.

Minimal demonstrated source correction: staging helper permits explicitly declared `noarch` as well as x86_64, but still compares exact architecture per approved plan. The original x86_64 plan **continues to reject** these payloads. Unknown architectures remain denied. Review-only corrected plan changes only those7 architecture declarations plus revision provenance; all80 names/versions/control checksums/sizes/URLs and all limits remain fixed. Original plan file/hash unchanged.

Corrected proposal `deploy/readiness/batch-11-9-staging-plans/apk-01-noarch.PROPOSED.json` SHA256 **`2899f0cbf8e53681ed53ed57529e50c04efcd1868f0246d237d39909f5cab276`**. It is unapproved. After separate owner review/authorization, offline-only revalidation of the retained cache can use:

```bash
python3 scripts/ci/prepare-input-staging.py hash-apks \
  --plan deploy/readiness/batch-11-9-staging-plans/apk-01-noarch.PROPOSED.json \
  --directory /tmp/cloudforge-apk01-e1l6qoze/files \
  --native-index /tmp/cloudforge-apk01-e1l6qoze/native-index.tar.gz \
  --output /tmp/cloudforge-apk01-e1l6qoze/reviewed-architecture-raw-pins.json
```

Do not run that under the old plan's authorization. Result remains a raw hash receipt, not automatic publisher/release approval. No further downloads are necessary for that check.

## Dedicated solo proposal — inactive

Prepared `deploy/readiness/solo-credential-closure.PROPOSED.json` and isolated offline validator `scripts/review-solo-credential-closure.py`. **No loader, service route, workflow, Dockerfile or mandatory gate was wired to it.** No actual owner enrollment, key, attestation, revocation state, checkpoint or credential-operation evidence was fabricated.

The proposal explicitly identifies **owner attestation, independent_review=false**. Enterprise independent-review enrollment/credential closure/approval/witness requirements are unchanged and remain unavailable for a completely solo owner. Public publisher authentication does not create an independent reviewer. Owner-confirmed $0 billing/budgets and AGPL selection are recorded as owner statements, not invented API verification. AGPL selection is now confirmed in the existing compliance inventory; actual Corresponding Source/source-offer fulfillment remains pending the genuine build and publication authorization.

Solo restrictions remain one project/namespace, synthetic data only, no customer credentials/external AI, at most4days, exact image/source/scope, bounded authenticated teardown, fresh revocation and protected$50reserve. Neither mode may accept KSV/image/authentication vulnerabilities or new/undispositioned findings.

Required actual closure:

- All six distinct existing HMAC signer/verifier pairs, frontend session/CSRF secret and every reused alias must be rotated under separate maintenance authorization. Both ends, all replicas/revisions and every current/historical consumer must be covered. Historical reuse remains **UNKNOWN**, exposure assumed; no invented non-reuse assertion. Replacement reuse across projects/unrelated signing pairs is denied; sharing within the intended HMAC caller/verifier pair remains necessary.
- Actual legacy trust/version/bearer revocation, complete authoritative consumer/account inventories and session invalidation for every account including inactive accounts. Quiesce issuance and verify completed revokes. Missing/unknown consumers, failures or retained legacy trust block closure.
- Fresh automated actual endpoint rejection of old bearer/key/cookie/CSRF and positive replacement authentication, preserving project/role/application gates. Synthetic fixtures or config503 cannot establish closure. Require all7 credential categories, all consumers/accounts, raw operation/test evidence and an authenticated execution verifier; arbitrary PASS JSON or an owner's signature alone is insufficient.
- Signed actual scoped owner enrollment/attestation binds exact catalog/raw reports/source/scope/project/restrictions, all6 evidence categories, receipt ID and<=24h expiry inside the4day window. All hashes/path bounds are checked; new findings and genuine KSV findings deny. No original idempotency or public-fingerprint fields/values changed.
- Existing protected local ledger checkpoint/sequence/previous hash provides tamper evidence; actual append must be atomic/recoverable. Offline review does not append, consume, authorize or execute anything. Fresh authenticated revocation<=30s and automated proof<=300s are rechecked; changed files/reports/checkpoint/authority deny. The local ledger is **not independent custody or protection against privileged-owner rollback**.

Missing actual enrollment/evidence/revocation/checkpoint adapters default-deny. Adapters must authenticate actual operations/tests; they are protected operator dependencies, never caller-selected. Tests provide explicitly synthetic adapters only. No live operations were attempted. Existing enterprise raw-history gate remains unchanged; portfolio activation/integration requires separate owner review after actual evidence, not bypassing failed CI.

## Focused results and exact owner actions

**64 focused tests passed**, no skips (`/tmp/119-continuation-tests-final.log`), covering solo policy, staging, existing strict closure and enterprise disposition checks. Includes missing/forged enrollment/evidence, false independence, unknown findings, KSV scope, source/project/expiry, all-consumer/session/category coverage, stale proof/revocation, replay, during-verification tampering, noarch exactness and wrong-architecture denial. No test results substitute for actual authentication acceptance. `git diff --check` passed.

1. **Review/authorize the corrected noarch plan hash above for offline cached-payload revalidation only.** No new payload download, installation or APK02 authorization requested. Until then, APK01 batch acceptance remains denied.
2. **Review the inactive solo policy.** Select the actual single project/four-day window/teardown scope and actual owner identity/key binding; approve a later narrowly scoped portfolio integration only after authenticated adapters and real evidence exist. No independent reviewer is required for this proposed owner-attested solo path; it never satisfies enterprise independence.
3. **Separately authorize owner-only real credential maintenance when ready**, following accepted `BATCH_11_8_PHASE3A_STRICT_CLOSURE.md` exact consumer/session procedures. Do not perform it now. Produce genuine complete raw evidence and signed owner attestation; owner signatures do not make unverified operations true. Keep execution denied until all gates and genuine vulnerability remediation pass.
4. Preserve the private caches/proofs locally before temporary storage disappears. Corresponding Source/source-offer, remaining source/vendor acquisition, reproducible builds, current harness/API acceptance and KSV remediation remain later separately authorized prerequisites. No additional account, paid upgrade or fabricated reviewer is requested.

Changed repository files: `scripts/ci/prepare-input-staging.py`; `tests/test_input_staging_preparation.py`; `scripts/review-solo-credential-closure.py`; `tests/test_solo_credential_closure_review.py`; `deploy/readiness/solo-credential-closure.PROPOSED.json`; `deploy/readiness/batch-11-9-apk-bootstrap.json`; `deploy/readiness/batch-11-9-apk01-result.json`; `deploy/readiness/batch-11-9-staging-plans/apk-01-noarch.PROPOSED.json`; `deploy/readiness/redis-agpl-compliance.PROPOSED.json`; this report. All prior uncommitted work preserved. Payloads remain outside the repository; nothing published.
