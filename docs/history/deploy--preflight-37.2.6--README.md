> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.6 — preview capacity optimization

**Offline placement: CONDITIONAL PASS. Deployment: NO-GO.** Recommended preview:
2 fixed `t3a.large` workers, one EFS CSI controller, all six apps at two replicas,
unchanged requests/security/storage, all monitoring retained, serialized app
updates with `maxSurge=0,maxUnavailable=1`, migrations only while apps are stopped.
No AWS mutation, new release, Git write or full-architecture change performed.

## Bottleneck and alternatives

37.2.5 budgets remain proposals, not measurements: applications 1600m/2304Mi;
controllers/CSI/network/DNS/metrics plus monitoring 2270m/5448Mi. EBS controller
pair alone requests 420m/1344Mi; EFS pair 320m/832Mi; CSI node pairs together
280m/768Mi; monitoring 450m/1024Mi. CPU and memory both constrain the original pool.
Steady 3870m/7752Mi exceeds optimistic two-medium 3860m/7108Mi. Largest serialized
surge/live migration requires 4070m/8008Mi, above even raw CPU. Shrinking unmeasured
requests would manufacture a fit, so no requests were reduced.

| Two-node option | Placement policy/result | vCPU / captured quota | Secondary IPs / node; pod cap / node | Five-day envelope |
|---|---|---:|---:|---:|
| t3.medium, existing requests | steady FAIL; serialization alone fails | 4 / 8 | 15; 17 | $84.87 |
| t3a.large, full controller HA | steady FAIL CPU, even no surge | 4 / 8 | 33; 35 | $93.51 |
| **t3a.large, one EFS controller** | **steady + cold migrations fit; no surge required** | **4 / 8** | **33; 35** | **$93.51** |
| t3.large, same preview | same fit | 4 / 8 | 33; 35 | $95.81 |
| m6a.large, same preview | fits; design only, remove T-family credit specification first | 4 / 8 | 27; 29 | $97.03 |
| t3a.xlarge, full controller HA | app surge fits; cost FAIL | 8 / 8 | 56; 58 | $113.09 |
| t3.xlarge, full controller HA | app surge fits; cost FAIL | 8 / 8 | 56; 58 | $117.70 |
| m6a.xlarge, full controller HA | app surge fits; cost FAIL; launch template change needed | 8 / 8 | 56; 58 | $120.15 |
| c6a.xlarge, full controller HA | app surge fits; cost FAIL; launch template change needed | 8 / 8 | 56; 58 | $113.32 |

Selective removal alone also fails: one EFS controller plus disabling Grafana on
mediums totals 3610m/7080Mi but has **no feasible placement**, even with optimistic
3554Mi/node. Removing dashboard/alert/security functionality is not implemented.
A mixed-size list in one node group cannot guarantee a small/large pair, so it
is not a safe capacity commitment. No extra node group was introduced.

New read-only AWS Pricing GetProducts and EC2 DescribeInstanceTypes / offerings
responses are in `ec2-catalog.json` (2026-11-22T10:24:42Z). All seven new types are
offered in eu-west-1a/b/c; offerings are not launch capacity or Free-plan permission.
Applied standard On-Demand quota **8**, usage **0** come from the reused account
capture at **08:47:45Z**, not a fresh capacity reservation. Fixed 2-node MINIMAL
updates retain the existing no-surge node update policy; full four-vCPU pairs
leave zero vCPU quota headroom. Other quotas/feature gates are carried forward.

## Recommended profile capacity and safeguards

Conservative modeled node budget: **1930m CPU, 6627Mi memory, 35 pods, 33 pod IPs**.
Memory reserves use kubelet maxPods110 even though secondary-IP pod capacity is
35. Optimistic maxPods35 gives 7452Mi; neither value is observed allocatable.
[AL2023 reservation source](https://raw.githubusercontent.com/awslabs/amazon-eks-ami/main/nodeadm/internal/kubelet/config.go)
and [AWS instance/pod constraints](https://docs.aws.amazon.com/eks/latest/userguide/choosing-instance-type.html).
The model checks CPU, memory, pod slots, secondary IPs and per-app/node spread,
including indivisible singleton placement. It is not a scheduler/runtime test.

- Steady: **3710m/7336Mi, 32 pods, 26 non-host-network pod IPs**. Example nodes:
  1910m/3904Mi/16 pods/13 IPs and 1800m/3432Mi/16 pods/13 IPs.
  Total CPU headroom is only **150m**; no generic extra workload is admitted.
- Cold ordered migration: **2310m/5288Mi, 21 pods, 15 IPs**, fits.
- Largest app surge or migration beside running apps: **3910m/7592Mi**, fails CPU.
  All-app surge: **4510m/8488Mi**, fails CPU. No concurrent live migration allowed.
- Three proposed private /24 subnets each have 251 addresses before other ENIs.
  Six maximum worker ENIs/66 secondary addresses plus primary addresses are a
  theoretical pool budget, not observed subnet availability. Control-plane,
  endpoints, RDS and other ENIs still need actual subnet/IP checks.
- One EFS controller sacrifices controller redundancy, not EFS/RDS storage.
  EFS node agents and both EBS controllers remain. Provisioning/reconciliation
  pauses if that controller fails; wait for recovery, never bypass readiness.
- No node-failure capacity guarantee. Existing infrastructure PDB/lease/fencing
  remain intact. No forced drains or parallel controller updates while apps run.
- T3a Standard credits remain enforced, preventing surplus CPU charges but
  allowing throttling. Large baseline is 30% per vCPU, **1.2 vCPU total sustained**;
  3.71 requested vCPU is not measured CPU usage. Cold-start/load/credit acceptance
  is a blocker. [Official credit behavior](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/burstable-credits-baseline-concepts.html).

## Offline implementation and future ordering

`free-plan.tfvars.example` is a standalone alternative to the existing preview
example; do not pass both with conflicting values. It keeps the private network,
fixed worker count and blank operator/CIDR values. Terraform defaults are unchanged.
Use the pinned 37.2.5 installation inventory **except** EFS configuration must use
this directory's schema-checked configuration/hash and replicaCount1. No other
controller version, CRD, IAM policy, feature flag or sidecar budget changes.

The unbound deployment template opts into `preview_rollout_mode=serialized-no-surge`.
The scaffolder preserves it; renderer rejects this mode outside Free-plan preview.
Normal architecture retains surge1/unavailable0. HPA remains fixed2 and requests,
security contexts, TLS, secret handling, topology spread and app IAM restrictions
are unchanged. Values/ARNs/CIDRs/digests remain unbound rather than invented.

After separately authorized provisioning and acceptance: install pinned system
components and monitoring; verify actual complete pod requests and budget;
keep apps stopped; run existing ordered database/migration receipts; then admit
apps. For updates, quiesce outstanding operations and retain approvals, leases
and fencing; update **one app Deployment at a time**, wait for two Ready replicas
and terminated old pods before the next. No-surge can leave replacements Pending
until terminating pods release resources; do not relax requests/spread to hurry it.
Controller/node changes or subsequent migrations require maintenance, apps stopped
and a new phase budget. Do not perform a rolling full-release apply with migrations.

## Cost and remaining blockers

$93.51 = fixed $52.51 + conservative RDS CPU-credit ceiling $18 + variable allowance
$15 + cleanup $8. Includes unchanged **40Gi worker EBS + 20Gi monitoring EBS**, EKS,
RDS, NAT, single-AZ endpoints, private ALB, public NAT IPv4, EFS, KMS and secrets.
No free usage deducted; VPC Link networking/endpoint/traffic costs remain within
the prior model/variable allowance, not a new claim of unlimited free traffic.
Against captured credits $134.88983, conservative remaining credits **$41.37**,
$11.37 above the $29 reserve; $11.49 below the $105 cap. Tax, promotional coverage,
usage growth and posting delays remain unknown. This is an envelope, not a bill
or AWS hard limit. Keep existing $85 accrued/forecast and $49.89 remaining-credit
stop controls, $8 cleanup/$12 lag reserves and maximum five-day lifetime. Under
worst-case running spend, stop controls can require ending before five days.
No autoscaling, Unlimited credits, storage growth, extra nodes/services or Kafka.

**Unresolved:** actual Free-plan/feature/credit/tax gates; real operator/IAM/CIDRs,
secrets/DB CA/access and monitoring TLS manifests; third-party image acceptance
and a clean-source signed release. Provisioned-target checks still required for
allocatable/maxPods/CNI/zone spread, singleton/CSI PVC AZ placement, sustained
performance/credits, target health/private egress, migration receipts and teardown.
37.2.5/37.2.4 unknowns remain blocked; only the declared-budget capacity failure has
a conditional offline remedy. No deployment authorization is implied.

## Checks and exact batch files

**15 targeted tests passed** (14 capacity/render/inventory + 1 inherited fail-closed
preflight), including EFS addon schema, cached Helm/CRDs, unchanged requests/security,
IP exhaustion, phase rejection, placement fragmentation and unbound-input rejection.
Terraform dev **validate passed** with cached provider (sandbox local-socket retry);
preview tfvars format check passed via temporary `.tfvars` copy. No cloud/live or
unchanged Go/frontend tests were repeated. Initial project-venv collection lacked
jsonschema; successful tests used installed system Python dependencies.

Changed existing scripts: `scripts/check-two-node-scheduling.py`,
`scripts/render-kubernetes.py`, `scripts/scaffold-deployment-inputs.py`.
Changed existing tests: `tests/test_deployment_foundation.py`.
New: `scripts/compare-preview-capacity.py`, `tests/test_preview_capacity.py`, and
this directory's README, `ec2-catalog.json`, `capacity-comparison.json`,
`scheduling-profile.json`, `aws-efs-csi-driver-configuration.json`,
`deployment-bindings.template.json`, `free-plan.tfvars.example`, `offline-closure.json`.
Prior-batch changes remain untouched.
