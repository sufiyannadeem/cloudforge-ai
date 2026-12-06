> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch11.7A — security blockers and additive Argo CD HTTPS edge

Current source/cost review: [Batch 11.7C](BATCH_11_7C_OPERATIONAL_SECURITY.md). Argo-only REST source remains disabled; five-day security-inclusive sizing/cost and unresolved gates supersede earlier planning totals.

Current planning: initial duration is five days; see [Batch 11.7B](BATCH_11_7B_DURABILITY_AND_ARGO_DECISION.md) for current costs and conditional Argo REST proposal. Tables below are historical batch evidence.

Review date: 2026-11-26. Uncommitted baseline main remains `5ae73d46166e0aa194c55023ae991892eabcb235`. Preserve all prior batches. **NO-GO for deployment:** arithmetic is corrected, but hosted/history scanning, Argo acquisition/SSO/TLS/streaming, live security acceptance and independent approvals are incomplete. No AWS calls, certificate requests, DNS changes, provisioning, backend initialization, history rewrites, scanner waivers, provider activation, downloads, commits, pushes or workflow dispatch occurred.

## Corrected budget

**$194.68 total credits − one $50 reserve = $144.68 net deployment allowance.** The previous $94.68 spend envelope deducted the reserve twice and was incorrect. Both prior reports now point to this correction; historical tables are not current cost evidence. Account credit balance/eligibility and tax remain unverified; these are user-provided budget inputs, not AWS account facts.

All modeled usage, $10 contingency and $6 cleanup are included before applying the combined sensitivity. The illustrative18% tax is applied conservatively to the entire CPU-stressed envelope, including contingency/cleanup. It is not an assertion about the account's applicable tax. RDS CPU stress conservatively adds two vCPU × $0.075/hour; T4g Unlimited has no Standard credit switch.

| USD | Daily | 7 days | 10 days | 730 hours |
|---|---:|---:|---:|---:|
| Usage | 11.62 | 81.32 | 116.17 | 353.35 |
| Usage + contingency/cleanup | 27.62 | **97.32** | 132.17 | 369.35 |
| CPU stress and18% tax, entire envelope | 36.84 | **144.58** | **198.44** | 565.04 |

Seven-day expected remaining credits: $97.36, including the protected $50. Combined sensitivity remaining credits: $50.10. Only **$0.10** of modeled headroom remains under the net allowance. Ten days fails the combined sensitivity. This is not sufficient evidence for a zero-out-of-pocket promise or billing cap. Fresh regional quotes, actual storage/transfer/request volumes, account eligibility, credit expiration, retained resources and applicable tax are blockers. No reserve reduction is authorized.

The existing worker, RDS, EFS, ALB/NAT/IPv4/STS/logs/HTTP API/state/keys/backup costs remain. Argo adds request/log/LCU allowances and1GB extra OCI image storage; it shares the existing ALB/VPC Link/node, rather than adding those resources. Non-exportable ACM integrated-service certificates have no certificate fee; no Private CA/exportable certificate/ACME paid product/Route53 zone is selected. Existing GoDaddy domain/DNS ownership, renewal and plan costs are unverified and outside AWS credit coverage. Actual OCI size and cold-pull disk/network use must be measured. The $0.10 headroom cannot absorb unmodeled spend.

## Additive Argo edge implementation

CloudForge remains `https://cloudforge.nadeemsufiyan.in` → existing HTTP API v2/VPC Link/internal ALB443 → ASG-registered frontend HTTPS30443 → existing TLS relay → pod loopback3000. No replacement or duplicate ALB, VPC Link, frontend registrar or relay was introduced; the relay file is byte-identical to the batch-start snapshot.

New source in `argocd_edge.tf` adds a distinct HTTP API, default stage/root/catch-all routes, integration, ACM certificate/custom domain/API mapping, ALB listener certificate/rule, instance target group30444 and ASG attachment. Both integrations reuse the exact existing VPC Link and listener. Both default execute-api endpoints are disabled. The Argo domain is `https://argocd.nadeemsufiyan.in`, regional ACM/TLS1.2+, HTTPS backend with `/healthz` exact200, Local NodePort and ASG node replacement registration. No Ingress, TGB, Cloud Map, Route53 migration, load balancer controller or node boot registration script is added.

Routing isolation uses a fixed `X-CloudForge-Edge-Service` marker: CloudForge integration overwrites it to `cloudforge`, Argo integration overwrites it to `argocd`, and an ALB rule matches only the Argo marker. Client-supplied spoofing cannot select the other target group through either API. This is a routing discriminator, **not** application authentication. The ALB is reachable only from the existing VPC Link SG. Argo30444 node ingress is restricted to the ALB SG. Additional ALB egress is an inline conditional rule alongside the existing frontend rule; mixing standalone and inline rules on the same SG would be unsafe and is deliberately avoided. The existing ASG identity is reused, not a stale list of instance/pod IPs.

`enable_argocd_edge` defaults false because required workload/acquisition/identity evidence is missing. Terraform mocked plans exercise the enabled path; no live flag was activated. GoDaddy application and validation CNAME outputs are additive, with no DNS writer or credentials. Future certificate validation must complete before billable deployment, preserve validation records for renewal, and point `argocd` at its own regional API custom-domain target, never at CloudForge or the internal ALB.

Argo's native HTTPS listener30444 avoids another TLS relay. The reviewed frontend relay remains the only relay in the application image matrix. The separate static Argo Service has exactly one HTTPS port30444=targetPort=nodePort and Local source preservation. The partial Helm review overlay is **not installable or wired into any workflow**: no chart/CRD/image pins, OIDC binding, native valid certificate, repo CA mount, Redis TLS, full network policies or scoped cluster roles are fabricated. The chart's stock dual-port Service must be removed by a reviewed post-renderer and replaced by the strict single-port contract; no such post-renderer is falsely claimed complete. A missing/corrupt native certificate must block deployment rather than allow Argo's auto-generated self-signed fallback.

## Argo compatibility and administrator restrictions — actual status

Official AWS documentation confirms **response streaming is supported only for REST APIs, not HTTP API v2**, in addition to a **hard30-second integration timeout and10MB payload limit**. This is a confirmed architectural incompatibility for the requested long-lived streaming, not merely an unexecuted test. Argo UI watches require nonbuffered streaming; CLI full capability uses gRPC/HTTP2, with `--grpc-web` HTTP1 fallback. Native gRPC is not claimed through this HTTP1 target group. WebSockets, unlimited logs/watch streams, indefinite CLI waits and large manifests cannot be assumed compatible. No Argo binary/chart is cached; no real Argo UI/API/CLI/gRPC-web/redirect/auth/streaming test was executed. A synthetic TLS relay test is not Argo or API Gateway evidence.

The edge source is implemented, but **complete Argo integration remains blocked**. Future acceptance must test initial UI/static assets, `/api/version`, authenticated API, OIDC callback/redirect origin, secure cookies, finite unary `--grpc-web` operations, application events/log watches and streaming/trailer behavior across the actual API Gateway path, including deliberate >30s and >10MB negative cases. Record failures, not generic HTTP200 or unreachable-target PASS. Do not weaken TLS, skip streaming tests, switch to Cloud Map or silently add an alternate public ingress. The streaming requirement and mandatory HTTP API v2 path cannot both be represented as satisfied; an explicit architecture/compatibility decision is required before GO. No alternate architecture was activated.

Administrator access is designed around an existing approved OIDC issuer/audience/MFA group, with local admin, anonymous access and exec disabled. Default RBAC is no-access; an explicitly mapped group may receive only project-scoped observation initially. No group, issuer/client ID, credentials or role:admin mapping is invented. UI static assets/login/health can be public; no claim of IP-private administrator access is made. Argo's OIDC/Casbin enforces data access; API Gateway authorization NONE is not a network admin allowlist. If pre-login IP restriction is required, an additional compatible reviewed mechanism is needed; ALB sees VPC Link addresses, not a trustworthy administrator source-IP condition. No new paid authorizer/service is introduced.

`createClusterRoles:false`, no auto-sync/Application creation, and no sync/override/exec RBAC grants preserve independent release execution denial. A later control-plane installation needs narrowly scoped read/write roles and immutable approved Applications. Broad chart-default cluster-admin, source HEAD references, arbitrary repositories, self-sync of admission/approval policies and unsanctioned sync must remain denied. New third-party Argo/Dex/Redis images and CRDs require separate approved acquisition/image/SBOM/signature/provenance binding; existing nine-image application contracts do not magically cover them. No lock/hash was changed to imply that approval.

Official sources: [streaming is REST-only](https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode.html), [HTTP vs REST feature matrix](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-vs-rest.html), [HTTP API quotas](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-quotas.html), [Argo ingress/gRPC-web/streaming requirements](https://argo-cd.readthedocs.io/en/stable/operator-manual/ingress/), [native/repo TLS and rotation](https://argo-cd.readthedocs.io/en/stable/operator-manual/tls/), [upstream chart configuration](https://github.com/argoproj/argo-helm/blob/main/charts/argo-cd/values.yaml), [ACM pricing](https://aws.amazon.com/certificate-manager/pricing/). Reading moving upstream documentation is not selection of a chart/image version.

## Complete capacity and serialization

The model includes six application containers plus existing frontend relay50m/64Mi, Argo Rollouts100m/256Mi, authenticated AWS proxy100m/128Mi, all modeled CNI/CSI/DNS/controller/monitoring components, tenant peak, real drift and migration. It additionally reserves all seven Argo component budgets: server100m/256Mi, repo100m/512Mi, application-controller100m/512Mi, Redis25m/128Mi, Dex50m/128Mi, ApplicationSet50m/128Mi, notifications25m/128Mi. Total Argo reserve450m/1792Mi. Dex/ApplicationSet/notifications remain disabled but conservatively budgeted; do not treat unused reserve as permission to activate them. These are proposed requests, not actual chart/readback or measured minimums. No init/CMP/plugin/metrics sidecar may be omitted from final accounting.

| One-node phase | CPU | Memory | Pods | Allocatable CPU |
|---|---:|---:|---:|---:|
| Steady + tenant peak + real drift | 3410m | 8072Mi | 32 | 86.99% |
| Serialized largest single-app surge | 3610m | 8584Mi | 33 | 92.09% |
| Ordered migration with old release | 3610m | 8584Mi | 33 | 92.09% |
| **Unsafe simultaneous all-app surge** | **4260m** | 9800Mi | 38 | **108.67%** |

Node assumptions remain3920m/14819Mi,58pod slots/56secondary IPs; real allocatable/sidecar/CPU load and TLS/RAG memory are unverified. Portfolio render assigns six distinct increasing Argo sync waves, so each application must become Healthy before the next wave; each retains maxSurge1/maxUnavailable0. This permits one application surge instead of six. Migration must finish before those waves. Plain parallel kubectl apply, overlapping Applications/releases, Argo control-plane upgrades and maintenance are **not equivalent** and are prohibited by the operating procedure; no live global release mutex was invented. Actual controller health/wave semantics and concurrent-trigger exclusion need live acceptance. Argo control-plane review values use Recreate maintenance rather than unmodeled simultaneous control-plane surge; console interruptions are expected. Single-node recovery is not HA.

This addresses the previous97% all-app estimate by explicitly rejecting the newly infeasible all-app scenario and defining serialized operation, not by lowering security resources or changing worker size. Steady load remains high; if measured resources exceed these budgets, reprice justified sizing rather than under-request memory, disable components silently or overcommit. No larger worker was selected without a supported budget.

## AWS-0054 and workload identity

Corrected HTTPS edge and scanner negative regression are preserved: changing the listener to HTTP still triggers AWS-0054. Current unsuppressed source scan no longer emits that listener finding. ALB **does not validate backend certificates**; native HTTPS only proves encryption, not authenticated target identity. API Gateway verifies listener SNI, whereas backend SAN/trust/expiry must be independently checked and managed by the operator. Frontend relay rotation behavior is unchanged; native Argo server hot-reloads `argocd-server-tls`, while repo/Dex certificate rotation requires restart according to the selected compatible version.

Remaining internal plaintext is explicitly unresolved: frontend→five service HTTP calls; applicable deployment/remediation/AIOps HTTP peers; and unconfigured Argo Redis/internal component paths. Existing service HMAC/timestamp/project authorization authenticates signed messages but is not transport confidentiality or mTLS. RDS verify-full, monitoring HTTPS, inference isolation, private STS and local semantic privacy remain. Before production, bind a certificate/trust/rotation mechanism to each workload identity and test peer names, expired/wrong certs, failed rotation and replay under real traffic. No fake TLS CA, shared private key, TLS verification disable or automatic fallback was introduced. Native Redis TLS/auth and strict repo CA verification must be complete before Argo installation; the partial overlay's missing mounts are blockers, not working controls.

## AWS-0132 exact state CMK source correction

State CMK is now required: exact same-account/regional UUID ARN, with no AES256/default-key fallback and no inline scanner exception. S3 uses SSE-KMS and bucket keys after the key policy. The key policy manages only that existing exact key: reviewed explicit admin IAM roles (including actual apply identity), explicit backend writer roles plus runtime writer, optional exact recovery readers and drift Decrypt-only. Data access is limited to regional S3 ViaService and exact bucket encryption context. Bucket keys use bucket rather than object context; existing S3 prefix/object authorization remains authoritative. Key-policy `Resource:*` denotes the attached key, not every account key. No root delegation or ScheduleKeyDeletion/DisableKey/CreateGrant is added; policy lockout safety stays enabled and the policy has prevent_destroy.

S3 denies explicit wrong algorithms/keys and aws:kms without the exact key ID. Missing encryption headers use the enforced bucket CMK default. Runtime Terraform now loads/validates `TERRAFORM_STATE_KMS_KEY_ARN` in production, binds it into generated native backend `kms_key_id`, and receives it through the reviewed ConfigMap binding; both backend examples require it. This avoids Terraform encrypt=true sending AES256 headers against the new policy. Production startup denies missing/alias/wildcard/wrong-region bindings. Saved plans and approvals must be regenerated when backend identity changes; never edit an approved backend/plan in place.

**No live key policy, encryption migration or restore occurred.** Existing key metadata, enabled/rotation/deletion state, actual admin identity/S3 recovery permissions and nonshared ownership remain unverified. Do not overwrite a shared-key policy or remove legitimate recovery principals. A dedicated approved key, old-policy backup and rollback procedure are prerequisites; no key is provisioned here.

Migration/recovery sequence for separate approval: freeze writers and wait for locks; inventory every current/noncurrent state and lock version without printing values; back up policy/state metadata under approved encrypted retention; verify both old/new key recovery permissions; apply reviewed key policy/SSE and prove exact-key writes/default encryption plus wrong-key/plaintext denial; copy/re-encrypt current objects as new versions with exact CMK and verify plaintext-content hashes without exposing state; migrate backends with independent receipt; run read-only validation and a separate clean-machine restore from an explicitly identified version. Old noncurrent AES256 versions are **not** re-encrypted by changing bucket defaults; retain/audit them and their recovery access until independently approved retention cleanup. Never delete old versions/keys or disable prevent_destroy to obtain a green scanner. IAM/key-policy revocation/rotation and interrupted-copy recovery need negative live tests. Bootstrap state handling remains a separate approved chicken-and-egg recovery procedure; no init/migrate was run.

## KSV-0056 — High/open, inactive proposal

Essential project Service GET/CREATE/PATCH remain. Current code uses Services for new applications, active/preview creation, selector reconciliation, promotion and rollback/remediation. Removing create breaks missing-service creation; removing patch breaks selector changes; removing get breaks ownership/readiness checks. Kubernetes RBAC cannot restrict CREATE using resourceNames, and dynamic exact names cannot be safely represented by wildcards. Admission still restricts ClusterIP8080, selectors, namespace ownership and approved service accounts. No scanner ignore, threshold change or old exception restoration occurred.

Architectural alternatives: independently precreate every approved active/preview Service then grant exact-name GET/PATCH (requires transactional app registration/recovery and a separate provisioner path); a narrowly authorized Service broker/controller (moves privilege and adds service/attack surface); or one fixed routed Service per namespace (changes multi-app/blue-green semantics). None is a justified drop-in permission removal preserving all reviewed lifecycle tests. No speculative architectural rewrite was made.

`deploy/security/ksv0056-risk-proposal.json` is explicitly PROPOSED/NOT ACTIVE, with null source commit/release identity/project namespace/expiry/approval/live evidence. It binds current role/admission source hashes and raw scanner digest, exact Role `cloudforge-deployer`, principal `system:serviceaccount:cloudforge:cloudforge-deployment-service`, Service resource and three verbs. Activation is false. Separate independent approval must bind an actual one-project namespace, source/artifact/admission/scanner identities and real adversarial live receipts. Proposed isolated acceptance expires within24h; any later demonstration acceptance lasts at most7days. Expiry, digest/scope/principal change, incident or failed admission revokes it. It grants no production authority. Restricted acceptance needs its own independent approval before live testing; a proposed future risk acceptance cannot bootstrap that authorization. Batch11.4 execution denial remains unchanged.

Exploit prerequisites/residuals: attacker controls a project-authorized deployer identity or compromises it, and finds an admission/selector/ownership bypass or gains protected namespace/policy control. Shared namespace Service writes can disrupt/reroute tenant traffic; trusted-node/admin compromise remains outside namespace policy guarantees. Independent live proof must include forged selectors/owners, cross-project identities, forbidden Service types/ports, nonexistent policy/namespace and policy-controller failure. Unreachable targets and generic errors do not prove enforcement. Raw KSV-0056 remains HIGH and mandatory scanning remains failed for that resource.

## Six historical Gitleaks records — metadata-only disposition

All are `generic-api-key`; none is waived or removed. History scanner exit remains1. Source/context review indicates the following categories, not proof that a fixture was never reused in a deployment:

| Historical commit | File / original line | Evidence category and action |
|---|---|---|
| 016048576f4d | deploy/kubernetes/cloudforge-secrets-example.yml:138 | Session-secret placeholder; verify it was never accepted as a deployed session key. |
| 504e712a8ed2 | services/deployment-service/internal/handler/router_test.go:17 | Deterministic test signing fixture; conditional application HMAC rotation if reused externally. |
| 504e712a8ed2 | services/infrastructure-service/internal/handler/inventory_readonly_test.go:23 | Test request-authentication fixture; same conditional HMAC rotation. |
| e53dc5fee254 | services/deployment-service/internal/handler/router_test.go:15 | Legacy test internal-token fixture; invalidate/rotate any deployment that reused it. |
| 923d1528d0c7 | services/aiops-service/app/test_remediation_lifecycle.py:612 | Test idempotency identifier, not an authenticator in this call site; retain scanner finding pending independent review. |
| 923d1528d0c7 | services/aiops-service/app/test_remediation_lifecycle.py:659 | Second test idempotency identifier; same review requirement. |

No AWS/Gemini live credential was established by this evidence. If any test/session/signing material was used in an environment, rotate that precise application secret, invalidate sessions/in-flight signed requests as needed and audit unauthorized use before publication. No rotation was performed, and no AWS-wide rotation is asserted necessary from these records alone. No raw values appear in this report. A diagnostic excerpt mistakenly included synthetic fixture literals; subsequent triage was restricted to metadata. No history rewrite, baseline suppression, false-positive state mutation or allowlist was added.

## Monitoring import failures

The test harness previously imported `app/prometheus_client.py` as a standalone module, breaking package-relative `.safe_errors` imports. It now creates a unique package per service, including in subprocess probes, preserving service isolation and real imports. All original CA-trust, wrong-hostname, plaintext rejection, redirect rejection and Node trust assertions remain unchanged. They now run real local TLS handshakes successfully; production clients/sanitized error controls were not altered to make tests pass.

## Verification actually executed

- Broad root source suite: **440 passed, 2 skipped, 1 failed**. The sole failure is the mandatory full-history Gitleaks test with the unchanged six records; no xfail/skip/threshold workaround. Six monitoring test cases pass, resolving all five import failures while retaining Node checks.
- AIOps: **344 passed, 10 skipped**; FinOps: **256 passed, 1 skipped**, bounded offline socket-denied runs. No PostgreSQL-dependent skip is presented as real database success.
- Infrastructure Go suite including new CMK configuration/backend tests, project/deployment Go suites and shared identity suite pass with GOPROXY off. Full frontend security/TLS suite **10 passed**; existing relay and frontend authentication source unchanged.
- Cached Terraform: development **16 mocked tests pass**, bootstrap **11 mocked tests pass**; both validate. Includes marker isolation, enabled Argo path, exact key rejection and key-policy safety. Bootstrap retains an existing expected_bucket_owner deprecation warning. No backend initialization or real API interaction.
- Strict cached SHA256-bound schemas: **58 portfolio documents +1 Argo edge Service pass**. No Argo chart is cached, rendered or installed; no claim that the REVIEW-ONLY values are a verified installation. Required chart/CRD/image/TLS/network acquisitions remain blocked.
- Unsuppressed cached Trivy: IaC and rendered platform no High/Critical findings; tenant baseline **KSV-0056 High/open**. AWS-0054 HTTP-listener negative regression still passes (detects deliberate regression). AWS-0132 source fallback/ignore is removed; real bucket/key migration is unexecuted. Raw JSON stays in `/tmp/cloudforge-117a-{iac,platform,tenant}-trivy.json`.
- Working-source Gitleaks: zero findings; full history: six records, redacted raw report retained. Whitespace checks pass. No scanner config/ignore/threshold changed.
- Acquisition SHA256 remains `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`; acquisition status/reviewer, model approval contract, EKS/CNI baseline, immutable image contract and hosted workflow files remain unchanged. Mandatory PostgreSQL admission concurrency and semantic gates remain wired; no hosted run was dispatched. External inference remains disabled; independent release execution remains denied.

Remaining blockers: $0.10 modeled combined headroom and unverified billing assumptions; Argo chart/image/CRD acquisition, native cert/CA/Redis TLS and scoped RBAC/SSO/policies; actual UI/API/gRPC-web/streaming/redirect/admin-isolation acceptance; historical scanner approval/rotation disposition; KSV-0056 independent risk decision and adversarial live proof; all-service TLS identity/rotation; live exact-CMK migration/restore; restricted AWS proxy/node registry connectivity; measured CPU/RSS/storage/rollout/replacement behavior; hosted PostgreSQL/semantic gates; immutable artifact publication/persistence and independent approvals. No deployment GO is issued.

## Current itemized costs (USD)

Each line is rounded upward for display; totals use unrounded Decimal arithmetic. Regional inputs remain planning assumptions pending fresh official quotes.

| Item | Daily | 7 days | 10 days | 730h |
|---|---:|---:|---:|---:|
| EKS standard control plane | 2.40 | 16.80 | 24.00 | 73.00 |
| m6a.xlarge nonburstable worker | 4.63 | 32.36 | 46.23 | 140.60 |
| RDS db.t4g.small Single-AZ base | 0.84 | 5.88 | 8.40 | 25.55 |
| single NAT gateway | 1.16 | 8.07 | 11.52 | 35.04 |
| NAT public IPv4 | 0.12 | 0.84 | 1.20 | 3.65 |
| internal ALB | 0.61 | 4.24 | 6.05 | 18.40 |
| ALB capacity average 0.1 LCU | 0.03 | 0.15 | 0.21 | 0.62 |
| STS interface endpoint one AZ | 0.24 | 1.68 | 2.40 | 7.30 |
| one approved tenant t3.micro Standard credits | 0.28 | 1.92 | 2.74 | 8.33 |
| gp3 node20 + monitoring20 + tenant8 GiB | 0.14 | 0.98 | 1.39 | 4.23 |
| RDS gp3 20 GiB | 0.09 | 0.59 | 0.84 | 2.54 |
| EFS assumed 5 GiB actual not quota | 0.06 | 0.38 | 0.55 | 1.65 |
| S3 state/evidence 2 GiB | 0.01 | 0.02 | 0.02 | 0.05 |
| four customer-managed keys incl state | 0.14 | 0.93 | 1.32 | 4.00 |
| backup excess assumed 2 GiB | 0.01 | 0.05 | 0.07 | 0.19 |
| logs ingestion/retention allowance | 0.15 | 1.05 | 1.50 | 4.57 |
| API requests allowance 10000/day | 0.01 | 0.08 | 0.10 | 0.31 |
| NAT data 1 GB/day | 0.05 | 0.34 | 0.48 | 1.46 |
| cross-AZ data 1 GB/day | 0.01 | 0.08 | 0.10 | 0.31 |
| internet egress 1 GB/day no free deduction | 0.09 | 0.63 | 0.90 | 2.74 |
| KMS/S3 requests allowance | 0.01 | 0.08 | 0.10 | 0.31 |
| Cost Explorer 50 paid paginated requests per day | 0.50 | 3.50 | 5.00 | 15.21 |
| durable OCI image and evidence storage assumed 5 GB | 0.02 | 0.12 | 0.17 | 0.50 |
| non-exportable ACM certificate for API Gateway and ALB | 0.00 | 0.00 | 0.00 | 0.00 |
| regional custom domain VPC Link and ASG attachment extra hourly fee | 0.00 | 0.00 | 0.00 | 0.00 |
| Argo CD extra API requests allowance | 0.02 | 0.14 | 0.20 | 0.61 |
| Argo CD extra logs allowance | 0.05 | 0.35 | 0.50 | 1.53 |
| Argo CD additional average 0.1 ALB LCU | 0.03 | 0.15 | 0.21 | 0.62 |
| additional Argo CD OCI storage assumed 1 GB | 0.01 | 0.03 | 0.04 | 0.10 |

## Exact Batch11.7A changed files

Compared with the per-file SHA256 snapshot at the start of this batch; all other prior changes are preserved.

- `deploy/portfolio/argocd-components.json`
- `deploy/portfolio/argocd-edge-service.yaml`
- `deploy/portfolio/argocd-values.REVIEW-ONLY.yaml`
- `deploy/portfolio/cost-inputs.json`
- `deploy/portfolio/kubernetes-profile.example.json`
- `deploy/portfolio/planning-estimate.json`
- `deploy/security/ksv0056-risk-proposal.json`
- `docs/BATCH_11_7A_SECURITY_AND_ARGOCD.md`
- `docs/BATCH_11_7_PORTFOLIO_PROFILE.md`
- `docs/MANDATORY_AWS_EDGE_ARCHITECTURE.md`
- `infrastructure/terraform/bootstrap/runtime_trust.tftest.hcl`
- `infrastructure/terraform/bootstrap/s3.tf`
- `infrastructure/terraform/bootstrap/state_cmk.tf`
- `infrastructure/terraform/environments/dev/api_gateway.tf`
- `infrastructure/terraform/environments/dev/argocd_edge.tf`
- `infrastructure/terraform/environments/dev/enterprise.backend.hcl.example`
- `infrastructure/terraform/environments/dev/portfolio.backend.hcl.example`
- `infrastructure/terraform/environments/dev/security.tftest.hcl`
- `scripts/portfolio-plan.py`
- `scripts/render-kubernetes.py`
- `scripts/scaffold-deployment-inputs.py`
- `services/infrastructure-service/cmd/server/main.go`
- `services/infrastructure-service/internal/config/config.go`
- `services/infrastructure-service/internal/config/config_test.go`
- `services/infrastructure-service/internal/terraform/generator.go`
- `services/infrastructure-service/internal/terraform/generator_test.go`
- `tests/test_batch_11_7a_security.py`
- `tests/test_monitoring_tls.py`
- `tests/test_portfolio_profile.py`
