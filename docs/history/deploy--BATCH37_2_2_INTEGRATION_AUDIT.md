> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.2 — final deployment integration audit

2026-11-22. **NO-GO**. Focused changes only. Existing dirty/untracked Batch 37.2.1
and lease work was retained. No AWS mutations, Terraform plan/apply/destroy, image
publishing, workflow dispatch, commits or pushes occurred. AWS calls were read-only;
a temporary isolated local PostgreSQL fixture was used for targeted checks.

## Fixed and locally verified

- Terraform owns internal ALB/listener/TG; controller only registers pod IPs via
  `elbv2.k8s.aws/v1beta1 TargetGroupBinding`. Unsupported adoption annotations are
  removed. API Gateway references the exact Terraform listener ARN. Health check
  `/health` (absent frontend route) is replaced by existing public `/login` (200).
- Separate VPC Link SG sends port 80 only to ALB SG. ALB accepts only that SG;
  node primary cluster SG accepts frontend port 3000 only from ALB. Frontend
  NetworkPolicy now supports actual ALB private source subnets. Backend services
  remain ClusterIP. ALB `internal=true` remains enforced in source.
- Stage path overwritten with `$request.path`; reserved forwarded-header mapping
  removed. Root/greedy routes and stage throttles retained. Unnecessary HTTP-API
  account-global CloudWatch role/account mutation removed. No public ALB introduced.
- Fixed public HTTPS origin is passed into frontend. Login/logout/proxy CSRF
  validation and login redirects use it without trusting forwarded headers.
  HTTPS Secure cookies remain enabled; invalid/missing production origin fails closed.
- Plan/apply/destroy-plan/destroy-apply have durable PostgreSQL job intake, 202
  receipts and resource-scoped polling. Workers call existing service methods:
  approval/body assertions at intake; plan hash/revision/expiry/caller, leases and
  fenced writes at execution. Unique active-resource job index and SKIP LOCKED
  claims prevent overlapping intake/claims. SIGTERM cancels execution. Abandoned
  running jobs become interrupted and are never automatically replayed. Existing
  remote Terraform state lock remains enabled. No exactly-once AWS guarantee is claimed.
- Worker minimum raised to two; desired-size drift ignored for Autoscaler;
  discovery tags placed on underlying ASG; explicit 20Gi node EBS storage. Removed
  stale hardcoded OIDC thumbprint; AWS provider retrieves it where required.
- New migration 013 and explicit runtime job-table grant; infrastructure migration
  receipt count 13, total Go SQL receipts 25. Updated database runbook/drill counts.

## Signed release reconciliation — VERIFIED BUT OUTDATED

[Run 44886817455](https://github.com/sufiyannadeem/cloudforge-ai/actions/runs/44886817455),
attempt 1, `workflow_dispatch`, completed successfully; all seven build-scan jobs
and publish/sign/verify job succeeded. HEAD is exactly
`f7024b3d8f4f819a2950ec5381d3cb3988f80855`, but working-tree source differs.
The build-scan `push:false` is intentional; the separate protected job publishes
those exact scanned archives without rebuilding.

Downloaded artifact 14700338062 (`immutable-release-images`) ZIP SHA256:
`c8d59e33675e78a996c896609016780f0bba5c36518945d5f9514928212f7a6f`, matching GitHub.
Preserved original manifest: [release evidence](../reconciliation/artifact-catalog.json) (historical input `evidence/release-44886817455-images.json`; instance retained privately).
Actual registry bytes, config digests and verification outcomes:
[registry evidence](../reconciliation/artifact-catalog.json) (historical input `evidence/batch-37.2.2-registry.json`; instance retained privately).

For **each of seven images**, fetched manifest by digest, hashed body, matched
Docker-Content-Digest, ran Cosign verify and verify-attestation with exact trusted
workflow identity, issuer, SHA, repository, main ref and workflow_dispatch trigger.
Decoded verified DSSE and matched exact predicate and subject to artifact/run/attempt.
No insecure, signature-skipping or transparency-log-skipping flags were used.

`image_id` is Docker `inspect .Id`, not universally the config digest. Frontend
job log shows `Storage Driver: overlayfs` and
`driver-type: io.containerd.snapshotter.v1`. In this store Docker returns the target
manifest/index digest as ID. All seven signed IDs equal their registry manifest
digests; registry config descriptors are distinct and recorded separately. This
is expected image-store semantics, not a broken signature. Official implementation:
[Moby containerd image inspection](https://github.com/moby/moby/blob/master/daemon/containerd/image_inspect.go),
[nerdctl ID semantics](https://github.com/containerd/nerdctl/blob/main/docs/command-reference.md).
Do not rewrite old signed predicates or substitute config digests into old manifests.

**Minimal new release:** rebuild infrastructure-service (lease changes, migrations
012/013, durable job worker/API), frontend (existing dirty infrastructure UI plus
origin handling and job polling), and finops-service (existing dirty client change).
Existing project/deployment/AIOps/Postgres digests remain valid historical images;
review any build-context/shared-identity changes before reuse. Current release
workflow always builds/scans/signs all seven; use it unchanged after separate
release authorization. Deployment config/Terraform/grants/monitoring changes also
need review, even where they do not require image rebuilds. This audit did not publish.

## Compatibility and actual account gates

EKS `describe-cluster-versions` in eu-west-1 confirms 1.35.9 STANDARD_SUPPORT,
standard support through 2027-03-27, extended through 2028-03-27.
[Official lifecycle](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html).
Old guide 1.30 and generic `>=` controller recommendations were invalid deployment evidence.

| Component | Official evidence / disposition |
|---|---|
| VPC CNI | Actual 1.35 AWS add-on catalog default `v1.22.4-eksbuild.14`; enable and verify network policy enforcement. |
| CoreDNS / kube-proxy | Catalog defaults `v1.13.2-eksbuild.75` / `v1.35.3-eksbuild.69`. |
| EFS CSI | Catalog default `v3.6.0-eksbuild.1`; IRSA/CSI/StorageClass/access-point installation remains required. |
| Metrics Server | Catalog default `v0.9.1-eksbuild.2`; official 0.9.x matrix 1.34+, suitable for 1.35. |
| Cluster Autoscaler | Must pin 1.35.x exact image digest/chart and actual ASG ARN; current inputs are null. |
| Load Balancer Controller | AWS installation guide references v2.14.1; its TGB CRD validates the manifest. Exact reviewed release/IAM/CRDs and in-cluster acceptance still required; a minimum Kubernetes version is not an upper compatibility guarantee. |
| Argo CD | Official matrix lists 3.4/3.5/3.6 tested with 1.35. Pin a supported patch/chart/digest and assess ESO readiness before Sync migrations. |
| ESO | Current support page supports only current minor 2.15, tested with 1.37; old 0.9 only covered through 1.30. Earlier 2.x rows covering 1.35 are EOL. No currently supported 1.35 combination established: BLOCKER. |
| Monitoring / optional Rollouts | No reviewed installed inventory/digests, monitoring TLS/exporter availability or 1.35 acceptance evidence. Rollouts remain disabled; enabling requires separate controller compatibility review. |

Sources: [AWS add-ons](https://docs.aws.amazon.com/eks/latest/userguide/eks-add-ons.html),
[LBC install](https://docs.aws.amazon.com/eks/latest/userguide/lbc-manifest.html),
[Metrics Server](https://github.com/kubernetes-sigs/metrics-server),
[Autoscaler FAQ](https://github.com/kubernetes/autoscaler/blob/master/cluster-autoscaler/FAQ.md),
[Argo CD matrix](https://argo-cd.readthedocs.io/en/stable/operator-manual/tested-kubernetes-versions/),
[ESO support](https://external-secrets.io/latest/introduction/stability-support/).

Read-only `freetier get-account-plan-state` confirms configured account has
**FREE / ACTIVE**, remaining credits **$134.88983**, expiry **2027-03-27**.
Current official [eligible-service list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html)
includes EKS; do not assert EKS is inherently excluded from this account's plan.
Eligibility/credits are not a zero-cost allowance, resource quota or deployment permission.
Required ELB/IAM/KMS/Secrets Manager features and actual regional quotas must still
be checked for this account. No plan upgrade or quota increase was requested.

Actual EC2 quota L-1216C47A is **8 vCPUs** in eu-west-1. Two t3.medium = 4 vCPUs;
four = 8, leaving no replacement/surge or tenant-provisioning headroom. Existing
usage, EKS/nodegroup, ENI, subnet IP, ALB/TG, VPC Link, NAT/EIP and RDS quotas are
not fully inventoried. [Quota guidance](https://docs.aws.amazon.com/eks/latest/userguide/service-quotas.html).

## Cost correction

Planning allowance, USD, 730 hours/month, two t3.medium workers, one NAT, one
internal ALB, Single-AZ db.t4g.small, 20Gi DB and 10Gi EFS. These ranges are budget
assumptions, **not a current eu-west-1 price quote**; obtain a regional calculator
estimate before provisioning. NAT is disabled in current defaults; a functional
GHCR path requires paid egress or a reviewed alternative.

| Item | Monthly planning allowance |
|---|---:|
| EKS standard control plane | $73 |
| 2 workers EC2 | $60–75 |
| Node EBS 2 × 20Gi | $4–5 (4 nodes: $8–10); default volume type is provider/service-selected, no gp3 claim |
| RDS small + 20Gi storage | $30–45 |
| EFS 10Gi | $3–4, usage grows beyond PVC request |
| One NAT + public IPv4 | $36–42 before GB processing/cross-AZ traffic |
| Internal ALB | $17–21 before LCU usage |
| Three customer KMS keys | ~$3 plus requests |
| Secrets, logs, metrics, monitoring storage/compute, state/S3 | $15–40 initial allowance; unbounded by this estimate |
| **Two-worker baseline** | **~$241–308 before variable traffic/API/LCU/backup charges and tax** |

At four workers add ~$64–80/month EC2+node EBS, plus DaemonSet/monitoring/storage
and load-driven charges. Monitoring may require larger/additional nodes beyond
this profile. HTTP API has request/data charges; HTTP API VPC Link itself has no
separate hourly-link line item on API Gateway pricing. Do not confuse it with
Private REST API interface-endpoint charges. Its ALB/NAT/traffic/ENI-IP consumption
still matters. Idle VPC Link can become INACTIVE after 60 days and needs ENI
recreation/warm-up. S3 versions, snapshots/backup retention, KMS requests, RDS
storage autoscaling to 100Gi, T3/T4g CPU credits, EFS throughput, metrics cardinality,
CloudWatch control-plane logs (no retention configured here), NAT GB/cross-AZ and
internet transfer are additional costs. Current credits cover less than a month
of the baseline; no safe unattended free-plan deployment is established.

Sources: [EKS pricing](https://aws.amazon.com/eks/pricing/) ($0.10/h standard,
$0.60/h **total** extended, not a $0.60 surcharge),
[ALB](https://aws.amazon.com/elasticloadbalancing/pricing/),
[VPC/NAT/IPv4](https://aws.amazon.com/vpc/pricing/),
[API Gateway](https://aws.amazon.com/api-gateway/pricing/),
[VPC Link lifecycle](https://docs.aws.amazon.com/apigateway/latest/developerguide/apigateway-vpc-links-v2.html).

## Remaining blockers and acceptance

1. Current changed code has no new signed release. Historical verified images do
   not contain leases/jobs/new migrations/origin fixes. Promote reviewed fresh images
   and use migrations/grants from that same release before runtime rollout.
2. Resolve ESO/EKS supported-version intersection; pin/install every controller,
   CRD and least-privilege IAM role. No live cluster controller acceptance occurred.
3. Fix target input metadata: scaffolder still guesses role/secret/state names;
   actual bootstrap role names differ. Secret values, DSNs, frontend keys/session
   identity, database bootstrap principals, RDS CA and ESO Ready status are prerequisites.
   Managed master-password rotation does not automatically configure/rotate service DSNs.
4. NAT off/no private endpoint setup blocks GHCR/AWS API access from private nodes.
   AWS HTTPS NetworkPolicy draft allows only VPC CIDR: NAT alone does not allow
   public destination IPs through that policy. Choose restricted endpoint/egress
   architecture and validate it; never permit broad egress by assumption.
5. 8-vCPU quota cannot support max-size replacement surge. Validate placement,
   realistic Terraform resource requests/limits, monitoring capacity, pod/IP limits,
   CA IAM/discovery and pending-pod failure recovery. Infra PDB prevents casual drains.
6. EKS endpoint defaults public with 0.0.0.0/0 API access CIDR (IAM-authenticated,
   separate from internal ALB). Restrict operator CIDRs and establish EKS access.
7. Test end-to-end cookies/CSRF/login/role isolation, long job polling, SIGTERM,
   DB outage/lease loss, remote-state reconciliation and TGB teardown/finalizers.
   Unit/isolated DB tests do not prove intended-account or network behavior.
8. Interactive drift remains synchronous, now proxy-bounded to 23 seconds; longer
   scans use the scheduled drift job. Job polling after browser reload is manual via receipt;
   no automatic retry/recovery of uncertain mutations is implemented.

Detailed ordered deployment and teardown:
[AWS_EKS_DEPLOYMENT_GUIDE.md](deploy--AWS_EKS_DEPLOYMENT_GUIDE.md).

## Targeted verification

- Offline Terraform: dev `fmt -check` and `validate`, bootstrap `validate`: PASS.
  Installed provider local socket required escaping sandbox; no Terraform plan ran.
- Python deployment foundation, Autoscaler and release verification: **103 passed**.
- Go handler/service/Terraform/migration packages and server compilation: PASS.
  Two explicit async intake/poll-scope/worker-permission tests: PASS.
- Isolated PostgreSQL: concurrent lease exclusion, heartbeat, stale lease recovery,
  durable job claims/results and no abandoned-job replay: **4 passed**. All 13
  infrastructure migrations also ran through the existing test harness. Fixture removed.
- Frontend authentication, role/service identity, deployment mode and job polling
  test files: PASS; `tsc --noEmit --incremental false`: PASS.
- **73 rendered objects** validated offline against cached Kubernetes 1.35 strict
  schemas, LBC v2.14.1 TGB schema and official ESO v1 CRD schema. This establishes
  schema validity, not installed controller compatibility or AWS target health.
- Whole-tree `git diff --check` reports two pre-existing trailing blank lines in
  `internal/model/resource.go` and `internal/terraform/runner_test.go`; untouched here.

## Exact files changed by this audit

Paths below are relative to repository root. Other pre-existing dirty files were
not changed by this audit. Some listed files already contained Batch 37.2.1 work;
only the focused corrections described above were added.

```text
deploy/AWS_EKS_DEPLOYMENT_GUIDE.md
deploy/BATCH37_2_2_INTEGRATION_AUDIT.md
deploy/evidence/release-44886817455-images.json
deploy/evidence/batch-37.2.2-registry.json
deploy/kubernetes/frontend-ingress.example.yml
deploy/postgres/002_runtime_grants.sql
deploy/postgres/README.md
frontend/src/app/api/proxy/[service]/[...path]/route.ts
frontend/src/app/infrastructure/page.tsx
frontend/src/lib/csrf.ts
frontend/src/lib/terraform-jobs.ts
frontend/src/proxy.ts
frontend/tests/auth-csrf.test.mjs
frontend/tests/terraform-jobs.test.mjs
infrastructure/terraform/environments/dev/api_gateway.tf
infrastructure/terraform/environments/dev/eks.tf
infrastructure/terraform/environments/dev/outputs.tf
infrastructure/terraform/environments/dev/variables.tf
scripts/render-kubernetes.py
scripts/scaffold-deployment-inputs.py
scripts/test-database-boundaries.py
services/infrastructure-service/cmd/server/main.go
services/infrastructure-service/internal/handler/resource_handler.go
services/infrastructure-service/internal/handler/router.go
services/infrastructure-service/internal/handler/terraform_jobs.go
services/infrastructure-service/internal/handler/terraform_jobs_test.go
services/infrastructure-service/internal/migration/concurrency_integration_test.go
services/infrastructure-service/internal/migration/migrations/013_terraform_jobs.sql
services/infrastructure-service/internal/repository/terraform_jobs.go
services/infrastructure-service/internal/repository/terraform_jobs_integration_test.go
tests/test_deployment_foundation.py
```
