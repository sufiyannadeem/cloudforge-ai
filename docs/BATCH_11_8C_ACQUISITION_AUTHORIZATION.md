> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.8C — external closure and acquisition authorization

**NO-GO for acquisition or execution.** Source integration is unactivated. Existing work, all four capabilities, enterprise independence, separate portfolio governance, mandatory gates and AWS Free Plan/$0/$50 reserve constraints are preserved. No real credential operation, artifact pull, workflow dispatch or AWS operation occurred. This report extends the authoritative 11.8B handover; it does not replace its remaining blockers.

## Verified dependency result

Bounded public metadata only, 2026-11-26. [Alpine v3.23 authoritative security database](https://secdb.alpinelinux.org/v3.23/main.json) identifies these fixed package versions:

| Existing match | Alpine fixed version |
|---|---|
| CVE-2026-107496, CVE-2026-88822, CVE-2026-88823, CVE-2026-95691, CVE-2026-95692 | openssl 3.5.9-r1 |
| CVE-2026-4738 | zlib 1.4-r0 |

Redis 8.6.8-alpine is still the previously affected payload: amd64 `sha256:560c2beb31bcae27bd07dd8579229eb31f38f44627bd9d6eb8debf005b50beb0`; index `sha256:91c71f9ea78fa3fe268ff832a985c48e592244f707993773f8b3e1b244ac1137`. Its 34,753,555 compressed layer bytes were not downloaded. Package fixes do not prove this image contains them.

Evaluated the [official Redis image definition](https://github.com/docker-library/official-images/blob/master/library/redis), source commit `ed4d6d8916de1896189be3b45569c7abc3c47525`, and alternative 8.6.8-trixie registry manifest/SPDX/provenance. Alternative amd64 `sha256:79d07e7fc279589edd26338752a1b7aba5c83a9580e0f58a2afadfcba2762c00`, index `sha256:fa066aacdbdca15b843799d30e0d7d210054ad6ed25646a6311f7ffe18dbe49a`, compressed layers 53,627,380 bytes. Dockerfile enables TLS. SPDX lists libssl3t64 3.5.9-1~deb13u1, zlib1g 1:1.3.dfsg+really1.3.1-1+deb13u1 and libc6 2.41-12+deb13u5. Bounded [OSV](https://osv.dev/) queries (111 binary/origin queries) returned 94 distinct advisory metadata entries, including the five OpenSSL identifiers. These are **metadata matches, not 94 confirmed exploitable vulnerabilities**, and not a complete scan. Distribution versions cannot be compared to Alpine fixed versions. Neither publisher authentication nor dependency clearance is established; alternative remains unselected.

The finite alternative is a separately reviewed hardened build of authenticated Redis 8.6.8 source with an immutable Alpine dependency snapshot containing at least the fixed versions above. It requires pinned builder/runtime/source, complete signed APK dependency closure with hashes/sizes/licenses, no-network build, two reproducibility results, actual SBOM/all-severity scans, source provenance and an honestly identified build publisher signature. Source archive checksum alone is not independent publisher trust. Do not use floating `apk upgrade`, counterfeit the upstream signature or disable modules without Argo compatibility proof. No build recipe was implemented while these inputs remain missing. Redis license selection and every linked dependency license still require review. Existing Redis source-fix reconciliation is preserved; dependency clearance remains open.

Machine-readable observations, response hashes and unresolved build inputs: `deploy/readiness/batch-11-8c-evidence.json`. Raw bounded metadata cache: `/tmp/118c-metadata` (temporary, not durable publisher evidence). No new scanner report or clean-image claim was created.

## Necessary source changes

- Split deferred publisher-validation receipts and generated schema/render approval from acquisition **inputs** in `ci/controller-acquisition.json`. Missing trust keys/root snapshots remain required inputs. Status remains blocked; activation false. Quarantine never authenticates publishers or approves derived execution. No completed executable lock/hash exists.
- Added opt-in `HistoricalDispositionGate` and protected approval-service wiring. Default raw gate remains strict. A real independently signed policy must bind exact catalog, source/repository/workflow/run/attempt/scope, both raw report hashes, eight exact GL/PF IDs, expiry, enrolled reviewer and fresh authenticated revocation. Historical credentials additionally require the existing six actual remediation-evidence hashes and independently signed closure. Protected exported source blobs preserve clean-host verification without Git.
- Raw Gitleaks bytes and exit 1 remain intact. The separately attested policy/closure hashes must be bound in the hosted evidence index. Changed/new/undispositioned records, exit errors, missing closure, invalid source evidence, revoked/stale authority and all genuine Trivy/KSV findings deny. No policy/configuration/enrollment was activated. Existing workflow gates were not modified or declared passed.

## One ordered owner checklist

Commands below are future owner actions, not executed authorization. Use existing genuine identities/custodians; no additional accounts are required. If independence or zero-billable hosted entitlement is unavailable, stop.

1. **Choose dependency path; freeze complete public input pins.** Prefer an official updated image only after its authenticated publisher evidence and actual scans clear every applicable finding. Otherwise authorize review of the hardened-build input set described above. Supply immutable URLs, SHA256, compressed bytes, license selection and publisher material for every source/APK/tool/image; do not approve the present blocked lock. Keep existing Argo CD 3.6.3/chart 10.20.0 and Rollouts 1.10.2 candidates conditional on fresh verification. Runtime image still needs exact reviewed security-runtime source, compatible OpenSSL/cosign runtime dependencies, immutable base, SBOM/scans/provenance/signature. No fabricated runtime digest.

2. **Enroll chart and Sigstore public trust independently.** In a private review directory (`umask 077; mkdir -m 700 "$REVIEW_DIR"`), obtain actual chart signing public key through authenticated upstream plus an independent channel. Preserve expected public fingerprint `2B8F22F57260EFA67BE1C5824B11F800CD9D2252`. Run:

   ```bash
   gpg --show-keys --with-colons "$CHART_PUBLIC_KEY"
   gpg --dearmor --output "$REVIEW_DIR/chart-keyring.gpg" "$CHART_PUBLIC_KEY"
   sha256sum "$CHART_PUBLIC_KEY" "$REVIEW_DIR/chart-keyring.gpg" "$TRUSTED_ROOT"
   # Only after separately authorized quarantine:
   helm verify "$CHART_ARCHIVE" --keyring "$REVIEW_DIR/chart-keyring.gpg"
   cosign verify-blob --bundle "$BUNDLE" --trusted-root "$TRUSTED_ROOT" \
     --certificate-identity "$EXPECTED_IDENTITY" \
     --certificate-oidc-issuer "$EXPECTED_ISSUER" "$STATEMENT"
   ```

   Pin tool versions/hashes, chart key bytes/fingerprint, authenticated Sigstore root snapshot, exact issuer/workflow identities, subject index and amd64 membership, source commit/tag and builder parameters. Generic SLSA generator identity or registry checksums alone are insufficient. Independently verify certificate/transparency/provenance evidence; no insecure/ignore options. The cosign flags above are supported by cached help, but no real verification succeeded here. Missing signatures/proof keep the image blocked.

3. **Enroll actual authorization, revocation and custody.** Supply only public keys/certificates, authenticated issuer/subject IDs, key hashes, signed enrollment statements, scope/source and custody records. Enterprise enrollment uses the exact `verify_enrollment` schema in `services/security-runtime/approval_service.py`: independent-reviewer, actual issuer/subject/reviewer ID, scope, key hash, issued/expiry (24h maximum), truthfully verified independence. The owner cannot enroll themselves as an independent enterprise reviewer. Portfolio enrollment uses `PortfolioBoundary.authenticate` in `portfolio_reconciliation.py`: portfolio-owner / solo-portfolio-demo, actual owner issuer/subject/ID, source/scope/restrictions/key hashes, at most four days; synthetic data, no customer credentials/external AI and $50 reserve remain mandatory. Neither profile authorizes failed gates.

   Existing authorized signer can canonicalize/sign a reviewed public statement as follows; never copy/upload/log the private key. Non-exportable signers must use their existing signing interface, not export keys:

   ```bash
   python3 - "$STATEMENT_JSON" "$CANONICAL_JSON" <<'PY'
   import json, sys
   from pathlib import Path
   obj=json.loads(Path(sys.argv[1]).read_bytes())
   with open(sys.argv[2], 'xb') as out:
       out.write(json.dumps(obj,sort_keys=True,separators=(',',':'),allow_nan=False).encode())
   PY
   openssl dgst -sha256 -sign "$EXISTING_AUTHORITY_KEY" -out "$SIGNATURE" "$CANONICAL_JSON"
   sha256sum "$AUTHORITY_PUBLIC_KEY" "$REVIEWER_PUBLIC_KEY"
   ```

   Match existing envelope encoding (hex signatures where specified); signer commands alone do not authenticate identity or prove independence. Use `SignedRevocations` in `reconciliation_adapters.py` for exact signed issuer/source/scope/sequence/revocation fields. Enroll/pin its public authority; continuously refresh authenticated monotonic cumulative checkpoints outside admission (maximum age 30 seconds). Never fabricate an empty revocation list. Witness custody must be outside application/control/backup custody with authenticated restore and anti-rollback evidence; use an existing genuine independent custodian, otherwise enterprise stays denied. Portfolio local-ledger privileged rollback limitation remains explicit, not enterprise-equivalent independence.

4. **Finish harness and input lock, then authorize quarantine only.** Existing current-patch proposal is Kubernetes 1.35.11 with kind 0.33.0; prior official kind node tag returned 404. Reconfirm current patch at freeze, then pin authenticated matching node/build inputs, every dependency/image/binary checksum/size/license. Do not substitute older 1.35.8 or an API-only mock. Strict built-in OpenAPI and exact Argo/Rollouts CRD source are authenticated input pins. Strict generated schemas, complete render graph and publisher-verification result receipts are separately approved outputs after acquisition, not prerequisites requiring already-acquired outputs. Include generated ReplicaSets/Pods/Services/AnalysisRuns, status/scale/defaulting/deletion, signed parent UIDs, all seven lifecycle paths and recovery/revocation API acceptance in the real harness.

   Read protected environment configuration before any changes:

   ```bash
   gh api "repos/$REPO/environments/release-verification"
   sha256sum ci/integration-acquisition.json ci/controller-acquisition.json
   python3 - <<'PY'
   import json, runpy
   runpy.run_path('scripts/ci/controller-acquisition.py')['validate'](reconciliation/artifact-catalog.json) (historical input `
       json.load(open('ci/controller-acquisition.json'`; instance retained privately)))
   PY
   ```

   Validator **currently rejects** the blocked lock. Base lock must remain `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`. After complete review only, bind both exact lock hashes in existing protected `release-verification` environment variables, including `CI_ACQUISITION_LOCK_SHA256` and `CI_CONTROLLER_ACQUISITION_LOCK_SHA256`. Existing approval flags are `CI_ACQUISITION_APPROVED`, `CI_CONTROLLER_ACQUISITION_APPROVED` and the independently verified entitlement flag `CI_CONTROLLER_ZERO_CASH_VERIFIED`; leave all disabled now. After later explicit approval, the exact hash-setting command is `gh variable set CI_CONTROLLER_ACQUISITION_LOCK_SHA256 --repo "$REPO" --env release-verification --body "$REVIEWED_CONTROLLER_LOCK_SHA256"` (likewise base hash). Retain required reviewers, prevent self-review, restrict deployment branches and administrator bypass. Preserve existing workflow/token permissions and mandatory aggregator. Verify included runner/artifact entitlement and zero billable usage first; if account settings cannot guarantee $0, stop. No approval-true variable or dispatch command is authorized now. Source must be immutable and independently reviewed; this dirty working tree is not a release revision.

   Current 55-object known deduplicated subtotal: **765,172,385 bytes (729.73 MiB)**. Full acquisition size remains UNKNOWN; selected Redis/runtime/current-patch harness/trust/build inputs are missing. Debian alternative adds 53,627,380 compressed layer bytes only if later selected; it is not selected. Existing bounds: 300 MiB/object, 2 GiB total, 256 objects; any excess requires review. Quarantine cap 15 runner minutes; proposed API stage cap 45 minutes including 5 cleanup (25–40 expected, unmeasured). Additional staged ceiling 60 minutes, excluding existing mandatory CI jobs. No reliable total charge can be asserted until complete lock and hosted entitlement exist. Quarantine receipts retain one day and do not imply publisher approval.

5. **Close credentials and enroll exact disposition evidence separately.** Authorize owner-only rotation/revocation/session invalidation using accepted `BATCH_11_8_PHASE3A_STRICT_CLOSURE.md` operations; no keys generated or changed here. GL-1–4 reuse remains UNKNOWN and exposure unresolved. GL-5/6 idempotency fields and PF-1/2 public fingerprints retain original values. Export the catalog's exact historical Git blob and original inventory to protected files using `git show COMMIT:PATH > "$OUTPUT"` / `cp --no-clobber`; check catalog SHA256 before enrollment. Exact non-secret source export commands (do not export GL-1–4 secret material):

   ```bash
   git show 923d1528d0c74cf62844383ae57999f4015c109f:services/aiops-service/app/test_remediation_lifecycle.py > "$REVIEW_DIR/idempotency-source.py"
   cp --no-clobber deploy/readiness/supplemental-acquisition-inventory.json "$REVIEW_DIR/public-inventory.json"
   sha256sum "$REVIEW_DIR/idempotency-source.py" "$REVIEW_DIR/public-inventory.json"
   ```

   Original inventory must hash to `f0f03a33808c81d5a3e299063c6cdc13774b391cd5a08c8eced3c27da38a88d3`; historical source must match the catalog's evidence hash. Supply `source_evidence_file` mapping `commit:path` (or `worktree:path`) to protected exported files, never arbitrary caller source. No repository history changes.

   Review the existing eight-ID catalog plus actual six-artifact remediation closure. A real independent reviewer signs the run/source/report-specific disposition policy; install no policy until review. Configure protected `credential_dispositions` only with actual trust/catalog/policy/closure/source-evidence paths and pinned revocation authority. Future hosted producer must preserve raw exit 1/report artifacts and separately attest disposition evaluation with policy AND closure hashes. A fresh run must honestly attest this separate evaluation; never relabel old failed CI successful. Existing raw-zero gate remains mandatory until this explicit producer/gate integration is separately reviewed. Source support here does not activate exceptions or close historical exposure.

6. **Subsequent acceptance, in order.** Authorize bounded authenticated input quarantine; authenticate publishers; independently approve derived schema/render/build outputs; run unsuppressed image/history/all-severity gates; authorize isolated hosted real-API lifecycle/adversarial/recovery acceptance; only then review controller/admission/observer/revocation deployment wiring and genuine least-privilege KSV remediation. Do not remove shared rights before replacement is proven. KSV-0056 High / KSV-0048 Medium remain blockers without risk acceptance. Preserve application approvals, mTLS/CNI/image signing, anti-replay and separate governance. Live TLS rotation/identity, Argo SSO, restricted connectivity and CMK recovery remain later acceptance blockers. AWS/production execution require separate future review and remain denied.

## Validation and exact changes

**113 focused tests passed** (`/tmp/118c-targeted-final.log`): new disposition positive/negative cases, strict credential closure, 11.8B evidence gates, reconciliation and controller acquisition. Tests cover forged/self approval, new findings even with re-signed hashes, missing rotation, revocation/staleness, wrong scope, KSV denial, source mutation, scanner exit errors and hosted index binding. Synthetic keys/fixtures prove offline behavior only; no genuine enrollment, scan, publisher, controller or API acceptance is implied. `git diff --check` passes.

Changed in this batch only (all prior dirty work preserved):

- `ci/controller-acquisition.json`
- `deploy/readiness/batch-11-8c-evidence.json`
- `scripts/review-scanner-dispositions.py`
- `services/security-runtime/approval_service.py`
- `services/security-runtime/raw_security_evidence.py`
- `services/security-runtime/Dockerfile`
- `tests/test_batch_11_8c_dispositions.py`
- `docs/BATCH_11_8C_ACQUISITION_AUTHORIZATION.md`

**Exact next authorization:** owner review of the patched Redis build-input path and genuine public publisher/identity/revocation/witness enrollment inputs. This is not artifact-acquisition approval. Once those inputs produce a complete validated lock, request one bounded $0 protected hosted quarantine/verification authorization; credential maintenance and real API acceptance remain separately authorized later steps.
