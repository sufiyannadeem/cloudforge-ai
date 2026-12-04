> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.3 — Free-plan safe preflight

2026-11-22, `eu-west-1`. **DEPLOYMENT NO-GO.** No AWS mutations, plan upgrades,
Terraform plan/apply/destroy, publishing, commits or pushes. No paid Cost Explorer
queries. Tests were offline; AWS calls only captured read/catalog/quota evidence.
Batch 37.2.2 release/signature and application audits were not repeated.

## Eligibility matrix and exhaustive inventory

[Machine evidence](../reconciliation/artifact-catalog.json) (historical input `evidence/batch-37.2.3-preflight.json`; instance retained privately) records **166 resource
source declarations**, explicit literal IAM action patterns, SDK API intents,
controller managed-policy actions, relevant quota values, exact regional price
SKUs/rate codes, source hashes and unknown gates. This covers root Terraform,
bootstrap, the pinned VPC module, tenant generator branches and controller/runtime
APIs. Implicit EKS/ELB/ASG/RDS service-linked roles, generated ENIs, instance profiles,
AWS-managed EKS private DNS zone, KMS grants and CSI-created EFS access points/EBS
volumes are also included in the matrix below. Source declarations are not a plan: conditional module resources are not
silently counted as provisioned. Provider-internal API discovery and actual write
entitlements remain unverified; the preflight fails closed on those unknowns.

Current account: **FREE / ACTIVE**, **$134.88983** credits, expiry **2027-03-27**.
Read inventory: 0 EC2 instances/EBS/ENIs/EIPs/NAT/endpoints, EKS/RDS/ALBs/HTTP APIs/
VPC Links/EFS/ECR/KMS/Secrets/S3 buckets; 1 default VPC; 4 IAM roles. No deployed
application or secret readiness can be claimed. Other Regions/unposted billing
are not fully inventoried, so account-wide reserve is not guaranteed.

**F** below means the service is listed as available on Free plan, not that every
feature/API is approved or free. Standard eligible usage consumes the verified
Free Tier balance; exact account-specific coverage/feature exclusions remain a
required gate. No additional promotional credits are counted: Free accounts are
not eligible for other promotional credits/discounts. No legacy 750-hour or
12-month trial allowance is subtracted from the costs.

| Proposed resource / feature / dependency | Eligibility / region / quota evidence | Disposition |
|---|---|---|
| VPC, DNS attributes, DHCP association, 3 public + 3 private subnets, route tables/associations/routes, default SG/NACL, IGW | F; eu-west-1 read succeeds, VPC 1/5, ENI 0/5000 | Include; VPC module also manages new VPC's default SG/NACL/route table. Existing account default VPC is not adopted. |
| One public NAT + one EIP; private workers | F VPC/EC2; NAT 0/5 per AZ, EIP 0/5 | Include explicit profile; NAT and IPv4 plus processing/cross-AZ charges. Workers remain private. |
| Three interface endpoints: STS, EC2, CloudWatch metrics; endpoint SG/private DNS/ENIs | F PrivateLink; all three exact service names returned in eu-west-1 | Proposed single-AZ, 3 endpoint ENIs. No HA guarantee; IAM/CE/Budgets are not covered. |
| EKS 1.35, KMS envelope encryption, control-plane logs, operator access entry/policy, OIDC provider | F EKS/KMS/IAM/Logs/STS; prior version check standard support to 2027-03-27; cluster 0/100 | Include; no implicit creator admin; explicit reviewed role and restricted CIDRs required. |
| One managed node group/ASG, launch template, 2 AL2023 AMD64 t3.medium, 2×20Gi encrypted gp3 | F EC2/ASG/EBS; t3.medium offered in 3 AZs; quota 8 vCPU, usage 0; node-group quota 30/cluster | Fixed **2/2/2** preview profile uses 4 vCPU. Standard CPU credits avoid EC2 surplus fees; MINIMAL update has no surge. Requests do not prove sustained CPU capacity. |
| EKS/node service-linked roles, IAM roles/policies/attachments, instance profile, EBS KMS grants and node ENIs | F IAM/EC2/KMS; global IAM read succeeds, roles 4/1000, managed policies 0/1500 | Implicit dependencies included; controller roles/policies still need reviewed exact trust/conditions. No blanket PassRole. |
| VPC CNI, CoreDNS, kube-proxy, EFS CSI, EBS CSI, LBC, Metrics Server | AWS add-on catalog compatibility from 37.2.2; EKS/EFS APIs F | Pin supported chart/image/CRDs/IRSA before deployment. LBC Shield/WAF/WAFv2 explicitly disabled; no optional ACM/Cognito integration. |
| Autoscaler, Argo CD, ESO, optional Rollouts | Non-AWS software; compute/API dependencies still count | No Autoscaler needed for fixed preview pool. ESO removed from preview via preseeded Secrets; Argo optional/manual ordered release, Rollouts off. Existing full mode retains ESO and its compatibility blocker. |
| Internal ALB, listener, IP TG, registration/health checks, SG rules, TGB | F ELB/EC2; ALB 0/50, TG 0/3000 | Include; Terraform ownership retained; no internet-facing ALB, WAF, Shield, reserved LCUs, public ALB IPv4 or custom certificates. |
| HTTP API, integration, 2 routes, default stage, throttle/access logs, VPC Link + ENIs | F API Gateway/Logs/VPC; VPC Link V2 0/10 | Include; same Region/account; default managed TLS domain. HTTP API VPC Link is not an interface-endpoint hourly charge. |
| Single-AZ PostgreSQL db.t4g.small, 20Gi gp3, parameter/subnet groups/SG, managed password/rotation, 7-day backup | F RDS/Secrets/KMS; DB 0/40, subnet groups 0/50 | **16.16 unavailable**; **16.15** verified orderable with gp3 in eu-west-1 AZs. Automatic storage growth disabled. T4g surplus CPU still chargeable. |
| EFS standard/bursting + 3 mount targets/SG + KMS key; CSI access points/PV/PVC | F EFS/KMS; FS 0/1000, mount targets per AZ 1/FS | Include 10Gi assumption; PVC size is not a usage cap. CSI StorageClass, encrypted mounts, access points and reclaim policy must be reviewed. |
| S3 state bucket, versions, SSE-S3, public block, TLS policy, lifecycle, separate access-log bucket/delivery policy | F S3; 0 buckets read | Both buckets are prerequisites. Backend lock objects use same runtime identity. No DynamoDB lock table, Object Lock, replication or Glacier restore proposed. Existing bootstrap role trust is not inferred. |
| Five optional ECR repos/lifecycle/basic scanning; public ECR bootstrap images | F ECR; private repos 0/100000 | Existing foundation still declares five repos, but release source remains GHCR; empty repos do not imply image mirroring. No enhanced Inspector scan, cross-Region replication or pull-through cache. |
| 15 application Secrets Manager entries + 1 RDS-managed secret, exact KMS decrypt/key policies; preseeded Kubernetes Secrets | F Secrets/KMS; secrets 0/500000 | Preview deployer preloads exact names/keys through an approved secret channel. No raw secrets rendered or retrieved here. No ESO/secret-sync workload role or auto-rotation claim. Credentials/principals/CA remain unavailable. |
| Prometheus/Grafana/KSM/Alertmanager, monitoring PVC (20Gi assumption), logs/metrics/S3 requests | F EBS/CloudWatch/Logs/S3; log-group quota 1M | Self-managed monitoring, not AMP/AMG. Actual TLS, storage, scrape limits and resource inventory required; no third-party Marketplace subscription. |
| FinOps CE/history/resource-level data/forecasts, Budgets, Tagging, CloudWatch metrics; STS; Pricing API | Services documented; global APIs have endpoint/price/feature caveats | **Billing adapter disabled in preview before SDK clients are constructed.** No CE enablement or queries; no budget/action/report creation. Pricing catalog used read-only for this preflight. |
| Tenant EC2/VPC/S3/RDS/EKS/ALB generation, provisioner IAM, scheduled drift, Bedrock/guardrails | Extra resources/APIs beyond baseline | **Excluded from preview**: Terraform read-only forced, app IRSA absent, scheduled drift/AI off. Full provisioning mode requires a separate feature/egress/budget review. |
| Amazon MSK / Kafka Connect / broker APIs | **Paid-plan only** in AWS list | **EXCLUDED**, no calls or Terraform added. No upgrade. |
| Optional paid/new services: Kinesis, Redshift, MemoryDB, Marketplace, Organizations/Control Tower, Savings Plans/reservations, domains, VPN/TGW/Network Firewall, provisioned EKS/Auto Mode/Fargate, AMP/AMG, GuardDuty/Inspector | Not selected or not verified for the exact feature | **EXCLUDED**. VPC module Redshift/ElastiCache/VPN/Outposts/flow-log branches are default-disabled; any activation invalidates this inventory/budget. |
| GHCR, chart/image registries, GitHub/OIDC signing verification, DNS/CA distribution, local CLI/operator workstation | External dependencies, not AWS-credit funded | NAT needed by kubelet/controllers for external images; no publishing. No secrets or IAM identity inferred from names. |

Official sources:
[service eligibility and Paid list](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html),
[Free-plan rules and auto-upgrade triggers](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html),
[credit terms/exclusions](https://aws.amazon.com/awscredits/),
[account-plan API](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_freetier_GetAccountPlanState.html),
[EKS private dependencies](https://docs.aws.amazon.com/eks/latest/userguide/private-clusters.html),
[EKS access entries](https://docs.aws.amazon.com/eks/latest/userguide/access-entries.html).
The new-sign-up service list is service-level evidence; it is not proof that its
project SCP model is installed on this account. No account controls were changed.

## Focused fixes and remaining prerequisites

- Added review-only `free-plan.tfvars.example`: NAT + three private endpoints,
  2 fixed workers, explicit operator role/CIDRs. Default dev max is now 3 rather
  than 4; preview max is 2. Launch template selects encrypted/deletable 20Gi gp3,
  IMDSv2/hop limit 1 and T3 Standard credits. MINIMAL updates avoid the default
  multi-AZ surge; infra PDB still requires deliberate lease-aware drain.
- EKS API access entries replace implicit creator admin. Wildcard/empty public
  CIDRs and missing operator role fail Terraform preconditions. This is an IAM
  role prerequisite; the current IAM user is not silently made cluster admin.
- EKS control-plane log retention is now 7 days. RDS pin corrected to regional
  orderable 16.15; automatic storage growth removed from the capped footprint.
- `free_plan:true` rendering requires preseeded Secret key metadata, two replicas,
  no app AWS roles/provisioner, AI/drift/Rollouts off and Terraform read-only.
  FinOps billing adapter is explicitly off; no IMDS fallback. This is a limited
  preview, not a claim full AWS provisioning/FinOps functionality works.
- Scaffolder now **requires `--bindings`** containing actual reviewed `roles`,
  `provisioner_role_arn`, `state_bucket`, `secrets`, `egress_cidrs` and preview
  flags/key lists. No fabricated ARN suffixes/role names/bucket or egress inference.
  Use Terraform outputs for ALB CIDRs/public origin. Metadata validity still does
  not establish existence. No bindings with secret values may be committed.
- Private STS/EC2/metrics endpoints resolve to VPC IPs matching NetworkPolicy;
  NAT alone would not fix application default-deny. Controllers/kubelet use NAT.
  Application IAM/global billing/S3 provider execution is excluded, rather than
  falsely claiming three endpoints cover all AWS APIs. Full runtime needs its own
  approved private API/egress path. Network packet/DNS acceptance remains unknown.
- Example deny policy blocks MSK, upgrades, Organizations/Control Tower and
  subscription/reservation purchases. It was **not attached** and does not claim
  to stop every upgrade channel. Never join auto-upgrade programs. No permission,
  plan upgrade or resource creation was attempted to test eligibility.

## Verified-rate 5/6/10-day scenarios

Regional AWS Pricing API dimensions are preserved in the evidence JSON. EKS
standard support $0.10/hour is from its official pricing page (Pricing API query
for EKS timed out; not mislabeled successful). Selected rates: EC2 t3.medium
$0.0456/hour; RDS small $0.035/hour; NAT $0.048/hour plus $0.005 IPv4/hour; ALB
$0.0252/hour; interface endpoints **$0.011/AZ-hour**; EBS gp3 $0.088/Gi-month;
RDS gp3 $0.127/Gi-month; EFS $0.33/Gi-month; KMS $1/key-month; Secrets $0.40/month.
Monthly storage/keys/secrets prorated over 730h, no free allowance deduction.
Assume 40Gi node + 20Gi monitoring gp3, 20Gi DB, 10Gi EFS, 3 keys, 16 secrets.

T4g RDS cannot be put in Standard CPU-credit mode; conservatively reserve **full
2-vCPU × $0.075/vCPU-hour** for every running hour, with no earned-credit deduction.
EC2 T3 Standard can throttle; measured capacity is still a gate. No extra node or
resource provisioning allowed. Count duration from the first billable creation,
including startup/migration hours, not from when the UI becomes ready.

| Continuous window | Fixed services/storage | RDS CPU ceiling | Variable allowance | Cleanup allowance | Total envelope | Credits left, conservative | Arithmetic |
|---|---:|---:|---:|---:|---:|---:|---|
| 5 days | $43.87 | $18.00 | $15 | $8 | **$84.87** | **$50.01** | Within $105 / $29 reserve |
| 6 days | $52.64 | $21.60 | $15 | $8 | **$97.24** | **$37.64** | Within $105 / $29 reserve |
| 10 days | $87.73 | $36.00 | $15 | $8 | **$146.73** | exhausted before completion | **NO-GO** |

These are verified-rate **pre-tax usage** arithmetic scenarios, **not verified hard caps**.
Account tax treatment is unknown; an all-in $105 cap cannot be certified. The
$15 allowance must bound API calls/LCUs, NAT/endpoint GB, cross-AZ/internet transfer,
S3 requests/versions, Secrets/KMS calls, monitoring/log ingestion/storage and backup
excess. EFS, logs, request volume and billing lag are not currently hard-limited;
no remaining unknown is treated as free. RDS credits can also settle on shutdown.
$8 cleanup allowance needs a named owner and short cleanup window with retention
accounted for. Budgets/alerts alone cannot enforce a hard $105 cap. The $29 reserve
must also cover other-account activity, unposted usage and post-teardown retention.
Do not rely on Free-plan exhaustion as a kill switch: the account can close.

For a future supervised run: prefer 5 days, no extension beyond day 6 without a new
preflight. Check account balance/usage frequently; stop intake and start cleanup
by **$85 accrued/projected experiment cost** or **$49.89 remaining credits**,
earlier if billing lag/cleanup exposure is higher. Final cost ceiling $105 leaves
$29.88983 at the captured balance. No automation or alarm was created here.
Taxes, non-eligible services and non-Free-Tier promotional coverage are not
promised. A 10-day deployment cannot be approved for this footprint/cap.

Pricing references: [EKS](https://aws.amazon.com/eks/pricing/),
[EC2/EBS](https://aws.amazon.com/ebs/pricing/),
[RDS PostgreSQL/CPU credits](https://aws.amazon.com/rds/postgresql/pricing/),
[VPC](https://aws.amazon.com/vpc/pricing/),
[ELB](https://aws.amazon.com/elasticloadbalancing/pricing/),
[Secrets](https://aws.amazon.com/secrets-manager/pricing/),
[KMS](https://aws.amazon.com/kms/pricing/),
[EFS](https://aws.amazon.com/efs/pricing/),
[HTTP API](https://aws.amazon.com/api-gateway/pricing/).

## Optional Kafka decision — no implementation

**Local Compose: feasible, conditional GO for an approved experiment only.** A
single Apache Kafka KRaft combined broker/controller, private Compose network,
localhost-only 9092 and a named data volume is sufficient to explore event flow.
Plan roughly 0.5–1 vCPU and 1–2Gi RAM plus page cache and a bounded 5–10Gi volume;
these are planning allowances, not vendor minimums. Need approved pinned image,
listeners/health checks, disk/retention cap and producer/consumer client choices.
No Compose service, image pull, topic or client dependency was added.

**EKS Kafka: NO-GO for the capped preview.** Even a one-broker planning request
of 1 vCPU/2Gi/10Gi gp3 consumes substantial space beside the application's 1.6
vCPU/2304Mi requests, controllers and monitoring on two 2-vCPU/4Gi nodes. A three-
broker starting allowance is 3 vCPU/6Gi/30Gi before replication/controller/page
cache overhead; it exceeds spare capacity and requires a newly costed footprint.
Single broker is not durable/HA audit storage. Apache warns combined KRaft mode
is unsuitable for critical deployments. MSK remains excluded regardless of credits.

Deployment/audit events also need transactional outbox delivery, stable event IDs,
idempotent consumers, schema evolution, retries/DLQ, TLS/SASL/ACLs, partition and
retention sizing, monitoring, upgrade/backup/restore ownership. Kafka does not
make existing database audit history immutable or solve dual-write consistency.
Keep current PostgreSQL durable jobs/history for this preview.
Sources: [official Docker/Compose examples](https://github.com/apache/kafka/blob/trunk/docs/getting-started/docker.md),
[KRaft operations](https://kafka.apache.org/44/operations/kraft/).

## Complete teardown checklist — review only, not executed

- [ ] Name an owner, first-billable start time, day-5/day-6 deadline and usage/credit
  stop thresholds. Reserve cleanup capacity before starting. Never upgrade.
- [ ] Stop new Terraform/deployment/job/event intake; inspect queued/running jobs,
  approvals, leases and remote locks. Finish/cancel safely, reconcile uncertain
  AWS side effects and backups. Never force-unlock a live operation or replay it.
- [ ] Remove TGB and wait for finalizer/target deregistration while LBC, Service,
  nodes, IAM and networking are still available. Verify no controller-created ALB,
  NLB, TG, Service LoadBalancer, WAF/Shield attachment or finalizer remains.
- [ ] Delete application/migration workloads and optional Argo resources. Remove
  preseeded runtime Secrets and any transient operator files safely; do not log
  values. Expire sessions/keys only under reviewed credential ownership.
- [ ] Unmount EFS before deleting CSI/controller pods. Review PV/PVC reclaim and
  remove access points/data/mount targets/filesystem explicitly as approved. EFS
  PVC capacity is not a cap; ensure no retained growing storage remains.
- [ ] Remove monitoring pods/PVCs and EBS CSI resources after volume detach. Check
  node root gp3 delete-on-termination plus all orphan data volumes/snapshots/AMIs.
- [ ] Review any RDS backup/export requirement. Decide final snapshot retention
  explicitly: dev defaults skip it. Delete DB, automatic backups, manual/final
  snapshots and exports only as authorized; review managed-secret deletion and
  surplus CPU-credit settlement. Stopping RDS alone is not teardown.
- [ ] Remove API routes/stage/integration/API, VPC Link and its ENIs; wait for
  deletion. Then Terraform-owned ALB listener/TG/ALB and SG references can clear.
  The VPC Link must not hold subnet/SG/network dependencies.
- [ ] Delete node group/ASG/instances, launch-template versions and EKS; check
  node/control-plane/endpoint ENIs. Remove access entries/policy association,
  OIDC provider and workload/controller role policies only after dependencies.
- [ ] Delete interface endpoints and SGs; NAT gateway and its ENI; **release EIP**
  after gateway deletion; check no idle IPv4 remains. Remove routes/associations,
  subnets, IGW and dedicated VPC/default SG/NACL/route table. Leave account default
  VPC and unrelated resources alone. No route to an absent NAT is completion.
- [ ] Remove ECR images/manifests only if approved; `force_delete=false` requires
  explicit handling before repo deletion. Do not delete shared GHCR releases.
- [ ] Review log groups, retention/subscriptions, S3 access logs/state/noncurrent
  versions/delete markers/multipart uploads. Preserve a private recovery receipt
  before removing state; empty/delete state/log buckets only with explicit approval.
  Bootstrap `force_destroy=false` is intentional. Keep roles while cleanup needs them.
- [ ] Review Secrets Manager recovery windows and RDS-owned secret handling;
  verify eventual deletion/retention. Schedule customer KMS key deletion only when
  no needed ciphertext remains; wait through deletion windows and remove aliases.
  Do not delete shared AWS-managed keys or service-linked roles used elsewhere.
- [ ] Remove optional alarms/budgets/reports/schedules only if experiment-owned;
  none were created here. For a later local Kafka trial, separately remove its
  Compose containers/volumes after exporting only approved data; none exist here.
- [ ] Re-run read-only inventory for every proposed service and relevant Region;
  distinguish AccessDenied from absence. Check ASGs, EC2/EBS/EIPs/ENIs, EKS,
  RDS/backups/snapshots, EFS/access points, ALB/TG, API/VPC Links, endpoints/NAT,
  ECR, S3 versions, logs, secrets and KMS pending deletions. Record retained owners,
  expiry dates and remaining daily burn. Confirm billing/credits after usage posts.
- [ ] Close only after no unintended billable resources remain, retained artifacts
  are within allowance and total experiment cost ≤$105 with credits ≥$29.
  A successful Terraform destroy or account auto-closure is insufficient evidence.

## Targeted validation and verdict

Run the offline gate:

```sh
python3 scripts/free-plan-preflight.py --evidence deploy/evidence/batch-37.2.3-preflight.json
```

It intentionally exits **2 / NO-GO**. Missing/stale evidence, Paid plan, unknown
feature gates, changed resource sources, new Paid dependencies or a duration
outside the cap fail closed. Source inventory must be regenerated after code or
module updates. No automatic remediation or deployment command exists in this tool.

Remaining blockers: exact service-feature/credit/write entitlements; reviewed
existing operator role/CIDRs; supported pinned controller IAM/CRDs; actual secret
keys/principals/CA and state/log buckets; live private DNS/network/teardown
acceptance; sustained T3 Standard resource capacity; fresh signed source release;
measured/limited variable usage, named teardown owner and account-wide billing lag.
These cannot be marked complete using offline checks or empty read inventories.

Five and six days fit the **conditional** arithmetic envelope; ten days does not.
**No scenario is currently approved to deploy.** Preflight changes close unsafe
configuration assumptions without asserting cloud-side readiness.

Changed in this batch:

```text
deploy/BATCH37_2_3_FREE_PLAN_PREFLIGHT.md
deploy/evidence/batch-37.2.3-preflight.json
deploy/free-plan-deny-policy.example.json
deploy/kubernetes/free-plan-controller-values.example.yml
infrastructure/terraform/environments/dev/eks.tf
infrastructure/terraform/environments/dev/variables.tf
infrastructure/terraform/environments/dev/rds.tf
infrastructure/terraform/environments/dev/outputs.tf
infrastructure/terraform/environments/dev/private_endpoints.tf
infrastructure/terraform/environments/dev/free-plan.tfvars.example
scripts/render-kubernetes.py
scripts/scaffold-deployment-inputs.py
scripts/free-plan-preflight.py
services/finops-service/app/aws_finops_client.py
services/finops-service/app/test_free_plan_policy.py
tests/test_deployment_foundation.py
tests/test_free_plan_preflight.py
```


Validation results: **61 targeted Python tests passed** (57 preflight/rendering,
4 FinOps guard/client regressions); **55 Free-plan preview objects** validated
against cached strict Kubernetes 1.35 schemas; dev Terraform fmt/validate and
bootstrap validate passed. The offline preflight returned the expected **NO-GO**
with all unknown readiness/coverage gates preserved. No Go/frontend code changed
in this batch, so their completed 37.2.2 suites were not repeated.
