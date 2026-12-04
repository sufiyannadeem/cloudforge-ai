> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.4 — final five-day preflight

**NO-GO — no deployment or release authorization.** Evaluated 2026-11-22 using
Batch 37.2.3 captured reads, prices, IAM-policy documents and eligibility sources.
No AWS audit was repeated. The observation timestamp remains
`2026-11-22T08:47:45.726361+00:00`; a local evaluation is not a fresh AWS read.
No AWS mutations/upgrades, publishing, Git writes or workflow dispatch occurred.

Evidence and policies:
- [Existing eligibility/resource/API matrix](deploy--BATCH37_2_3_FREE_PLAN_PREFLIGHT.md)
- [Five-day inputs, derived from the existing capture](../reconciliation/artifact-catalog.json) (historical input `evidence/batch-37.2.4-final-inputs.json`; instance retained privately)
- [Machine verdict and billing controls](../reconciliation/artifact-catalog.json) (historical input `evidence/batch-37.2.4-verdict.json`; instance retained privately)
- [Offline capacity/migration calculation](../reconciliation/artifact-catalog.json) (historical input `evidence/batch-37.2.4-capacity-ordering.json`; instance retained privately)

## Gate disposition

| Gate | Existing evidence / final disposition |
|---|---|
| Account plan / reserve | Captured FREE/ACTIVE, $134.88983, expires 2027-03-27. Five days plus cleanup safety window precede expiry. Refresh before any authorized deployment if the capture is older than 24h. |
| Free-plan services/features | Existing official service-level matrix retained; MSK and all unreviewed paid features excluded. Exact feature entitlements, account-specific credit exclusions and tax treatment remain **UNKNOWN / BLOCKER**. No additional promotional credits assumed. |
| Regional quotas | Applied standard EC2 quota is **8 vCPU**, not default-catalog 5; captured usage 0, fixed two-node requirement 4. Snapshot headroom passes. VPC 1/5 plus one proposed; EIP 0/5 plus one; NAT 0/5 per AZ plus one; endpoints 3/50 per new VPC; EKS 0/100 plus one; ALB 0/50 plus one; VPC Link V2 0/10 plus one; RDS 0/40 plus one. Quotas are not capacity reservations, permissions or proof of every live usage counter. |
| Controller compatibility | Retain prior AWS 1.35 catalog evidence and recorded IAM policy versions. Require exact supported VPC CNI/CoreDNS/kube-proxy, EFS/EBS CSI, LBC/CRDs and Metrics Server image/chart inventory. LBC minimum-version claims alone do not prove 1.35 acceptance. No installed cluster inventory: **BLOCKER**. No ESO needed in preview; full ESO mode is not cleared. |
| IAM / operator access | Source requires API access entries, an existing reviewed operator role and restricted public API CIDRs; creator admin off. Example operator ARN/CIDRs are empty. Actual trust, PassRole, controller policies/KMS conditions and successful access remain **BLOCKERS**. Managed-policy read success does not prove role attachment or effective permission. |
| Networking | Source: private nodes, one NAT, private STS/EC2/metrics endpoints, separate VPC Link SG, Terraform-owned internal ALB/listener plus TGB. Application policies use ALB source CIDRs. No live private DNS, target health, SG/NACL or NetworkPolicy acceptance: **BLOCKER**. No public ALB allowed. |
| Secrets / database | Preseeded exact names/keys required; migration identity isolated. Captured account has no application secrets, database or cluster. Principal bootstrap, verify-full DSNs/CA, actual key readiness and state/log buckets remain **BLOCKERS**. No secret values retrieved. |
| Worker/monitoring capacity | Raw two-node capacity 4 vCPU / 8Gi is not allocatable. Application requests and rollout surge calculated below. Missing system/controller/monitoring/pod-IP and sustained T3 Standard measurements remain **BLOCKERS**. No automatic scale-out. |
| Migration order | Offline sequence and 25 unique Go receipt names pass. Runtime grants follow migrations 012/013. Actual database execution/readiness and connection headroom remain unverified. |
| Release / spending / cleanup | Current dirty source has no signed release. Usage limits, tax/credit coverage, account-wide unposted burn and named teardown ownership are unverified. **BLOCKERS**; never infer a hard cap from budgets or Free-plan closure. |

No unknown gate was promoted to PASS. The machine verdict preserves all ten
readiness/coverage blockers. The example deny policy is not attached and does not
prove account-wide prevention of every upgrade channel.

## Two-node, monitoring and migration acceptance

Offline preview rendering yields six Deployments at exactly two replicas:

| Application-only demand | Pods | CPU requested | Memory requested |
|---|---:|---:|---:|
| Steady state | 12 | 1.6 vCPU | 2304Mi |
| All six rolling with maxSurge=1 | 18 | 2.4 vCPU | 3456Mi |

These exclude node reservations, DaemonSets, CoreDNS, LBC/webhooks, Metrics Server,
CSI controllers/node agents, Prometheus/Grafana/Alertmanager/KSM, node exporters,
image caches and migration overlap. Installed component replicas/resources, actual
kubelet allocatable/maxPods, CNI/IP limits, per-zone placement and 20Gi root-disk
headroom are unknown. Two nodes in one multi-AZ ASG do not guarantee two-zone
placement; hard spreads can remain Pending. Standard T3 credits can throttle;
requests are scheduling inputs, not sustained throughput evidence. Infra PDB=0
and safe-to-evict=false require lease-aware maintenance before MINIMAL updates.

Monitoring acceptance requires a complete resource inventory fitting both steady
state and the chosen rollout sequence, native TLS/CA, exporter/scrape/alert health,
measured retention/cardinality and a reviewed 20Gi EBS PVC/reclaim policy. A PVC
request is not evidence of driver installation or adequate retention. The EFS
10Gi request is not a storage cap. Do not squeeze or disable controls to declare fit.

Required ordered sequence (same release digests for migration and runtime):
1. Namespace/policies, CA/configs, StorageClass/PVC and actual preseeded Secrets;
   verify exact key names, matching DSNs/identities and mounted CA before any Job.
2. Project migrations **001–006**, wave **-5**; wait for Complete.
3. Infrastructure migrations **001–013**, wave **-4**; wait for Complete.
4. Deployment migrations **001–006**, wave **-3**; wait for Complete.
5. AIOps schema, wave **-2**; wait for Complete.
6. Runtime grants including leases/jobs, wave **-1**; verify **25 unique Go SQL
   receipts**, AIOps schema and negative runtime DDL/role isolation checks.
7. Runtime Deployments/HPAs/PDBs, wave **0**; wait for all readiness checks.
8. TGB, wave **+5**, then target health and external HTTPS/auth/CSRF checks.

All five Jobs use only `cloudforge-migration-db`, the migration ServiceAccount,
no default API token and a 300s deadline. Runtime Deployments do not receive that
secret. Plain `kubectl apply` does not execute Argo waves: a manual deployment
must split/wait for each stage. Never bulk-apply Jobs and workloads or retry a
failed/uncertain migration without inspecting receipts. No DB test was rerun here;
37.2.2 isolated DB evidence is historical local proof, not RDS acceptance.

## Current-source signed release checklist — prepared, not executed

- [ ] Freeze the approved current source. HEAD remains
  `f7024b3d8f4f819a2950ec5381d3cb3988f80855`; the working tree includes tracked
  modifications and untracked deployment/lease/job files. HEAD is **not** a
  current-source release identity. Do not label new images with that old SHA.
- [ ] Authorized maintainer later integrates/reviews all intended files and
  establishes one clean approved full main SHA. No commit, push, PR or dispatch
  is performed by this batch. Exclude `.env`, credentials, kubeconfigs, Terraform
  state/plans, private review bindings and generated secret-bearing artifacts.
- [ ] Review all new build contexts: infrastructure leases/fencing/job worker and
  migrations 012/013; frontend origin/job polling/current UI; FinOps client and
  preview billing guard. Review shared identity/context changes before reuse.
  Terraform/rendering/grants/policies are separate reviewed deployment inputs.
- [ ] Use the existing unchanged release workflow: all **seven** images built and
  scanned, exact archives preserved, protected publish job only after separate
  explicit authorization. Do not replace it with a local push. Build `push:false`
  is intentional; publish uses the scanned archives without rebuilding.
- [ ] Verify protected main/environment policy, CI/security gates, pinned actions
  and Cosign, artifact retention, package/OIDC permissions and scan success at the
  approved SHA. A build-only rehearsal manifest is not a published release.
- [ ] After a separately authorized release, record run ID/attempt/full SHA,
  artifact hash, all seven actual manifest digests, Docker inspect IDs, config
  descriptors, archive/SBOM hashes and exact verified signed predicates/subjects.
  Docker containerd inspect ID need not equal config digest; do not rewrite claims.
- [ ] Consumer verification must use independently approved repository, SHA,
  run/attempt and exact workflow/main identity/issuer/event/ref. Use existing
  `scripts/release-images.py`; no insecure/log-skipping flags or candidate-tag trust.
- [ ] Retain `database_client_image` from the same approved seven-image manifest;
  all six workloads and migration Jobs use reviewed immutable digests. Separately
  pin controller/monitoring images. Verify metadata bindings without emitting keys.
- [ ] Historical run **44886817455 / attempt 1** and its seven images remain
  **verified but outdated**; reuse its evidence, not its digests for this candidate.
  No registry re-audit or signing/publishing was attempted here.

## Five-day deployment / billing / teardown runbook

**Not executable authorization.** Prerequisites above must be closed with real
receipts; any UNKNOWN means stop. Foundation provisioning, secret creation,
workload rollout and cleanup each require their own explicit authorization.

**Before first billable creation:** identify owner and backup operator; record
approved source SHA, account/region, exact preview inputs and Terraform scope,
start/stop times in UTC and IST, complete resource/retention inventory and a tested
cleanup path. Refresh stale account evidence and regenerate the offline verdict;
verify FREE/ACTIVE covers five days plus the cleanup safety window. Do not change
plans, subscribe to paid features or start to find out whether they are eligible.

**T0** is the first billable resource creation, including failed attempts,
bootstrap, controller startup and migrations. Set hard operating deadlines:
- Application traffic ends and teardown begins **no later than T0+108h**.
- Teardown completes **by T0+120h**. No day-6 extension under this final profile.
- Begin earlier on any cost, credit, reliability or ownership stop condition.
  If startup/acceptance stalls, consume less demo time; do not reset T0.

After separately authorized foundation setup, record actual operator/IRSA access,
CNI policy enforcement, NAT/endpoint DNS paths, private node placement, storage,
secrets and controller readiness. Execute the staged migration sequence above,
then workloads, then TGB. Only open demo traffic after all health/auth/role/CSRF
and capacity checks pass. Failed or partial steps stop progression; retain enough
resources/permissions to inspect and clean up safely. The runtime remains preview.

**Budget:** captured five-day pre-tax envelope **$84.87**, including $18 worst-case
RDS CPU-credit accrual, $15 variable allowance and $8 cleanup. Conservative
remaining credits **$50.01**. This is not a hard AWS cap or an all-in tax quote.
Do not authorize deployment with unknown tax treatment, credit exclusions,
variable-usage bounds, other-account burn or billing lag. No additional promo
credit/free allowance is assumed. Ten-day envelope $146.73 is rejected; the final
profile rejects six days even though its earlier arithmetic fit.

For each future fresh balance B, use:
- Effective ceiling **C=min($105, B−$29)**.
- Protect **$8 cleanup + $12 unposted-usage buffer** before stopping intake.
- Stop at projected accrued experiment spend **C−$20**, never below $0;
  include conservative unposted usage, rather than only a delayed billing total.
- At captured B=$134.88983: stop intake/start cleanup at **$85** or reported
  remaining credits **≤$49.89**, whichever comes first. Use a lower threshold
  when taxes, billing lag or cleanup exposure require it.
- Independently stop before starting/continuing if the forecast of **all-in final
  cost exceeds C**, or if any forecast component is unknown. No automatic enforcement
  or AWS alarm was installed. Do not wait for credits to hit $29 or for account closure.

Named operators must check at least every four hours and after each configuration
change: timestamped Free-plan balance, experiment accrued/unposted forecast,
known account-wide usage, remaining deadlines and cleanup exposure. A missing
check/operator, lost access, unavailable billing evidence, growing storage/logs,
failed migration, Pending/OOM/throttled pods or unexplained lease/job state means
stop and reconcile. Stage throttles are best effort: the nominal 50 requests/s
allows 21.6 million requests over 120h. It does not enforce the $15 allowance.
No concurrent tenant provisioning, scale-out, Kafka or optional service activation.

**Teardown sequence:** stop intake; reconcile jobs/leases/state locks and data
retention; remove TGB and wait for deregistration/finalizer while controller/IAM
still work; remove workloads/mounts and monitoring PVCs; handle EFS access points/
data and EBS volumes/snapshots; delete authorized RDS/backups/managed secret;
remove HTTP API/integration/VPC Link ENIs and ALB/listener/TG; remove nodes/ASG/LT
and EKS/access/OIDC resources; remove endpoints/NAT/ENIs and release EIP; then
network dependencies. Preserve bootstrap permissions/state until reconciliation
finishes. Finally review logs, ECR, S3 objects/versions/log buckets, secrets, KMS
pending deletions and retained artifacts. Never delete unrelated resources.

Use the [complete teardown checklist](deploy--BATCH37_2_3_FREE_PLAN_PREFLIGHT.md)
for every residual resource. Owner records retained IDs, expiry/daily burn, final
read-only absence checks and settled billing/credits. Terraform destroy success
alone is insufficient. No destroy was prepared or executed in this batch.

## Preview-disabled features

Tenant Terraform plan/apply/destroy; automatic worker/HPA scale-out; application
AWS IRSA/IMDS fallback; FinOps Cost Explorer/Budgets billing adapter; scheduled
AWS drift; Bedrock/guardrails; ESO sync/automatic application-secret rotation;
Argo Rollouts/progressive delivery; MSK/Kafka; WAF/Shield, optional certificates/
custom domains, Marketplace and all unreviewed AWS services. Manual ordered
rollout is allowed only after separate authorization; installing Argo CD would
need its own reviewed resource/compatibility/cost evidence.

## Verification and exact changes

**36 targeted offline tests passed**: final duration/expiry/quota/billing guards,
preview flags, migration isolation/order, monitoring TLS/network policies and
release signature/claim rejection logic. Offline calculation confirms 25 unique
migration names and application-only baseline/surge above. Preflight returns
expected **exit 2 / NO-GO**. Existing Terraform and schema passes are carried
forward; no Terraform/controller configuration changed, so those audits were not
repeated. No live acceptance, new registry signature verification or cloud test
is claimed.

Only this batch's files:
```text
scripts/free-plan-preflight.py
tests/test_free_plan_preflight.py
deploy/BATCH37_2_4_FINAL_PREFLIGHT.md
deploy/evidence/batch-37.2.4-final-inputs.json
deploy/evidence/batch-37.2.4-capacity-ordering.json
deploy/evidence/batch-37.2.4-verdict.json
```

**Final verdict: NO-GO.** Known quota headroom and offline ordering pass; unknown
feature/credit coverage, actual IAM/operator access, supported installed
controllers, secrets/CA/database readiness, network/capacity acceptance, fresh
signed source release and bounded/owned costs/cleanup remain blocking.
