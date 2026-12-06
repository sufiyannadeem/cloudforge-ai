> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.8B — consolidated security and release readiness

2026-11-26. **NO-GO. No acquisition, deployment, credential operation or controller-write authorization is issued.** Work proceeded from dependency evidence to independent integration foundations, then raw security/release evidence. No safe replacement image, executable acquisition lock, genuine enrollment or actual API acceptance was invented. Existing business executors/RBAC, all four capabilities, HTTPS/ALB/private networking architecture, strict CNI, mTLS and image-signing controls remain intact.

## 1. Dependency and acquisition security

**Redis8.6.4 remains rejected.** The prior reconciliation of the original three CVEs is preserved; it was not re-audited. A narrower supported replacement candidate, **8.6.8-alpine**, was investigated:

- Official8.6.8 security policy marks8.6.x supported. The release is stable/non-draft and includes another security correction. The8.6.6→8.6.8 comparison is ahead10/behind0 with merge base equal to the8.6.6 release commit: the candidate inherits those follow-up fixes.
- Official Docker Hub index: `sha256:91c71f9ea78fa3fe268ff832a985c48e592244f707993773f8b3e1b244ac1137`; linux/amd64 manifest: `sha256:560c2beb31bcae27bd07dd8579229eb31f38f44627bd9d6eb8debf005b50beb0`.
- Published SBOM/provenance descriptor hashes and subjects match the manifest. The build recipe declares8.6.8. Source license alternatives remain RSALv2/SSPLv1/AGPLv3; no license was selected. Registry metadata consistency is not independent publisher authentication or reproducible binary proof.
- Fresh OSV queries against its published Alpine3.23 package inventory still return **six advisory matches**: five for OpenSSL3.5.9-r0 and one for zlib1.3.2-r1. A supported Redis source version alone therefore cannot justify selecting this payload. These are metadata matches, not a full image scan or six established reachable exploits.

**No replacement was selected or added to executable objects.** `ci/controller-acquisition.json` stays blocked; its existing55-object inventory and known765,172,385-byte subtotal are unchanged. Full size remains unknown. New source/support/ancestry/license/OCI/SBOM/advisory evidence is bound by `deploy/readiness/batch-11-8b-evidence.json`; raw metadata is `/tmp/118b-redis`. No runtime image layers were fetched, and no ECR equivalence or registry switch was assumed.

Official sources: [Redis8.6.8 release](https://github.com/redis/redis/releases/tag/8.6.8), [version-specific security policy](https://github.com/redis/redis/blob/8.6.8/SECURITY.md), [source comparison](https://github.com/redis/redis/compare/8.6.6...8.6.8), [official image](https://hub.docker.com/_/redis), [OSV](https://osv.dev/), [Alpine security data](https://secdb.alpinelinux.org/v3.23/main.json).

**Hosted quarantine source wiring is completed, not dispatched.** The existing consolidated workflow adds a default-off `controller_quarantine` input and protected hosted-only job. It reuses the no-cloud/application-credential guard and both exact lock approvals, adds a protected zero-cash entitlement check, and invokes only the bounded plan/quarantine modes. It uploads the small checksum receipt for one day, never executable blobs, and removes ephemeral quarantine on every outcome. Permissions remain contents-read; no signing or controller privileges were added. The aggregate still requires every previous active integration gate and also requires the new job when requested. Requested quarantine cannot silently skip/fall back to a dedicated runner.

The current lock cannot pass even if approval flags are set. This optional checksum stage is **not** publisher verification, API acceptance or an alternate release path. Its receipt explicitly denies execution. The full signed-gate producer and API-test stage remain blocked on actual artifacts and trusted input contracts.

Still required before a complete lock: a supported dependency-clean publisher payload and exact license decision; independently established chart/image trust and verification bundles; reviewed runtime image/toolchain; current-patch harness image; complete rendered CRD/strict-schema outputs. The previous1.35.8 node candidate and unavailable1.35.11 tag are not upgraded or silently substituted. Keep the existing314-schema lock unchanged; authenticated inputs must precede deterministic extension derivation and separately approved output consumption.

## 2. Kubernetes security integration

Completed independent source foundations in the **existing** approval/security runtime, without adding a service/listener or changing permissions:

| Component | Implemented enforcement | Not established |
|---|---|---|
| Admission adapter | Strict bounded/duplicate-key-safe AdmissionReview handling; protected API-server peer enrollment and namespace/project registry; selects one exact signed transition; unknown/ambiguous operations deny. No controller exemption. | Actual API-server-authenticated transport, webhook registration/failure policy and managed-EKS client-auth mechanism. `peer_names` must originate in verified TLS, never headers. No route was added. |
| Independent observer | Exact GET-only identities, verified HTTPS API transport, projected API token rather than ambient kubeconfig/AWS/exec credentials, pinned cluster UID, object UID/name/namespace/kind/owners, consistent status/scale snapshots. Only an authenticated API Status404 can establish absence;403/timeouts/cache misses deny. | Real scoped observer enrollment, live consistency/deletion guarantees and endpoint/CNI acceptance. No actual API calls occurred. |
| Signed revocation | Pinned-authority signatures, source/scope/issuer binding,30-second freshness, cumulative revocations and witnessed monotonic checkpoints. Protected refresh is separate; admission reads never append/consume. Missing/stale/forked state denies. | Actual issuer/key custody, authoritative feed and external witness administration/recovery. No key or fresh production statement was supplied. |
| AnalysisRun | Exact signed CREATE/UPDATE/DELETE and status transitions; known Rollout parent UID/name, enrolled HTTPS Prometheus address, no other provider, unsupported scale, TLS-disable or embedded-authentication fields. Default empty endpoint enrollment denies. | Real generated names, first-create parent UID discovery, actual status/defaulting graph and metric-client mTLS/auth compatibility. No plaintext/TLS workaround was added. |
| Portfolio authorization | Separate owner-role enrollment, sole-purpose controller/key scope, one project, synthetic data/no customer credentials/external AI, pinned images, <=four-day window, signed restrictions and bounded teardown proof. Same raw/hosted/image gates and revocation/state machine. Enterprise self-approval remains denied. | Real owner/IdP enrollment, teardown/credit evidence and complete portfolio runtime wiring. Both execution paths remain disabled. |

The portfolio adapter normalizes only an already validated single-purpose scope representation; it cannot reuse a production scope/controller. It does not label an owner independent. Intent leases retain the existing <=24-hour bound inside the four-day envelope; hosted proof freshness remains independently enforced. The existing local portfolio ledger's privileged-host/snapshot limitations do not become an enterprise independence guarantee. Enterprise witness storage, credentials and rollback administration must remain outside the application trust domain; no co-location or additional AWS account was assumed.

**KSV-0056/0048 remain genuine unresolved findings.** Existing shared tenant credentials and Service/Deployment/Rollout write grants were not removed or moved to another principal. New code is offline enforcement, not effective production remediation. Existing first-create, rolling, canary, blue-green, promotion, rollback and reconciliation paths remain unchanged. Replacement compatibility still requires the exact authenticated controller renders, built-in controller identities, full generated-object/garbage-collection/finalizer graph, status/scale semantics, signed parent-UID transitions and real adversarial API tests. Unmodeled behavior denies rather than receiving an exemption.

Admission performs no Kubernetes writes and does not assume an admitted write persisted. Observation alone advances witnessed state. Existing CAS/SQLite crash behavior stays fail-closed: witness/local mismatch requires independent recovery, not automatic rewind or replay. Separate root/control-namespace bootstrap must precede tenant enforcement; tenants cannot administer webhook policy, roots or approval state. No circular self-bootstrap was implemented.

## 3. Credential and release readiness

Added a protected raw-evidence verifier and strict enterprise wrapper; the separate portfolio adapter requires the same verifier. It authenticates the exact evidence-index hash through the existing hosted-gate verifier and binds source/repository/workflow/run/attempt/scope/release-contract digest. It requires complete raw history/working Gitleaks, IaC/rendered/image Trivy, SBOM, signatures, provenance, release contract and hosted-verification records. File paths, hashes, sizes, exit codes and expected scanner structure are checked; any severity finding, scanner failure, exception summary, tampering or missing evidence denies. The raw contract bytes must match the intent's contract digest. Actual SBOM/image/signature/provenance semantics still require the existing immutable-contract/publisher verifiers; arbitrary nonempty JSON is not a signature verification result.

The existing HTTPS approval reservation path now requires a verified raw-evidence digest **before** journaling/registering/consuming an approval. Verification runs inside the reservation mutex and checks attestation expiry after file validation. Its four-field request format is unchanged. Protected configuration must provide `raw_security_root`, `raw_security_envelope` and `policy.release_contract_sha256`; no caller chooses its own verifier or root. Missing evidence configuration denies reservations while operator revocation remains available.

This is an **unactivated source integration**. No hosted producer attested that the real gates passed. Historical Gitleaks6, the public-fingerprint records and KSV findings remain visible. The existing exact finding-specific disposition evaluator/proposal is preserved, not converted into suppression or a passing raw gate. Real credential remediation and independently approved disposition-policy integration are still required; the unchanged zero-finding raw history gate cannot be declared successful from classification alone.

No real secret was exposed, generated, read from a live environment, installed, rotated or revoked. Previously accepted generation contracts and exact owner instructions remain in `BATCH_11_8_PHASE3A_STRICT_CLOSURE.md`: privately inventory all consumers/aliases, replace both ends of each signing pair and the frontend secret, remove old bearer trust/revisions, revoke every account session with the existing operator CLI, and prove old-auth rejection plus valid replacements. Historical reuse remains UNKNOWN; no new reuse question or fabricated non-reuse proof. Only synthetic test keys/tokens/enrollments were created in temporary fixtures. Root/disposition verification requires actual authority and all-consumer receipts before closure.

## Focused results and limits

- **134 focused cached regressions passed**, covering new adapters, prior approval/reconciliation/mTLS/proxy behavior, separate portfolio governance, raw evidence, credential tooling and acquisition controls. Log: `/tmp/118b-regressions-final.log`. No skips/failure masking.
- These include7 workflow-aggregator cases (also logged separately in `/tmp/118b-workflow-negative.log`), missing/invalid raw-evidence reservation denials and attestation expiry during validation. Requested-job failure/skip, unexpected activation, unsupported runner profile and old mandatory-gate failure all deny. One elevated command did not start because automatic permission review timed out; its single retry completed successfully. No failed test was excluded.
- `git diff --check`, Python compilation, YAML structure, evidence-reference hashes, unchanged base-lock hash and raw-report/fingerprint inventory integrity checks passed. No broad audit or full scan was repeated; prior raw outputs are retained historical evidence, not fresh clean-source/image results.
- Crypto fixtures, API fault injection and loopback TLS tests are not real Kubernetes, independent-issuer, hosted-runner or production acceptance. Actionlint is not available in the inspected cache; no download was attempted. Actual image/harness/runtime execution remains unverified.

## Finite remaining actions and next authorization

1. **External publisher/dependency resolution:** obtain a supported official Redis payload whose current SBOM/advisories and actual scans clear the remaining issues; resolve its license and selected registry provenance. Do not approve away the six matches or reselect8.6.4. Without this, workstream1 stops and no executable lock hash can be issued.
2. **Protected public enrollment inputs:** establish genuine chart/Sigstore, independent reviewer, owner-mode and revocation-authority identities/keys, plus witness custody. Supply reviewed public enrollment/verification material, not private keys. Current policy examples and generated test identities cannot serve as enrollment.
3. **Owner source/acquisition authorization:** independently review/freeze an immutable source revision, current-patch harness/build and complete input lock, verify zero-billable hosted entitlement, then explicitly authorize one bounded protected hosted artifact-verification run. Input quarantine and derived-schema approval are separate; neither grants workload execution. No commit/dispatch was performed here.
4. **Hosted verification:** authenticate/quarantine artifacts, retain unsuppressed reports, derive exact schema/controller outputs and produce genuine signed gate evidence. Finish production adapter/server wiring only after API-server authentication is established. Never attest success for failed CI.
5. **Separately authorize credential maintenance:** actual owner-controlled rotation/revocation/session invalidation and all-consumer negative/positive receipts. Historical findings remain open until those exist; finding-specific policy requires independent approval and cannot waive genuine vulnerabilities.
6. **Independently approved API acceptance and remediation:** test every lifecycle, compromised application/controller credentials, admission outages, cross-project denial, replay/revocation, drift, restore and teardown using real API behavior. Only proven replacement paths can justify least-privilege permission changes and KSV closure. Actual AWS acceptance requires later explicit authorization; it is prohibited in this turn.

Carry forward live workload/monitoring TLS identity/rotation, Argo acquisition/SSO, restricted node/containerd/AWS connectivity and live CMK recovery blockers. No scanner or production readiness claim follows from these tests. Free Plan-only/$0 additional expenditure/$50 protected reserve and existing deployment sizing remain unchanged; account eligibility/credits are not re-queried or assumed fresh. No new service/account, AWS call, provisioning, bulk download, workflow dispatch, waiver, history change, commit or push occurred.

**Exact next authorization:** protected review/enrollment and license/source decisions first; after the dependency/lock blockers close, explicit bounded hosted acquisition/verification approval. Real credential changes and API/AWS acceptance each require separate later authorization. No deployment authorization is requested or implied.

## Exact changed files in11.8B

- `.github/workflows/consolidated-release-verification.yml`
- `ci/controller-acquisition.json`
- `deploy/readiness/batch-11-8b-evidence.json`
- `services/security-runtime/approval_service.py`
- `services/security-runtime/release_reconciliation.py`
- `services/security-runtime/reconciliation_adapters.py`
- `services/security-runtime/portfolio_reconciliation.py`
- `services/security-runtime/raw_security_evidence.py`
- `tests/test_batch_11_8b_readiness.py`
- `docs/BATCH_11_8B_CONSOLIDATED_READINESS.md`

All earlier uncommitted work is preserved. Stop for review.
