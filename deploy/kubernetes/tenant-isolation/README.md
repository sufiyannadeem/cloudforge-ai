# Tenant workload boundary — Batch 11.3

Source implementation only. No cluster has been contacted or changed. Production
remains NO-GO until the required live gate passes in each approved target context.
This does not change release approvers, signing, provider selection or paid services.

## Render and installation order

Fill `inputs.example.json` from reviewed project inventory, delivery and monitoring
identities. UUIDs must be canonical and nonzero. `cluster_networks.pods` and
`.services` must list all current/future allocation ranges in the target cluster. Input selectors are operator-owned,
not tenant API inputs. Never apply `tests/fixtures/tenant-isolation-inputs.json`.

```
python3 scripts/render-tenant-isolation.py PRIVATE_REVIEWED_INPUTS.json > REVIEWED_TENANT_BASELINE.yaml
```

The renderer performs no network access. A separately approved operator must review
and install the resulting policies/bindings first, then Namespace, service accounts,
quota, LimitRange and NetworkPolicies, then project Roles/RoleBindings. Global
policies are identical for every project. They match the reserved `cf-` namespace
name prefix, never removable object/namespace selectors. Namespace admission also
requires UUID-bound identity and Restricted enforce/audit/warn labels pinned to
v1.35. Kubernetes >=1.35 is the reviewed target; policy APIs/CEL, PSA configuration,
webhooks and CNI behavior must be read back and tested. No PSA exemption may be
used as a substitute for these controls. The final gate rejects CEL type warnings.

## Create-only Service bootstrap

Service bootstrap requires an explicit reviewed environment.
The current project namespace and workload naming contract supports
one enrolled environment per project. Cross-environment execution
must be rejected; multi-environment isolation requires a separate
namespace and workload identity design.


Render Services separately using the --service-bootstrap CLI option
with the reviewed private project input.

The normal baseline CLI excludes Services. After independent review
and explicit cluster authorization, use kubectl create for missing
Services, never apply, replace, force, or delete/recreate.

Existing Services must be validated without resetting controller-owned
revision selectors. AlreadyExists is not proof of successful enrollment.

Do not bootstrap or migrate an existing active blue/green Service
without independently verifying its stable revision and traffic state.

## Workload and API controls

Rolling, canary and blue/green generation share UID/GID/fsGroup 10001, RuntimeDefault
seccomp, no privilege escalation, ALL capabilities dropped, no token automount,
read-only root and one 64 MiB memory emptyDir mounted at `/tmp`. Container ephemeral
storage requests/limits are 16/128 MiB. Memory-backed tmp usage counts against the
512 MiB memory limit. Two ReplicaSet histories are retained; database revision
history and approved rollback-to-image behavior are unchanged.

Native admission enforces these boundaries on Pods (including ephemeral-container
updates), Deployment/ReplicaSet/StatefulSet/DaemonSet/Job/CronJob templates and Argo
Rollouts. It forbids host namespaces, hostPath/other volume types, direct node assignment, host
ports, privilege/capability additions, unapproved service accounts, token automount,
secret/config references through env/valueFrom and extra writable mounts. Existing scheduled Pod updates may retain only their unchanged scheduler-assigned
nodeName; creation/templates cannot pin nodes. Init
containers receive the same restrictions; ephemeral containers are denied. Only
`cloudforge-tenant` is permitted, with no application Kubernetes API grants.

Namespace quotas bound pods, CPU, memory, ephemeral storage, workload object counts,
Services and ReplicaSets. NodePort/LoadBalancer Services, Secrets and PVC counts
are zero. LimitRanges bound each container and provide defaults. Service admission
permits only ClusterIP, TCP 8080 -> 8080, no externalIPs/ExternalName/load-balancer
fields and project-bound selectors. Argo hash selectors may be added without
changing the project selector. Existing active Services must be migrated to include
the project selector before Argo admission is enabled; CloudForge still does not
reset Argo's active hash selector during promotion.

The deployer has only existing namespace workload/Service operations and scoped
telemetry reads. It cannot change namespace/admission/network/quota/SA/RBAC controls,
read Secrets or exec into pods. The unused Rollout status GET verb was removed;
status PATCH remains necessary for approved promotion. Optional rollout permissions
are rendered only with `rollouts: true`. The deployment-service has GET-only Service access.
Services are provisioned separately by an approved enrollment operator.
Neither workload execution nor recurring baseline apply owns Service selectors. The former KSV-0048/KSV-0056 exceptions
are removed; scanner findings remain visible. Do not suppress them or weaken CI.

## Network contract

All tenant pods have default-deny ingress and egress. Allow rules cover:

- UDP/TCP 53 to CoreDNS pods in kube-system, selected by k8s-app=kube-dns.
- Same-project TCP 8080, using the immutable namespace-name label.
- TCP 8080 from explicit delivery and monitoring namespace+pod selectors or narrow
  reviewed CIDRs. No wildcard namespace or empty label selector is accepted.
- Explicit reviewed dependency egress peers and TCP ports only. Cross-project
  namespace peers, broad ranges, loopback/link-local and AWS IPv4/IPv6 metadata
  CIDRs are rejected. IP peers overlapping cluster Pod/Service ranges and custom
  egress into platform/system namespaces are also rejected. ALB CIDRs must be
  disjoint from tenant Pod allocations; shared subnets need a different reviewed
  ingress boundary, not a broad exception. No Internet, Kubernetes API or business database access is
  granted by default.

The source namespace's existing policies must also allow outbound delivery/scrape
traffic. Return traffic, Service DNAT, ALB source addresses, node-local DNS,
NodePort/host-network behavior and existing connections are CNI-specific live
acceptance requirements. This baseline does not install a CNI, load balancer or
DNS resolver. NodeLocal DNS and alternate labels require a separately reviewed
extension; do not replace DNS rules with allow-all. DNS access is not a DLP boundary.

## Mandatory final acceptance

The final release checklist requires this command for every target project:

```
python3 scripts/verify-tenant-acceptance.py PRIVATE_REVIEWED_INPUTS.json --live --context EXACT_APPROVED_CONTEXT
```

This command is never run by static checks. It requires separate live authorization,
existing approved probe pods and an auditor with read, impersonation, server-dry-run
and probe-exec permissions. It creates no workloads/resources and never provisions
infrastructure. It reads back exact policies/controls, rejects narrowed bindings,
extra allow policies/bindings, unobserved policies and CEL warnings, checks existing
pods, requires allowed and denied server-admission fixtures, checks forbidden RBAC,
and exercises real TCP and DNS paths. Ephemeral-container and namespace-label
bypass attempts are server dry-runs only. Namespace-bound tenant SA cross-project
API reads/writes must be denied.

Private inputs additionally require:

- A digest-pinned `probe_image`, matching the image prepared for live tests.
- `live_probes.tenant`, `.foreign`, `.ingress`, `.monitoring`, `.unrelated`: each
  `{namespace,pod}` referencing an existing approved Python-capable probe. Tenant
  and foreign probes must serve TCP 8080. Ingress/monitoring probes must match the
  reviewed selectors/CIDRs. `live_probes.service` names the real tenant ClusterIP
  Service; its TCP 8080 delivery path is tested too.
- For CIDR egress ranges larger than one host, `live_host` inside the range; for
  namespace egress, `probe: {namespace,pod}` matching its reviewed selector.
- `denied_egress` entries covering categories `kubernetes-api`, `business-database`
  and `metadata`, with `host`, `port` and `witness_probe: {namespace,pod}`. Each
  witness must establish a live target before the tenant denial is credited.

Missing probes, absent CRDs when rollouts are enabled, unsupported schemas, denied
positive cases, allowed negative cases or generic API/connectivity errors block
acceptance. A refusal/dead endpoint is not counted as CNI denial; denied TCP probes must return a nonce/target-bound socket timeout over successful
exec, bracketed by witness success. Kubectl/API/exec timeouts, refusal, routing
errors and quota-only errors are not admission/network proof. Disabled metadata endpoints may prevent proving a network denial;
that remains a separately evidenced blocker rather than a manufactured PASS.
Repeat under real ALB/ingress and Prometheus source paths and verify HTTP health,
scrapes, rollout/promotion/rollback and approved remediation. TCP/probe tests alone
do not claim these full functional operations passed. The report binds cluster UID,
context, project, configuration hash and boundary-source hash; it never authorizes
release. Cluster administrators and a compromised multi-project deployment-service
principal remain trusted control-plane risks; application project authorization is
still required and unchanged.

## Compatibility and verification limits

Root-only images, writes outside `/tmp`, Kubernetes API clients, secret/PVC mounts,
other ports and unreviewed Internet/dependency traffic are intentionally rejected.
Images must support UID 10001, port 8080 and existing health probes. Private pulls
need preapproved node registry credentials; no tenant pull Secret is created. This
is not a general arbitrary-Pod hosting policy. Quotas can reject delivery without
sufficient surge/blue-green headroom; review capacity before installation. PSA
labels are not retroactive remediation: migrate existing pods/Services first.

Static cached validation covers actual Go output for all strategies, namespace
controls, pinned Kubernetes 1.35/Rollouts schemas and scanner results. CEL execution,
PSA configuration and CNI enforcement are not claimed until the live gate passes.
Native hosted strict-schema validation now includes the synthetic tenant baseline.
No required scan, test or release approval is skipped or weakened.

Official semantics consulted:
- https://kubernetes.io/docs/reference/access-authn-authz/validating-admission-policy/
- https://kubernetes.io/docs/reference/using-api/cel/
- https://kubernetes.io/docs/concepts/security/pod-security-admission/
- https://kubernetes.io/docs/concepts/services-networking/network-policies/


## Batch 11.3 verification record

- Focused source/tenant/rollout/prior-batch gate tests: 64 passed.
- Deployment-service `go test ./...`: all packages passed; no real cluster involved.
- Real Go-generated rolling/canary/blue-green manifests parsed and checked.
- Offline `kubectl kustomize` and pinned strict Kubernetes 1.35/Rollouts schemas:
  56 objects passed across the three separate variants (not simultaneous rollout).
- Cached Trivy configuration scan, with no ignores and HIGH/CRITICAL exit-code 1:
  one HIGH KSV-0056 remains for necessary Service create/patch. Scanner/CI remains
  blocked; no threshold, finding or scanner rule was suppressed.
- Gitleaks source scan: zero findings. Whitespace checks passed.
- CEL/server admission, CNI enforcement, live rollback/promotion/remediation and
  all real probe paths were NOT executed. The conditional High risk is not closed
  by static tests. No live gate or workflow was dispatched.
- Acquisition SHA256 remains
  `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`.
- Prior application/provider corrections are preserved. The only overlap with
  their reviewed files is additive tenant schema input in the native gate script;
  the mandatory PostgreSQL admission wiring from Batch 11.2 is retained.

## Exact Batch 11.3 changed files

- `deploy/RELEASE_CHECKLIST.md`
- `deploy/kubernetes/README.md`
- `deploy/kubernetes/ROLLOUT_STRATEGIES.md`
- `deploy/kubernetes/project-rollout-rbac-example.yml`
- `deploy/kubernetes/tenant-isolation/README.md`
- `deploy/kubernetes/tenant-isolation/inputs.example.json`
- `deploy/kubernetes/trivy-rbac-exceptions.yaml`
- `scripts/render-tenant-isolation.py`
- `scripts/verify-consolidated-release.py`
- `scripts/verify-tenant-acceptance.py`
- `services/deployment-service/internal/executor/kubernetes_executor.go`
- `services/deployment-service/internal/executor/tenant_security_test.go`
- `tests/fixtures/tenant-isolation-inputs.json`
- `tests/test_kubernetes_ci_regressions.py`
- `tests/test_rollout_foundation.py`
- `tests/test_tenant_isolation.py`


## Final security correction

See [KSV-0056 disposition and pending approval proposal](KSV_0056_REVIEW.md).
Project-bound selectors are now consumed by native reconciliation and Argo
preflight/readiness checks; canary requires two selector keys and blue/green three.
Service metadata is project-bound too. Admission fixes the Service/app identity,
keeps app/project selectors immutable, and prevents the deployment ServiceAccount
from directly changing/removing Argo's hash selector. Controller-driven hash changes
and normal preview Service creation remain supported. Compromise of the trusted
deployer/status-promotion authority remains a residual risk, not an approval-proof
security boundary.

The live gate additionally requires `network_backend: eks-vpc-cni`, four or more
`additional_peak_pods`, controller-owned pinned-image probes on supported EC2 Linux
nodes, strict enabled VPC CNI policy enforcement, and current quota status with
upgrade/surge headroom. It verifies the real deployer container's `kubectl auth
whoami` identity and matches a Service UID against the audited context, rather than
assuming its runtime auth matches an impersonated ServiceAccount. Supply
`deployer_probe: {namespace: cloudforge, pod: ...}` and digest-pinned
`deployer_image` under the approved live inputs.

Current AWS documentation requires equal Service/container ports for VPC CNI
network policies. Closure changes the tenant contract to 8080 -> 8080, retaining
port name `http`. This removes the source-level mismatch; actual installation and
live CNI compatibility remain unverified. No alternate CNI, AWS add-on change or
provider activation was made. Strict mode avoids the documented standard-mode
startup allow window and still needs complete DNS/ingress rules. Multi-NIC,
security-groups-per-Pod, Fargate/Windows, dual-stack assumptions, unmanaged standalone
probes and overlapping ALB/Pod subnets remain separately blocked. See the
[controlled migration plan](TENANT_PORT_MIGRATION.md).


CEL policies are split by Pod, controller-template and CronJob object shapes so
native type checking need not infer heterogeneous template paths. Actual server
compilation/type checking is still mandatory and has not run. Live backend checks
require the CNI DaemonSet rollout to be fully observed/ready and active agent specs
on probe nodes to match, while allowing normal injected workload-identity variables.
See the disposition document for the exact final-correction files and results.


## Batch 11.3 closure

All new tenant Services use 8080 -> 8080; rolling reconciliation, Argo active/preview
checks, CEL and live Service probes require that exact single-port contract.
Existing NetworkPolicies and Pod health checks already target 8080 and remain so.
The deterministic F2 alphabet canary now produces repeatable detection without
changing any Gitleaks rule. KSV-0056 stays HIGH/open; its pending scanner/risk decision
is carried into [Batch 11.4](BATCH_11_4_HANDOFF.md), without an exception or waiver.
