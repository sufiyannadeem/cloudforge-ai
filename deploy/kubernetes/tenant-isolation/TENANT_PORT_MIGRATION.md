# Tenant Service 8080 migration — source closure, live change pending

Source target: Kubernetes 1.35. The acceptance adapter requires VPC CNI >=1.21,
strict enabled policy enforcement and supported EC2 Linux nodes. No live add-on
version, API, cluster or AWS inventory was queried in this closure.

AWS currently documents equal Service/container ports, including consistent names
when using named ports:
https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html
https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html

The authorized source contract is now one ClusterIP TCP Service port named `http`,
port 8080 and targetPort 8080, matching container port `http:8080`. No alternate CNI,
new listener/load balancer, paid infrastructure or Terraform change is introduced.
Public HTTPS continues to terminate on the existing approved 443 endpoint. TLS
certificates, listener rules and frontend port 3000 are not downgraded or changed.

## Consistent source changes

- Native generation and the common Argo rolling/canary/blue-green pod/Service
  template use 8080. Canary still reuses its existing shared Service and does not
  reapply it. Blue/green still applies only the preview Service, never resetting
  Argo's active hash selector.
- Reconciliation and Argo preflight require exactly one Service port 8080 -> 8080;
  preview readiness checks the same contract. Legacy/mixed ports fail closed.
- CEL requires 8080 -> 8080; the live valid fixture and Service delivery probe use
  8080. A legacy 80 -> 8080 negative fixture must be denied.
- Pod HTTP `/health` probes, container port 8080, tenant ingress/egress/scrape
  NetworkPolicies already use 8080. They remain unchanged and are regression tested.
- Service/app/project selectors, ownership, immutable approvals, status promotion,
  rollback, remediation and essential Service GET/CREATE/PATCH are preserved.

## Controlled target migration — not executed or authorized here

Existing resources do not change when source files are edited. Use a separately
approved change window per project/context and retain independently approved source,
configuration, Service UID/resourceVersion, prior port, selector and traffic evidence.
Do not install/apply synthetic fixture inputs. Quiesce tenant writers and coordinate
Argo reconciliation under the approved operator process; do not disable admission,
PSA, NetworkPolicies, approvals or scanner gates.

1. Inventory actual active/shared/preview Services, callers, ingress backends,
   TargetGroupBindings and scrape targets. Require the expected project/app owner,
   ClusterIP type and immutable selector/hash identity. Investigate unknown ownership
   or field managers; never force-apply or recreate a Service to overcome conflicts.
2. Stage caller and existing ingress configuration for backend Service port 8080.
   Keep external TLS/HTTPS 443 and health path `/health` unchanged. Coordinate the
   cutover: Kubernetes cannot atomically update all Services, routes and callers.
   Zero interruption is not claimed.
3. Install the reviewed new Service admission contract. Existing legacy Services
   are not retroactively deleted; their next write must meet the new contract.
4. Patch each owned Service atomically to the single 8080 port. Test UID and
   resourceVersion first. Preserve ClusterIP, UID, selector, Argo hash, labels and
   annotations. Example JSON Patch structure (replace placeholders from readback):

   ```json
   [
     {"op":"test","path":"/metadata/uid","value":"REVIEWED_UID"},
     {"op":"test","path":"/metadata/resourceVersion","value":"REVIEWED_VERSION"},
     {"op":"test","path":"/spec/ports/0/port","value":80},
     {"op":"replace","path":"/spec/ports","value":[{"name":"http","port":8080,"targetPort":8080,"protocol":"TCP"}]}
   ]
   ```

   First perform the server dry-run under the approved operator identity. A stale
   resourceVersion or admission failure stops the migration. Do not add a temporary
   port-80 allowance or dual-port Service; neither satisfies this contract.
5. Update existing routing/scraping references, if present. These examples modify
   existing resources only; they do not authorize creating infrastructure:

   ```yaml
   # Existing networking.k8s.io/v1 Ingress backend; TLS/listener remain unchanged.
   backend:
     service:
       name: REVIEWED_TENANT_SERVICE
       port: {number: 8080}
   # Existing TargetGroupBinding reference, when used by the approved delivery path.
   serviceRef:
     name: REVIEWED_TENANT_SERVICE
     port: 8080
   ```

   ServiceMonitor endpoints using `port: http` and PodMonitor/container targets
   retain that name. Numeric/static tenant targets become
   `REVIEWED_SERVICE.cf-PROJECT_UUID.svc.cluster.local:8080`; retain the approved
   metrics path, scheme and authentication. Actual Prometheus API/TLS ports are
   unrelated and unchanged. No tenant-specific ingress/scrape resource existed in
   this checkout to rewrite; operator-owned references must be inventoried live.
6. Verify EndpointSlices, real HTTP health, public HTTPS, scrape health, DNS,
   permitted/denied traffic, quotas and startup behavior. Execute the required live
   tenant gate and functional rolling/canary/blue-green/promotion/rollback/remediation
   acceptance before resuming production work. No such execution happened here.

## Rollback and acceptance limits

Application rollback remains a fresh approved revision using the old immutable
image with the new Service contract; it must not restore port 80 or reset selectors.
If routing/Service cutover fails, halt and reconcile under the approved incident
procedure. Reverting to the old source admission/port mismatch requires a separate
security decision; no automatic insecure fallback is supplied.

The source-level EKS port mismatch is corrected. Installed CNI version/configuration,
actual CEL evaluation and all live behavior remain unverified. KSV-0056 remains
HIGH/open, and the required scanner remains non-green. Source migration does not
resolve or waive that governance blocker.


## Closure verification and exact changes

- Focused cached regressions: 94 passed, including the F2 test's five consecutive
  detections and clean metric-only control, without a Gitleaks configuration change.
- All deployment-service Go packages passed with count=1 and offline dependencies.
- Offline Kustomize plus unchanged pinned Kubernetes 1.35/CRD schemas: 68 objects
  passed across rolling/canary/blue-green variants.
- Gitleaks source scan: zero findings. Whitespace checks passed.
- Unsuppressed cached Trivy: one KSV-0056 HIGH; exit 1 remains a blocker.
- Mandatory PostgreSQL admission concurrency wiring and acquisition hashes remain
  unchanged. No real PostgreSQL or cluster execution was performed in closure.
- No provider activation, CNI/infra provisioning, commit, push or dispatch occurred.

Changed relative to the reviewed pre-closure working tree:

- `deploy/kubernetes/tenant-isolation/BATCH_11_4_HANDOFF.md`
- `deploy/kubernetes/tenant-isolation/KSV_0056_REVIEW.md`
- `deploy/kubernetes/tenant-isolation/README.md`
- `deploy/kubernetes/tenant-isolation/TENANT_PORT_MIGRATION.md`
- `scripts/render-tenant-isolation.py`
- `scripts/verify-tenant-acceptance.py`
- `services/deployment-service/internal/executor/argo.go`
- `services/deployment-service/internal/executor/argo_test.go`
- `services/deployment-service/internal/executor/kubernetes_executor.go`
- `services/deployment-service/internal/executor/kubernetes_executor_test.go`
- `services/deployment-service/internal/executor/kubernetes_reconcile.go`
- `tests/test_batch_11_1_security.py`
- `tests/test_tenant_final_security.py`
- `tests/test_tenant_isolation.py`
