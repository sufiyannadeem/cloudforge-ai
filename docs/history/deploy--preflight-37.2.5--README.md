> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.5 — offline installation preparation

**NO-GO.** Uses Batch 37.2.4 account/release/cost evidence without repeating those
audits. New reads only fill missing package/schema, exact IAM document, public CA,
image-manifest and instance-type metadata. Nothing was installed, published,
committed, pushed or dispatched; no AWS mutation or plan upgrade occurred.

## Exact installation inventory

[installation-inventory.json](../reconciliation/artifact-catalog.json) (historical input `installation-inventory.json`; instance retained privately) records exact versions,
public artifact checksums, linux/amd64 image/config digests, selected configuration
files and IAM document/version snapshots. All cached artifacts are hash checked.

| Component | Exact pin / ownership |
|---|---|
| VPC CNI | `v1.22.4-eksbuild.14`, EKS managed add-on; network policy **strict**, pod ENI/prefix delegation off |
| CoreDNS | `v1.13.2-eksbuild.75`, EKS managed add-on; 2 replicas |
| kube-proxy | `v1.35.3-eksbuild.69`, EKS managed add-on; per-node DaemonSet |
| EFS CSI | `v3.6.0-eksbuild.1`, EKS managed add-on; 2 controllers + per-node agents, explicit sidecar requests |
| EBS CSI | `v1.68.1-eksbuild.1`, EKS managed add-on; 2 controllers + per-node agents; Kubernetes node metadata avoids IMDS hop-limit dependency |
| Metrics Server | `v0.9.1-eksbuild.2`, EKS managed add-on; 1 replica, resizer off |
| LBC | Helm **1.14.1**, app **v2.14.1**, cached chart SHA256 `5b9f5bf3d7295d0c61eda2a7aea8c7f3369d51eca406c3dc032b84eacc3893d3`; platform manifest digest in values/inventory |
| Monitoring | Prometheus **v3.5.0**, Grafana **12.1.1**, Alertmanager **v0.28.1**, kube-state-metrics **v2.20.0**; exact platform digest references in [monitoring-budget.json](../reconciliation/artifact-catalog.json) (historical input `monitoring-budget.json`; instance retained privately) |

All **six exact EKS add-on versions** were returned as compatible with Kubernetes
1.35 in eu-west-1. Their configuration JSON passes the schema returned for that
exact version. AWS-managed addonVersion pins the vendor package: private vendor
image IDs and vendor-managed CRD bytes must be read back after installation;
local hashes were not invented. This includes CNI PolicyEndpoint CRDs. No Pod
Identity agent, Autoscaler, ESO, Argo CD, Rollouts, snapshot controller or Kafka
is added to this fixed preview.

LBC chart bytes match the published chart-index digest. Install only the cached
core `IngressClassParams`/`TargetGroupBinding` CRDs; Helm uses **skip-crds** so its
Gateway/Global Accelerator CRDs are not installed. The pinned controller defaults
**AGAController=true**: values now explicitly disable AGA, ALB/NLB Gateway API,
Service LoadBalancer controller, capacity reservation, Shield and both WAF modes.
Helm rendering confirms the switches and `version@sha256` image reference.
Terraform continues to own the internal ALB/listener/TG. No Ingress is prepared.
The previous generic Free-plan values example now carries these exclusion flags.

Chart/package availability and image-byte hashes do **not** establish third-party
signature, vulnerability or complete 1.35 runtime acceptance. The LBC minimum
Kubernetes version is not an upper-version certification. Monitoring security/
support acceptance and native-TLS workload/Service/scrape/retention integration
remain offline work; no Compose-local endpoints were claimed to work in EKS.

IAM: source policy documents are cached at the **versions already observed in
37.2.4**, with file and canonical document hashes. AWS-managed policy ARNs are
mutable; compare default version/document before future attachment and block on
change. Node role retains existing CNI/ECR permissions; no app IRSA is enabled.
Controller roles use exact namespace/ServiceAccount IRSA subjects and audience,
with regional-STS annotations; LBC also sets the regional STS environment variable.
The LBC **installation policy candidate** is
[the target-scoped template](../reconciliation/artifact-catalog.json) (historical input `artifacts/iam-lbc-target-group.template.json`; instance retained privately): read
inventory plus RegisterTargets/DeregisterTargets only. Its Resource is null until
the actual TG ARN is supplied. No SG mutation, CreateLoadBalancer or optional
service write permission is granted by this candidate. Target-scoped policy
acceptance requires live reconciliation; AccessDenied must not silently widen it.
Upstream broad policy copies are references, not an attachment instruction.
Do not auto-overwrite/adopt bootstrap self-managed add-ons without ownership review.

Sources: [AWS add-on version API](https://docs.aws.amazon.com/eks/latest/APIReference/API_DescribeAddonVersions.html),
[add-on configuration API](https://docs.aws.amazon.com/eks/latest/APIReference/API_DescribeAddonConfiguration.html),
[chart index](https://aws.github.io/eks-charts/index.yaml),
[pinned LBC feature gates](https://github.com/kubernetes-sigs/aws-load-balancer-controller/blob/v2.14.1/pkg/config/feature_gates.go).

## Two-node placement result — infeasible proposed budget

[scheduling-profile.json](../reconciliation/artifact-catalog.json) (historical input `scheduling-profile.json`; instance retained privately) fixes requests for **all CSI
sidecars**, CNI policy agent, DNS, proxy, LBC, Metrics Server, all six applications
and Prometheus/Grafana/Alertmanager/KSM. It retains controller pairs and the
existing application spread rules; it does not silently reduce HA or monitoring.
No node exporter was in the existing monitoring proposal, so none is hidden in
this budget. Monitoring storage is 16+2+2Gi, within the existing 20Gi assumption.

[scheduling-result.json](../reconciliation/artifact-catalog.json) (historical input `scheduling-result.json`; instance retained privately):

| Phase | Pods | CPU requested | Memory requested | Result |
|---|---:|---:|---:|---|
| Cold, largest ordered migration; no old application release | 22 | 2.47 vCPU | 5704Mi | Fits the optimistic model only; volume zones/runtime unverified |
| Steady state, all workloads | 33 | **3.87 vCPU** | **7752Mi** | Exceeds optimistic allocatable |
| Concurrent application surge | 39 | **4.67 vCPU** | **8904Mi** | Exceeds even raw two-node hardware |
| Serialized infrastructure/AIOps surge | 34 | **4.07 vCPU** | 8008Mi | Exceeds raw CPU |
| Largest migration beside running old release | 34 | **4.07 vCPU** | 8008Mi | Exceeds raw CPU |

EC2 metadata confirms t3.medium 2 vCPU/4096Mi, 3 ENIs/6 IPv4 per ENI. Raw pool is
4000m/8192Mi. The deliberately optimistic AL2023 secondary-IP fallback model uses
1930m/3554Mi per node (70m kube reservation; memory 4096−(11×17+255)−100).
This is **not observed allocatable or a claim actual maxPods=17**. Managed-node
bootstrap caps/AMI configuration can differ, and actual physical memory and
reservations can make capacity lower. Even optimistic aggregate limits fail;
backtracking also enforces per-node spread and catches fragmentation.
[Node limits](https://docs.aws.amazon.com/eks/latest/userguide/choosing-instance-type.html),
[nodeadm reservation calculation](https://github.com/awslabs/amazon-eks-ami/blob/main/nodeadm/internal/kubelet/config.go).

Migration Jobs are not run together: there are **five ordered jobs**
(project, infrastructure, deployment, AIOps, grants). The original 25 unique Go SQL
receipt/isolated-secret ordering remains unchanged. Rerunning the migration stage
while the old release runs is not a feasible workaround. Serializing application
rollouts alone also does not fix the baseline or the 200m surge. Infra PDB=0 and
lease-aware drain still prevent casual destructive maintenance.

**An offline capacity decision is required**, not an AWS quota increase by
assumption: right-size using measurements, deliberately change the component/HA
profile, or review a larger/extra-node footprint with a new quota/cost assessment.
No requests, node count, replica policy or $105/$29 restrictions were changed to
force a PASS. Requests are planning values, not measured utilization; standard T3
credit throughput, enabled vendor sidecars, CNI/IP limits, EBS AZ binding and actual
node allocatable require later readback. The existing five-day $84.87 envelope is
not proof this workload fits and is not approval to spend.

## Non-secret templates — intentionally unbound

- [Operator/IRSA/CIDRs](../reconciliation/artifact-catalog.json) (historical input `operator-iam-cidr.template.json`; instance retained privately): actual operator/trusted
  principal, node/cluster/controller role ARNs, OIDC provider/issuer and public
  egress CIDRs are null/empty. Fill exact same intended-account metadata; no
  wildcard CIDR/namespace subject or guessed role name. The trust policy is a
  non-applicable template until issuer, Federated ARN and ServiceAccount subject bind.
- [Target/storage/CA bindings](../reconciliation/artifact-catalog.json) (historical input `target-bindings.template.json`; instance retained privately): real outputs for
  VPC/subnets/internal listener/TG/API origin/EFS/state/log buckets/RDS endpoint/CA
  identifier remain null. EBS class uses WaitForFirstConsumer + encrypted gp3;
  EFS uses TLS and UID/GID 1000 from the current infrastructure pod. Reclaim
  policies/volume zones remain subject to owner approval and teardown review.
- [Deployment bindings](../reconciliation/artifact-catalog.json) (historical input `deployment-bindings.template.json`; instance retained privately): exact required Secret
  names/keys, two replicas, preseeded mode, no app roles/provisioner, no AI/drift/
  Rollouts. Secret ARNs/image digests/target values remain null. No passwords,
  private keys, DSNs or generated credentials are included. Production renderer
  rejects the unbound template. Use a private approved secret channel, never Git.
- [Public RDS CA](../reconciliation/artifact-catalog.json) (historical input `artifacts/rds-eu-west-1-bundle.pem`; instance retained privately) and
  [ConfigMap](../reconciliation/artifact-catalog.json) (historical input `artifacts/rds-ca-configmap.yml`; instance retained privately): actual AWS eu-west-1 trust bundle,
  SHA pinned, all three certificates parse and are unexpired. Created RDS
  CACertificateIdentifier, hostname and verify-full chain must still match it.
  An RDS-managed master secret is not a runtime or migration DSN.

CA source: [AWS regional truststore](https://truststore.pki.rds.amazonaws.com/eu-west-1/eu-west-1-bundle.pem).
Nothing was read from `.env` or Secrets Manager values. Controller/monitoring
certificate **private keys are not synthesized into target bindings**. Helm tests
use isolated throwaway render certificates, not deployment credentials.

## Clean-source release and immutable mapping

[current-release-images.template.json](../reconciliation/artifact-catalog.json) (historical input `current-release-images.template.json`; instance retained privately) has
all seven candidate image references, revision and run/attempt **null**; existing
consumer rejects it. It has no fallback to historical digests. Historical seven
images/run 44886817455 remain verified but outdated per 37.2.2; no registry re-audit.
Third-party controller/monitoring image hashes above are separate from CloudForge
release signatures and must not be substituted for application images.

Checklist (prepared, not executed):
1. Review all current tracked/untracked source and new installation/binding files;
   keep real target values/credentials/state/plans out of Git. HEAD f7024b3 does not
   identify the dirty source. Include migrations 012/013, jobs/leases/fencing,
   frontend origin/polling and FinOps preview guard in the intended candidate.
2. An explicitly authorized maintainer later creates a clean approved full main
   revision. No commit/push/dispatch occurs here. Freeze public artifact hashes,
   IAM copies/configurations and chosen capacity profile at that revision.
3. Complete current-source tests/security and controller/monitoring acceptance;
   resolve capacity before deploying. Existing unchanged workflow builds/scans
   all seven exact archives; only separately authorized protected publication
   signs/attests them, without rebuilding. Do not reuse stale SHA labels.
4. Record approved source SHA/run/attempt, real registry manifest/config digests,
   scan/SBOM/archive hashes and signature/predicate receipts for all seven. Verify
   independently trusted workflow/main identity, issuer, repository/event/ref and
   exact subject. No candidate tags, fabricated hashes or insecure verification.
5. Populate candidate mapping from that verified manifest, then use existing
   release consumer and renderer. Workload/migration digests agree; PostgreSQL is
   retained as database_client_image. Never replace signed Docker inspect IDs
   with config digests: containerd can use manifest IDs. No publish was attempted.

## Remaining blockers: offline versus actual target

**Offline/owner actions still possible:** choose a feasible capacity/rollout
profile; supply real operator egress/trust metadata; finish native-TLS monitoring
manifest/service/scrape/retention integration against these resource budgets;
review third-party image security/support/signature acceptance; approve clean
source and later authorize its signed release. These are not mislabeled as
requiring AWS provisioning. Unknown credit/tax/feature gates from 37.2.4 stay blocked.

**Requires actual provisioned target/readback:** state/log buckets and IAM role
existence/trust; EKS access/OIDC; installed managed-addon imageIDs/CRDs/RBAC;
LBC target-scoped reconcile; real node allocatable/maxPods/AMI/IP/zone/credit
performance; CSI mounts/EBS zone binding; RDS CA/endpoint/principals/DSNs and
Secret readiness; actual migration receipts/grants; NAT/private DNS/policies,
VPC Link/private listener/healthy pod registration; end-to-end TLS/auth/CSRF and
lease-aware teardown/settled billing. Templates cannot prove these gates.

[offline-closure.json](../reconciliation/artifact-catalog.json) (historical input `offline-closure.json`; instance retained privately) retains the 37.2.4 evidence timestamp,
records the capacity gate as **FAIL**, and preserves all other blockers. No
Free-plan upgrade, MSK/Kafka, scale-out, new AWS service or unreviewed feature is
silently enabled. The five-day, $105 cap/$29 reserve and $85/$49.89 stop controls
from [37.2.4](deploy--BATCH37_2_4_FINAL_PREFLIGHT.md) remain prerequisites, not guarantees.

## Targeted checks and files

**8 tests passed**: artifact hashes/exact add-on schemas, local pinned Helm
render/digest and feature exclusions, scoped TGB permissions, unbound input/release
rejection, sidecar accounting, placement/fragmentation and existing fail-closed
preflight. CA inspection passes. Scheduling CLI intentionally exits **2 / NO-GO**.
No unchanged Go/frontend/Terraform or historical release audits were repeated.

Changes: this directory (inventory/artifacts/binding and release templates,
resource model/results/closure), `scripts/check-two-node-scheduling.py`,
`tests/test_offline_installation_inventory.py`, and the existing
`deploy/kubernetes/free-plan-controller-values.example.yml` exclusion flags.
