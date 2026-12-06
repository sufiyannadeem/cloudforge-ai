> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Mandatory AWS edge: API Gateway, VPC Link and internal ALB

Current mandatory policy: [Batch 11.7D](BATCH_11_7D_DEPLOYMENT_READINESS.md), four days on the existing Free Plan only. Earlier sizing and duration tables are historical; no m6a or Paid upgrade is approved.

Current source/cost review: [Batch 11.7C](BATCH_11_7C_OPERATIONAL_SECURITY.md). Argo-only REST source remains disabled; five-day security-inclusive sizing/cost and unresolved gates supersede earlier planning totals.

**Batch11.7A correction (2026-11-26):** $194.68 total credits minus one $50 reserve = $144.68 net allowance. Earlier reserve-deducted-again conclusions below are superseded by [the current report](BATCH_11_7A_SECURITY_AND_ARGOCD.md). Current Argo-inclusive seven-day envelope is $97.32, or $144.58 combined CPU stress/tax sensitivity; technical NO-GO remains. The completed CloudForge edge is preserved; Argo is an additive isolated route.

Decision recorded 2026-11-25. This supersedes the optional/unfinished ALB transport and controller-registration portions of Batch11.7. It does not grant provisioning, DNS writes, image publication, release approval or a scanner waiver. All reviewed application, RDS IAM, provider-disabled, tenant isolation, immutable release and approval controls remain.

## Required path

`https://cloudforge.nadeemsufiyan.in` → Regional API Gateway **HTTP API v2** → **VPC Link** → Terraform-managed **internal ALB HTTPS443** → ASG-registered **EKS node HTTPS30443** → ready local frontend TLS relay30443 → frontend standalone Next.js on **pod loopback3000**.

API Gateway and ALB are both mandatory; Cloud Map is not substituted. No Kubernetes Ingress, ingress controller, LoadBalancer Service or AWS Load Balancer Controller is needed or approved. The fixed-destination TLS relay does not watch Kubernetes/AWS, interpret routing resources, manage certificates in AWS, or route arbitrary upstream hosts. It uses the same digest-pinned frontend image and Node runtime, not a tenth release image or downloaded proxy. This source correction requires a new independently verified frontend image before use; no image was built or published here.

The default execute-api endpoint is disabled. The custom domain is fixed to the approved hostname; root and catch-all routes retain frontend session, signed service identity, CSRF and project authorization. CORS is limited to that exact HTTPS origin. The TLS adapter preserves Host, cookies, authorization and forwarded identity headers without appending an extra proxy hop, while removing hop-by-hop headers. It has no signing secrets or AWS credentials. Login admission limits and database lockout are unchanged. The public deployment inputs must bind the same exact origin; no execute-api fallback is generated.

The four capabilities remain as before: real authorized Terraform/drift, AWS/Kubernetes FinOps, self-service deployment/rollout/rollback/remediation and local pretrained semantic AIOps. External inference is disabled. Tenant workloads remain private ClusterIP8080→8080 services; the sole platform frontend NodePort is not an exemption for tenant Services. This change does not invent public tenant-application URLs or bypass project authorization with host/path routing. Argo Rollouts remains a rollout controller, not an ingress controller.

## Registration, replacement and health

Terraform `aws_autoscaling_attachment.frontend` attaches the one EKS-managed node group's actual ASG to an **instance** target group. There is no snapshot of instance IDs or ephemeral pod IPs, boot-time registration script, Lambda, runtime ELB permission, TargetGroupBinding or periodic manual target-registration job. Auto Scaling handles registration of replacement/scaled nodes and removal of terminated nodes. The attachment follows the node group's refreshed ASG identity; `one(...)` fails rather than silently selecting one of multiple unexpected ASGs. Target-group name prefixes permit safe replacement without fixed-name collisions; attachment and target group use create-before-destroy.

This guarantees neither instantaneous convergence nor unattended reconciliation of arbitrary out-of-band ASG recreation. Node group/ASG identity replacement requires normal Terraform refresh/approved reconciliation, followed by health evidence. Do not directly mutate managed ASG health policies: app health failures must not create an EC2 replacement loop. Ordinary failed-node replacement remains managed by EKS/Auto Scaling.

Frontend Service30443, targetPort30443, nodePort30443 and TLS container30443 match. `externalTrafficPolicy: Local` keeps the ALB source address and selects only ready local frontend endpoints. Nodes without a ready local frontend can remain registered but fail health; they are not evidence of a broken registrar. HTTPS GET `/login` must return exactly200, twice healthy/three failures unhealthy, every15s with5s timeout. Do not use TCP-only, success-on-redirect, unreachable target or generic API error as PASS. ALB deregistration delay30s, existing rolling surge/minReadySeconds10 and pod termination grace60s remain. Both frontend containers wait10s before termination; relay closes gracefully with a45s upper bound. The Node relay readiness request actually reaches Next.js. Its absence or upstream failure returns a generic failure, not a healthy synthetic response.

ALB sends traffic to unhealthy targets when all targets are unhealthy; health checks are **not** an authorization or deny-by-default mechanism. Application auth stays mandatory even in that state. Local endpoint absence fails connection; upstream failure returns502/504. A single-node portfolio has a real outage during node failure/replacement or drain. No uninterrupted availability is claimed. EKS update surge can temporarily exceed normal desired capacity; schedule updates separately, reprice them and retain contingency. Do not run migration, all-application surge and infrastructure maintenance simultaneously.

Existing source-only `frontend-ingress.example.yml` is retired to comments rather than installing a TGB. If an older binding/controller actually exists, migration must inventory ownership, detach it and resolve its finalizer under independent review before instance-target attachment. Never let a controller and ASG own the same registration set. Keep previous immutable images and state snapshots. The old pod-IP target group cannot be reused for instance registration: this is a new target group and staged cutover, with prior routing retained until healthy registration is independently established. Terraform ordering alone does not prove target health before a listener switch.

AWS documents automatic ASG registration and health behavior: [attach target groups](https://docs.aws.amazon.com/autoscaling/ec2/userguide/attach-load-balancer-asg.html), [ALB health checks and fail-open](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/target-group-health-checks.html).

## TLS and network restrictions

- Public API Gateway: regional ACM certificate, minimumTLS1.2.
- API Gateway→ALB: HTTPS443 with `tls_config.server_name_to_verify=cloudforge.nadeemsufiyan.in`, ACM certificate and TLS13/1.2 ALB policy. There is no plaintext listener or scanner exception.
- ALB→frontend: HTTPS30443 with TLS1.2+ relay, streaming limits, read/response deadlines and finite connections. The private key is a separately preseeded Kubernetes TLS Secret, mounted0440 read-only only in the uncredentialed non-root relay. Missing, corrupt, mismatched or expired certificate/key blocks startup. Rotation is reread every10s; invalid rotation closes listeners/connections rather than silently using bad material. No private key/certificate is committed. Provisioning/rotation/expiry monitoring still need an approved operator process.
- Relay→Next.js: HTTP confined to `127.0.0.1:3000` in the same pod. No plaintext frontend listener is reachable at the pod IP. Main-container health probes use the relay's HTTPS endpoint. Other application-to-application HTTP transports are not converted in this edge correction and remain separately tracked infrastructure-security work.

**ALB does not validate backend target certificates**, including names, trust chain or expiry. The relay's startup/rotation checks improve local validity but do not change ALB behavior. A locally issued backend certificate is therefore a cost-conscious encryption mechanism, not independently authenticated end-to-end backend identity. Kubelet HTTPS probes also do not prove certificate trust. No ACM private key export or paid Private CA is used. If independently verified backend certificate identity or mTLS is mandatory, this architecture cannot claim it from native ALB target TLS; an additional reviewed design/acceptance decision is required. Do not mark the broader internal-transport risk resolved. [API Gateway TLS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html), [ALB certificate limitation](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/load-balancer-target-groups.html).

SG flow is VPC Link identity→ALB443; ALB identity→EKS node identity30443. No VPC CIDR-wide ALB egress, internet-facing ALB, unrestricted NodePort range, node public IP or inbound0.0.0.0/0 rule is added. Kubernetes default-deny allows only reviewed private ALB subnet CIDRs to frontend30443. Tenant policies still deny platform/node access and privileged/host-network bypass. Default EKS self-SG trust and node-origin/kubelet traffic remain trusted-node boundaries; these rules cannot claim protection against a compromised cluster administrator/node. The ALB source CIDRs must match actual ALB subnets, not controller pods.

`NETWORK_POLICY_ENFORCING_MODE=strict` and reviewed CNI1.21+ remain required. This is NOT `POD_SECURITY_GROUP_ENFORCING_MODE=strict`: no SecurityGroupPolicy/branch-ENI mode is introduced. AWS imposes different NodePort Local limitations when assigning per-pod security groups. No strict policy flag is changed to work around them. Exact CNI build, source preservation, kube-proxy behavior, endpoint readiness and node SG attachment require live readback. [CNI port requirements](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html), [per-pod SG limitations](https://docs.aws.amazon.com/eks/latest/userguide/security-groups-pods-deployment.html).

## ACM and future GoDaddy changes — none performed

Terraform can request a regional, DNS-validated, non-exportable ACM certificate for the exact approved hostname, or bind an independently reviewed existing regional ACM certificate with that SAN, ISSUED state and renewal ownership. The same certificate can serve the custom domain and internal ALB. A supplied ARN is not proof of ownership or validity; API Gateway domain validation and independent acceptance are required. No wildcard/domain expansion is authorized.

Source emits validation CNAME name/type/value and the regional API Gateway custom-domain target. It never calls GoDaddy, creates Route53 records or embeds DNS credentials. ACM validation waits up to30m; no temporary HTTP or default-domain bypass is introduced while it waits. Future issuance should be staged separately from the billable EKS/RDS/network deployment so waiting for DNS does not consume the demo allowance.

After separate approval only: in the existing GoDaddy `nadeemsufiyan.in` zone, add the exact ACM `_token.cloudforge` validation CNAME(s), then the application CNAME `cloudforge` → the **regional API Gateway custom-domain target output**, never the internal ALB or an invented API ID. Inspect existing cloudforge records for conflicts; do not delete unrelated records. Preserve validation CNAMEs for renewal, account for TTL/propagation, verify authoritative DNS, SAN/trust and custom-domain mapping before serving traffic. No nameserver change or paid GoDaddy hosting/SSL product is required by this design; actual domain ownership, registrar renewal and DNS-plan charges remain unverified and are outside the AWS allowance. [ACM DNS validation](https://docs.aws.amazon.com/acm/latest/userguide/dns-validation.html), [HTTP API custom domains](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-custom-domain-names.html), [GoDaddy CNAME instructions](https://www.godaddy.com/help/add-a-cname-record-19236).

## Historical pre-Argo capacity/cost treatment (superseded by Batch11.7A)

The ALB, its LCU assumption, HTTP API requests, logs, NAT, IPv4, transfer, storage and residual cleanup were already included in Batch11.7. ASG attachment, VPC Link and regional custom-domain binding introduce no separate hourly resource in this design. Non-exportable ACM public certificates used with integrated AWS services have no certificate charge; do not activate exportable certificates, ACME billing or Private CA. No Route53 zone/query cost or additional AWS controller/node/service is added. [ACM pricing](https://aws.amazon.com/certificate-manager/pricing/).

The relay adds50m/64Mi per frontend pod (limits250m/128Mi), included in both active and surge request arithmetic. Removing the unapproved load-balancer-controller budget saves100m/192Mi and one pod. Updated one-node demands: steady2960m/6280Mi/25pods; all-app surge3810m/8008Mi/31pods; ordered migration3160m/6792Mi/26pods. Model allocatable remains3920m/14819Mi,58pod slots/56secondary IPs. Chart/controller/sidecar readback, actual TLS/ONNX load, image extraction and memory-limit contention remain acceptance blockers; request fit is not load proof. No HA headroom is created by eliminating a controller.

| Total planning cost, USD | Daily | 7 days | 10 days | 730 hours |
|---|---:|---:|---:|---:|
| Usage, including mandatory ALB | 11.53 | 80.67 | 115.24 | 350.51 |
| Usage + $10 contingency + $6 cleanup | 27.53 | **96.67** | **131.24** | 366.51 |
| Above plus conservative RDS CPU-credit stress | 31.13 | 121.87 | 167.24 | 476.01 |

The full expected7/10-day envelopes are below $144.68 **only if the earlier $50 reserve is consumed**. This task does not authorize reducing that reserve: the usable envelope remains $94.68, so neither requested duration is GO. Tax, fresh eu-west-1 rates, eligibility/credit coverage, actual OCI size/transfer and billing delay remain unresolved. Changing the edge cannot manufacture a safe billing cap. Itemized rates, quantities and costs remain in `deploy/portfolio/{cost-inputs,planning-estimate}.json`; official regional quotes still need refresh. No AWS account, Price List API or billing API was called.

## Required live acceptance before any later GO

Obtain independent, source/digest-bound acceptance in the approved isolated context; static fixtures cannot replace it:

1. Verify account/region, actual EKS/CNI versions/strict setting, no Ingress/TGB/controller installation, no pod-SG mode conflict, private nodes/subnets and exact ASG identity/attachment. Ensure no stale registrar owns targets.
2. Prove ACM issuance/SAN/chain/renewal CNAMEs, GoDaddy→regional API mapping, public origin/session/CSRF correctness and denied default execute-api endpoint. TLS hostname mismatch or missing certificate must fail closed.
3. Correlate actual instance IDs with the ASG and target-health records; require healthy HTTPS `/login`, not an API-call200 alone. Capture exact failure reason codes and negative controls. All-unhealthy ALB behavior must not bypass authentication.
4. With separate destructive-test authorization, replace a node through managed lifecycle and verify automatic new registration/old deregistration without manual target writes. Record real outage/recovery time; single-node uptime cannot be guaranteed. Reconcile changed ASG identities through protected Terraform workflow.
5. Test frontend rolling surge, connection drain, certificate rotation/expiry/corruption, missing Secret, response/body limits, slow upstreams and prior immutable-image rollback. Use the newly built image that actually contains the relay; an old frontend digest will fail to start the sidecar.
6. Capture TLS on both network hops; deny plaintext30443/80 and direct3000, alternate source SGs/subnets, tenant NodePort/host bypass and cross-project access. Explicitly record absent ALB target-certificate validation instead of pretending a negative certificate succeeds securely.
7. Exercise all four capabilities, tenant rolling/canary/blue-green/promote/rollback/remediation with real project isolation, mandatory PostgreSQL/semantic hosted evidence and real admission tests. Missing/unreachable endpoints or generic403/404/5xx are failure/blocker, never manufactured PASS.
8. Bind actual costs, resource quotas, approved teardown/recovery, remaining credits and independent release/risk approval. KSV-0056 stays **High/open**, with no waiver. External inference and release execution remain disabled.

## Executed verification

- Focused source/rendering/security: **145 passed**.
- Frontend application-security plus real local TLS relay tests: **10 passed**, including fixed local forwarding/headers, unavailable upstream, actual request/response byte bounds, deadlines, missing/corrupt/expired certificate and arbitrary-host rejection.
- Cached TypeScript and targeted ESLint pass. No Next.js image/build was executed; cached standalone-output documentation was reviewed and the standalone server remains unmodified.
- Cached Terraform validate passes; **15 mocked tests pass**, including exact ACM domain, disabled default endpoint, HTTPS instance targets/health, portfolio controls and unapproved-host rejection. No actual ACM/DNS/ASG execution.
- **58 portfolio documents** pass SHA256-bound strict cached schemas, including the new sidecar/NodePort. Real admission/CNI/ALB/ASG/certificate-rotation behavior remains unexecuted.
- Unsuppressed cached development IaC scan emits no High/Critical findings after the plaintext listener was removed. Negative regression deliberately changing it back to HTTP still emits AWS-0054. This does not prove target certificate verification or resolve non-edge plaintext concerns. Tenant KSV-0056 remains High/open; state CMK default risk and broader prior blockers remain.
- Working-tree Gitleaks and whitespace checks pass. Previously reported historical Gitleaks and monitoring-test import failures remain outside this correction; no suppression/history rewriting or test skipping was added.

All previous acquisition, artifact, PostgreSQL, semantic, approval and provider contracts are preserved. No provisioning, DNS mutation, image publication, workflow dispatch, commit or push occurred.

## Exact changed files for this correction

- `deploy/kubernetes/README.md`
- `deploy/kubernetes/free-plan-controller-values.example.yml`
- `deploy/kubernetes/frontend-ingress.example.yml`
- `deploy/portfolio/cost-inputs.json`
- `deploy/portfolio/kubernetes-profile.example.json`
- `deploy/portfolio/planning-estimate.json`
- `docs/MANDATORY_AWS_EDGE_ARCHITECTURE.md`
- `frontend/Dockerfile`
- `frontend/runtime/tls-relay.mjs`
- `frontend/tests/tls-relay.test.mjs`
- `infrastructure/terraform/environments/dev/api_gateway.tf`
- `infrastructure/terraform/environments/dev/outputs.tf`
- `infrastructure/terraform/environments/dev/portfolio.tf`
- `infrastructure/terraform/environments/dev/portfolio.tfvars.example`
- `infrastructure/terraform/environments/dev/public_domain.tf`
- `infrastructure/terraform/environments/dev/security.tftest.hcl`
- `scripts/portfolio-plan.py`
- `scripts/render-kubernetes.py`
- `scripts/scaffold-deployment-inputs.py`
- `tests/test_deployment_foundation.py`
- `tests/test_mandatory_edge.py`
- `tests/test_portfolio_profile.py`
- `tests/test_private_terraform_security.py`
