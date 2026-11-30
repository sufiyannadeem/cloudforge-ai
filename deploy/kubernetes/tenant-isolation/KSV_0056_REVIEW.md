# KSV-0056 — open High finding, approval proposal pending

Disposition: Service permissions remain essential. No ignore, threshold change,
restored exception, false-positive marking or claim of resolution is authorized.
This document is a proposal for human review, not approval or release permission.

## Exact permission and execution scope

The `cloudforge-deployer` Role grants only `get/create/patch` on core `services`
inside a concrete `cf-PROJECT_UUID` namespace. Its RoleBinding names only
`system:serviceaccount:cloudforge:cloudforge-deployment-service`. It grants no
Service list/watch/update/delete, endpoints/EndpointSlice mutation, Ingress,
Namespace, Secret, RBAC, quota, NetworkPolicy or admission administration.

| Path | Service operations and reason |
| --- | --- |
| Native rolling | `kubectl apply -f -`: GET determines existence/current state, CREATE handles first delivery, PATCH reconciles later revisions. |
| Canary | Current canary apply contains only the Rollout. GET validates the existing shared Service; the controller manages rollout replicas. |
| Blue/green | Server-side apply creates/patches the project-local preview Service; GET validates active/preview selectors and observed revision. Active Service is deliberately not reapplied. |
| Promotion | Patches Rollout status under existing approval/preconditions. Argo, not this request, updates active Service hash selectors. No additional Service permission is justified. |
| Rollback | Existing rollback creates an approval-bound revision using the applicable native/progressive path; it cannot generally assume a Service is already present. |
| Remediation/recovery | Approved restart/re-execution uses existing paths. Reconciliation uses GET only and never repairs Services speculatively. |

Removing CREATE breaks first delivery/new preview Services; removing PATCH breaks
native reapply and existing preview SSA; removing GET breaks client-side apply and
preflight/readiness/recovery. ResourceNames cannot restrict CREATE, and current
names derive dynamically from project workloads. A static GET/PATCH name allowlist
would require a separately maintained approved workload inventory. Preprovisioning
all Services under another authority is an architectural change, not a justified
permission deletion in this correction. No new Service verbs were added.

## Exploit prerequisites and impact

An attacker needs the bound deployer credentials, equivalent namespace Service
write authority, a compromised authorized control path, or a misconfigured binding.
Without effective admission, Service PATCH/CREATE could expose NodePort/LB/external
addresses, redirect same-namespace traffic or cause availability loss. Kube
Services do not natively select Pods in another namespace. Cross-project effects
would require additional namespace bindings, compromised shared controller authority
or missing/bypassed network/application boundaries.

The shared deployment principal legitimately operates in every explicitly bound
project namespace. Its compromise is not contained to one project merely because
each Role is namespace scoped. Backend project authorization, signed identities,
plan/remediation approval and fencing remain necessary and unchanged.

## Compensating controls — source present, live proof pending

- UUID/name-bound namespaces; Restricted Pod Security; name-matched fail-closed
  CEL policies with Deny bindings and no label-based escape selector.
- ClusterIP only; TCP 8080 -> 8080 contract; no externalIPs/ExternalName/LB fields.
  App/project Service identity and selector keys are constrained; app/project
  selectors cannot change on UPDATE. Preview names must map to the base app.
- The deployer ServiceAccount cannot add/change/remove Argo hash selectors directly.
  Controller-driven updates remain permitted. A compromised deployer can still
  mutate approved workload/status resources; this is not immutable human approval
  enforcement against control-plane credential compromise.
- Non-root/read-only workloads, token-off dedicated SA, no host or credential-bearing
  volumes, resource bounds and quotas. Default-deny CNI policies; explicit DNS,
  delivery, monitoring and dependency peers; IP ranges cannot overlap declared
  Pod/Service allocations or metadata networks.
- Live readback, positive/negative admission tests, effective RBAC, existing-resource
  checks, real runtime identity/context, capacity headroom and witnessed socket
  probes are required. Generic API errors or unreachable targets cannot count as
  successful enforcement evidence.

CEL/node scheduling correction permits only unchanged nodeName on existing Pod
UPDATE; direct assignment in CREATE/templates remains denied. Controller templates
and CRDs still need real API CEL type checking; JSON-schema success is not that test.

## EKS compatibility and residual blockers

The current AWS guidance documents strict mode for eliminating standard mode's
initial allow window, EC2 Linux support, controller-owned Pod considerations,
primary-interface-only enforcement, single-family policies and equal
Service/container ports. The closure implements the explicitly authorized tenant
8080 -> 8080 source migration. Live migration and CNI enforcement remain unverified;
no alternate backend or paid infrastructure is selected.

Sources reviewed (2026-11-25):
- https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html
- https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html

PSA exemptions, privileged cluster administrators, stale/changed bindings, malicious
controller credentials, incorrect declared network ranges, unavailable probes,
existing connections/CNI transitions and insufficient physical/surge capacity remain
risks requiring target evidence. Quotas cap usage; they do not create node capacity.
The native Role and unchanged approval chain cannot prove the runtime uses that SA:
EKS IAM-auth kubeconfig must not silently substitute another principal. Acceptance
now checks the runtime identity and Service UID against the audited target.

## Narrow approval proposal — NOT APPROVED

Proposed approver: independent security/risk owner plus the authorized project
owner, under existing production approval rules. No solo CI exception applies.

Proposed scope: exact reviewed source/boundary hash, cluster UID/context, explicit
project UUID list and this single RoleBinding; core Services GET/CREATE/PATCH only.
No wildcard/all-namespace grant, added principal, other resource or scanner exception.
Initial operational review window: one approved rollout window, at most seven days;
manual binding revocation/expiry evidence is required (Kubernetes RBAC has no TTL).

Prerequisites before any approval: complete the separately authorized live 8080 migration,
demonstrate admission/network/RBAC and real identity checks,
prove quota/physical/surge headroom, exercise rolling/canary/blue-green/promotion/
rollback/remediation, and record independent approval and a revocation owner.

Revocation triggers: policy/CNI/RBAC drift, identity mismatch, selector regression,
unauthorized traffic, failed acceptance or scope/window expiry. Retest after changes.

KSV-0056 remains High and the required scan remains non-green. Approval of this
proposal would not itself change scanner configuration, waive CI/branch protections,
authorize a merge/publication, provision infrastructure or authorize production.
A future architecture/scanner-governance decision remains separate and unimplemented.


## Final correction validation

- 93 focused tenant/admission-gate/rollback/source/prior-batch regressions passed.
- All deployment-service Go packages passed with cached dependencies and count=1.
- Offline Kustomize + the unchanged pinned strict schema bundle validated 68 objects
  across rolling/canary/blue-green variants. This is not CEL execution.
- Unsuppressed cached Trivy: one HIGH KSV-0056; exit code 1, not a clean gate.
- Source Gitleaks: zero findings; whitespace checks passed.
- Initial testing exposed one new test's Binding-vs-Policy selection bug (corrected)
  and the existing F2 random-canary entropy flake (48 hex characters, entropy 3.473,
  not detected). The unchanged F2 test passed on rerun; fixture reliability remains
  noted rather than weakening rules or altering the reviewed Batch 11.1 test.
- No live API admission, CNI traffic, AWS call/provisioning, provider activation,
  commit, push or workflow dispatch was performed. Acquisition lock is unchanged.

CNI checks cover observed/ready DaemonSet rollout, active agents on probe nodes and
current live Pod/Service IP inventory against declared ranges. They cannot establish
future allocation ranges or physical scheduling capacity without operator evidence.
The approval prerequisites and open High disposition remain unchanged.

## Exact final-correction changed files

- `deploy/kubernetes/project-deployment-rbac-example.yml`
- `deploy/kubernetes/tenant-isolation/KSV_0056_REVIEW.md`
- `deploy/kubernetes/tenant-isolation/README.md`
- `deploy/kubernetes/tenant-isolation/inputs.example.json`
- `scripts/render-tenant-isolation.py`
- `scripts/verify-tenant-acceptance.py`
- `services/deployment-service/internal/executor/argo.go`
- `services/deployment-service/internal/executor/argo_test.go`
- `services/deployment-service/internal/executor/kubernetes_executor.go`
- `services/deployment-service/internal/executor/kubernetes_executor_test.go`
- `services/deployment-service/internal/executor/kubernetes_reconcile.go`
- `tests/test_tenant_final_security.py`
- `tests/test_tenant_isolation.py`


## Closure status superseding the port/canary limitations above

The tenant port migration is now implemented in source as 8080 -> 8080, including
active/preview reads and admission. Existing live Services/callers are not migrated
by source editing. The old F2 random fixture is replaced by a deterministic,
nonfunctional high-entropy alphabet; five repeated detector runs are required.
KSV-0056 is unchanged: HIGH/open and scanner exit 1. Scope/prerequisites/residual
risks remain applicable; the pending scanner/risk governance decision is handed to
Batch 11.4. No approval is granted by closure.
