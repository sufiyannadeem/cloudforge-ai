> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.7B — durable evidence and approval controls, conditional Argo proposal

Current source/cost review: [Batch 11.7C](BATCH_11_7C_OPERATIONAL_SECURITY.md). Argo-only REST source remains disabled; five-day security-inclusive sizing/cost and unresolved gates supersede earlier planning totals.

Review date: 2026-11-26. **NO-GO; stop for review.** Prior batches remain in the working tree. No infrastructure/routing activation, AWS API calls, OCI publication, DNS changes, provisioning, history rewrite, waiver, provider activation, heavy downloads, commit, push or workflow dispatch is authorized or performed. Reading public official documentation is the only external research.

## Implemented local trust boundaries

`scripts/durable-release.py` implements an OCI image layout with content-addressed blobs, OCI manifests/index and six mandatory evidence classes: immutable contract, semantic archive, provenance, SBOM, raw scanner report and signatures. Canonical configuration binds repository, source SHA, workflow, run/attempt and signer identity; manifest descriptors bind exact bytes and sizes of every artifact. Detached RSA/SHA256 manifest signatures are verified with an operator-pinned public key through cached OpenSSL. Keys supplied inside artifacts are never trusted. This is a pinned-key design, not a claim of Sigstore/keyless issuer verification or actual signer enrollment.

Local writes use temporary files, fsync, atomic replace and directory fsync. Retrieval uses exact SHA256 descriptors, never tag lookup. `RegistryReader` supports read-only OCI Distribution HTTPS manifest/blob retrieval into a local cache, pinned origin/repository, bounded reads, default TLS certificate validation and rejection of redirects, wrong digests and oversized responses. Credentials are externally supplied and never logged or acquired automatically. Registry transport has synthetic offline digest-negative tests; no real registry was contacted. There is **no registry publishing adapter or live durable registry proof** in this batch. Local OCI layout persistence is implemented; operational registry upload and independent clean-host registry restore remain blockers.

Restore verifies manifest signature, exact expected configuration, every blob digest/size and complete unique inventory before creating a destination. Archives remain opaque; no archive extraction, executable invocation or artifact-controlled path selection occurs. A new destination is mandatory. A mutable OCI index cannot redirect a digest-pinned restore. Clean-directory synthetic restore, corruption rejection, wrong source, forged signature, path traversal digest rejection and restoration of an older digest after a newer release are tested. These fixtures establish local recovery mechanics, not recovery of real semantic models or a registry disaster. Durable artifacts do not make failing scanner results pass.

Retention is indefinite in the local layout: no deletion/GC API exists. Old blobs survive index changes and rollback. `deploy/release/durable-policy.example.json` proposes a registry minimum of 90 days with current/rollback digests and audit records protected, and separate authorization for deletion. This is **not an applied registry retention policy**. Enroll a registry-specific policy and prove recovery before any publication. Preserve the externally pinned root manifest descriptor and detached signature independently of the registry/index. Back up layouts and approval ledgers with approved encryption/access/retention; a local disk alone is not a regional disaster-recovery service.

Least privilege separates repository pull-only restorers, protected-workflow repository publishers with no delete authority, controller read-only artifact access and private ledger write, and reviewers without publisher/requester/controller-admin powers. Application workloads receive no package credentials. This is a review-only access contract; actual registry IAM/package grants, key enrollment and credential lifecycle remain unapplied. Null keys/reviewers in the example are deliberate blockers.

`DurableApprovalController` adds detached-signature authentication against operator-pinned numeric reviewer IDs/public keys, independent reviewer/requester checks, exact repository/workflow policy, purpose/protected-scope pinning, source/artifact hashes, run/attempt, freshness and expiry. SQLite WAL/FULL transactions persist registration, revocation tombstones and conditional single-use consumption under `BEGIN IMMEDIATE`. An ID cannot be re-registered after use/revocation. Concurrent consumption succeeds once. A crash before commit rolls back; after commit the approval remains spent after restart. Recovery never resets a consumed ID: investigate execution receipts and obtain a fresh independent approval. Revocation prevents future reservations; it cannot reverse an already authorized external effect.

**Actual reviewer authentication is not operationally complete.** Key-to-account enrollment must independently verify actual reviewer identity, protected scope membership, independence and key ownership through the real identity provider; a user-supplied key map is not proof. No reviewers were fabricated. The constructor's key map, policy, clock and database directory are privileged control-plane inputs, not HTTP/requester input. Compromise of those anchors or rollback/replacement of the entire database is outside the local ledger guarantee; protected backups, anti-rollback audit and real controller service authentication remain required. No authenticated network endpoint, actual identity-provider enrollment, mandatory hosted-gate attestation verification or execution outbox/target integration is activated. The existing `authorize_execution` continues to deny **all** production/restricted execution. Consuming a ledger record is a reservation only, never permission to bypass mandatory gates. Thus this batch implements offline controller primitives, not a deployed trusted approval service.

## Argo-only architecture decision proposal

Keep `https://cloudforge.nadeemsufiyan.in` on HTTP API v2. Propose only `https://argocd.nadeemsufiyan.in` on a distinct **Regional REST API**, `HTTP_PROXY`, explicit `responseTransferMode=STREAM`, VPC Link V2 and the mandatory existing internal ALB HTTPS443, then native Argo HTTPS30444. Preserve GoDaddy DNS ownership, both ACM-backed HTTPS domains, disabled default execute-api endpoints, SG isolation, independent route marker, ASG target registration and no Ingress Controller. No Terraform/routing source was switched. The previous disabled Argo HTTP API v2 source remains disabled and incompatible with streaming; approval of this proposal must precede replacing it.

| Requirement | Official evidence and decision |
|---|---|
| Private ALB | REST private integrations now support ALB directly through VPC Link **V2**, not legacy V1/NLB-only. Supply the load balancer ARN as integration target and HTTPS URI for Host/certificate name verification. [AWS private integration setup](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-private-integration.html). |
| Compatible VPC Link | V2 links are reusable across APIs; same-account ownership and supported regional/AZ availability apply. Reusing the existing link is proposed, pending exact provider schema and planned readback; do not silently add an NLB or V1 link. [AWS VPC Link V2](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-vpc-links-v2.html). |
| Streaming | REST HTTP proxy private integrations support streaming, up to 15 minutes, Regional idle timeout five minutes, no request streaming. Responses may exceed 10MB; beyond first 10MB bandwidth is limited to 2MB/s. No buffered caching/VTL response transformation/content encoding. [AWS streaming](https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode.html). |
| HTTPS | HTTPS URI verifies ALB certificate hostname; retain ACM/SNI and verification. ALB-to-workload TLS still does not establish validated workload identity; native certificates/CA/rotation remain blockers. Do not set insecureSkipVerification. [AWS private integration setup](https://docs.aws.amazon.com/apigateway/latest/developerguide/set-up-private-integration.html). |
| gRPC-web/trailers | Argo documents HTTP/1.1 `--grpc-web` fallback from native gRPC/HTTP2. AWS streaming documentation does not certify Argo gRPC-web framing, status/trailer semantics or all CLI operations. **Unverified, conditional**, not compatible by assumption. Test binary/text frames, embedded terminal status, failed streams, unary and watch operations through the actual path. [Argo ingress/protocol documentation](https://argo-cd.readthedocs.io/en/stable/operator-manual/ingress/). |
| Authentication | Preserve real Argo OIDC/MFA identity mapping, no local admin/anonymous/exec, no-access default and narrow project scope. REST authorizers are a separate choice, not automatic compatibility with Argo session cookies/OIDC redirects. No invented IdP/client/group or unaudited second authorizer. Verify forwarded Authorization, cookies, callback origin, logout and unauthorized API responses. API routing markers provide no authentication. |
| Timeouts/limits | Streaming is bounded, not indefinite. Retain request limit 10MB; normal buffered timeout/payload rules must not be confused with streaming-response exceptions. Header total quota 20,480 bytes for Regional REST; ALB idle timeout/Argo timeouts must be explicitly aligned and separately reviewed. Streams need reconnect handling before 15 minutes; test idle gaps and long streams, >10MB response and >10MB rejected request. [REST quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-execution-service-limits-table.html). |
| Costs | Streaming responses are metered in 10MB increments, minimum one request. Official example uses $3.50/million, plus data transfer; no separate streaming surcharge in that example. Model 10,000 billable increments/day = $0.035/day; larger responses multiply increments. Regional price/traffic remains an assumption. [AWS pricing examples](https://aws.amazon.com/api-gateway/pricing/). |

Recommend conditional approval for a separately reviewed REST design and acquisition/test plan, **not routing activation**. Provider support for `integrationTarget`, STREAM, REST V2 integration and timeout settings must be checked against the pinned cached Terraform provider before source implementation. Backend certificates, Argo chart/CRDs/images/signatures/SBOM/provenance, Redis/repo TLS, SSO, authorization and native CLI behavior remain absent. UI/API/OIDC, error/trailer, watch/log reconnect, marker spoofing and wrong-identity/TLS negatives must pass real-path acceptance. Public static assets/login do not prove private administrator connectivity. IP restrictions, if required, need a separately priced and reviewed REST resource-policy design; no source-IP ALB shortcut is valid through VPC Link.

## Five-day planning

The initial duration is **five days**. Credits remain **$194.68**, protected reserve **$50**, allowance **$144.68**. Existing four capabilities, all resource/capacity budgets, application security, tenant admission and serialized rollouts remain. No security resource was removed for affordability.

| USD | Five days | Seven-day comparison |
|---|---:|---:|
| Expected usage + $10 contingency + $6 cleanup | 74.16 | 97.43 |
| Combined two RDS vCPU surplus stress and illustrative 18% tax on entire envelope | 108.75 | 144.70 |
| Remaining total credits under combined scenario | 85.93 | 49.98 |
| Remaining deployment allowance under combined scenario | 35.93 | -0.02 |

Existing base platform, ALB/LCU, NAT/data, storage/keys/backup, logs, API, image/evidence storage and Argo component reserve stay included. Proposed Argo daily additions: REST requests $0.035; logs $0.05; extra 0.1 LCU $0.02016; image storage $0.10/730*24. Total extra approximately $0.10845/day, $0.54224/five days before combined sensitivity. The shared ALB/VPC Link is not charged twice. Transfer allowances remain finite assumptions; request payload increment growth, live traffic/LCU/log/storage measurements, approvals service hosting/identity costs, registry backup/retention growth and applicable tax need repricing. Existing GoDaddy plan/renewal is outside AWS credits. This is no billing cap or zero-out-of-pocket promise.

## Carried-forward blockers

- Six historical Gitleaks records remain failed/open; review original metadata-only dispositions in Batch 11.7A. No values reproduced, history rewritten, waiver or allowlist added. Conditional actual secret reuse/rotation disposition remains unverified.
- KSV-0056 remains High/open; essential Service lifecycle permissions remain. Proposed risk acceptance is inactive; independent decision and adversarial live admission/isolation evidence are mandatory.
- All-service authenticated TLS identity/trust/rotation, including plaintext service peers and Argo internal/Redis/repo TLS, remains unresolved. ALB HTTPS is not backend identity verification.
- Argo acquisition, exact immutable third-party contracts, chart/CRD pins, SSO/MFA/scoped RBAC, native TLS, measured capacity and actual API/UI/CLI/gRPC-web/trailer acceptance remain blocked.
- Restricted AWS proxy/node registry connectivity and clean-host dependency/image acquisition remain unproven.
- Live exact-CMK policy, key ownership/recovery principals, migration, old-version retention and clean-machine state restore remain unexecuted. No KMS/S3 operation occurred.
- Actual independent reviewer enrollment, authenticated service boundary, mandatory gate attestations, protected durable registry retention/publication/restore and ledger anti-rollback recovery remain blockers. Hosted PostgreSQL admission/semantic gates and production acceptance are not replaced by synthetic tests.

## Verification actually executed

- Final focused offline suite: **56 passed**. Includes package/release-contract regressions, signed restore/corruption/wrong-source rejection, rollback, authenticated approval negatives, concurrent single-use consumption, revocation/restart and actual subprocess crashes before/after SQLite commit. Synthetic RSA keys/reviewer IDs are confined to temporary test fixtures, never enrolled as real reviewers.
- Final broad cached root suite: **454 passed, 2 skipped, 1 failed** in 16.48 seconds. The sole failure is the mandatory history Gitleaks test with the same six records. No test was waived or marked xfail. Skips remain skips, not production evidence. Broad coverage includes existing negative Terraform HTTPS regression and local Python/Node TLS checks.
- The default sandbox denied loopback sockets, and the project virtual environment lacked jsonschema. Cached system dependencies were added to the process search path, with project packages first to avoid a typing_extensions version conflict; loopback tests ran with execution sandbox escalation. No packages were installed/downloaded and no source/test expectation was changed for these environment errors. Earlier failed attempts remain logged in `/tmp/117b-broad.log` and `/tmp/117b-broad-cached.log`.
- Working-source Gitleaks: **0 findings** in the git-visible tracked/untracked snapshot (ignored local files excluded); history: **6**, exit 1. Redacted reports: `/tmp/117b-working-gitleaks.json` and `/tmp/117b-history-gitleaks.json`. Existing scanner configuration remains unchanged.
- Cached Trivy all-severity scan of a temporary Terraform source copy with inline trivy-ignore annotations removed and global ignore file disabled: **0 High/Critical, 3 Medium, 9 Low**, exit 1. Medium IDs AWS-0176/0177/0178; Low IDs AWS-0017/0124/0033/0133. Source files were not modified to strip annotations. Raw report `/tmp/117b-iac-unsuppressed-all.json`; this is static analysis with unresolved input assumptions, not real AWS configuration acceptance.
- Cached Trivy all-severity rendered tenant fixture: **KSV-0056 High**, **KSV-0048 Medium**, **26 Low** (KSV-0039/0040), exit 1. Raw report `/tmp/117b-tenant-all.json`. All findings remain visible; no waiver/suppression or threshold change was added. An initial scan of the source-only tenant directory had no Kubernetes documents; it is not counted as evidence. The final scan uses actual renderer output.
- An initial invocation used a flag unavailable in the cached Trivy version; final scans use supported `config --skip-check-update`, existing checks cache and `/dev/null` ignore file. No scanner download occurred.
- Whitespace checks pass. No Go/frontend/Terraform implementation changed in this batch; no claim is made of a new full service-specific or live infrastructure validation run.

The existing seven-day budget regression now selects the named period instead of a positional index and explicitly checks that seven days fails the newly costed combined sensitivity while five days passes. This preserves the reserve requirement rather than silently testing the newly inserted scenario as if it were seven days.

## Exact changed files for this batch

Compared with the per-file SHA256 snapshot taken before edits, not against Git HEAD (which includes all prior uncommitted batches):

- `deploy/portfolio/cost-inputs.json`
- `deploy/portfolio/planning-estimate.json`
- `deploy/release/durable-policy.example.json`
- `docs/BATCH_11_7A_SECURITY_AND_ARGOCD.md`
- `docs/BATCH_11_7B_DURABILITY_AND_ARGO_DECISION.md`
- `docs/BATCH_11_7_PORTFOLIO_PROFILE.md`
- `scripts/durable-release.py`
- `scripts/portfolio-plan.py`
- `scripts/release-authorization.py`
- `tests/test_batch_11_7a_security.py`
- `tests/test_batch_11_7b_durability.py`

All other prior source changes are preserved. No scanner or production readiness is claimed. Stop for review.
