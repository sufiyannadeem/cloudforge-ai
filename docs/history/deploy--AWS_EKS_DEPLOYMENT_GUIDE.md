> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# AWS/EKS deployment lifecycle — Batch 37.2.2

Audit date: 2026-11-22. **NO-GO for deployment.** See
[BATCH37_2_2_INTEGRATION_AUDIT.md](deploy--BATCH37_2_2_INTEGRATION_AUDIT.md) for evidence and blockers.
No cloud infrastructure was provisioned during this audit.

## Ownership and traffic

Internet HTTPS → API Gateway HTTP API `$default` stage → VPC Link ENIs →
Terraform-owned **internal** ALB HTTP listener → IP target group → frontend:3000.
Terraform owns the ALB, listener, target group and security groups for their full
lifecycle. AWS Load Balancer Controller owns **pod IP registration only**, through
`TargetGroupBinding` in `kubernetes/frontend-ingress.example.yml`. The historical
filename is retained; it now contains no Ingress. Do not apply an ALB Ingress or
try to adopt the ALB using `load-balancer-arn`/`target-group-arn` annotations.
See the [supported TGB lifecycle](https://kubernetes-sigs.github.io/aws-load-balancer-controller/latest/guide/targetgroupbinding/targetgroupbinding/).

The HTTP API integration uses `aws_lb_listener.internal_http.arn`, not an ALB ARN
or target group ARN. `overwrite:path = $request.path` strips the stage prefix.
Root and greedy routes cover application paths and static assets. Authentication
is application session/RBAC/CSRF enforcement; gateway routes intentionally have
`NONE` authorization to permit login and static assets. Stage throttles are
best-effort 50 requests/sec, burst 100, shared by static assets and API traffic;
they do not replace login abuse protection. Keep browser calls same-origin.
[Private integration requirements](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html).

VPC Link has its own SG, egress only TCP/80 to the ALB SG. ALB ingress permits
only that SG, and egress TCP/3000 to private subnets. Node primary cluster SG
permits TCP/3000 from the ALB SG. This profile assumes normal VPC CNI pod IPs using
node SGs; Security Groups for Pods requires a separately reviewed pod SG rule.
Frontend NetworkPolicy must allow ALB subnet CIDRs, not controller pod selectors.
Set `alb_subnet_cidrs` from Terraform output `internal_alb_subnet_cidrs`.
Health checks use public `/login` with exact 200: frontend has no `/health` route.
This verifies HTTP rendering, not backend database readiness.

Set `public_origin` to the exact HTTPS API invoke origin (or reviewed custom
origin); renderer supplies `CLOUDFORGE_PUBLIC_ORIGIN`. CSRF and redirects use this
fixed origin, independent of private HTTP Host/protocol and forwarded headers.
Missing/invalid public origin fails closed in production. Use `$default` root
mapping; custom base-path mappings need separate asset/auth acceptance.

## Ordered deployment prerequisites

1. Resolve account credits/quotas and all controller compatibility blockers below.
   Select NAT egress or verified private endpoints plus external registry egress.
   Terraform defaults NAT off: that is not a working GHCR bootstrap network.
2. Review Terraform, state backend, restricted operator API CIDRs and EKS access.
   Install compatible VPC CNI/CoreDNS/kube-proxy, EFS CSI and controller IRSA/CRDs.
   Create actual `efs-sc` StorageClass/access points with encrypted mounts.
3. Bootstrap database principals securely, independent passwords and verified RDS
   CA. RDS managed master password is not the migration/runtime DSN. Merge actual
   bootstrap outputs; scaffolded IAM names, secret ARNs and state bucket are draft
   guesses and are not deployment evidence. Configure ESO exact ARN/KMS access.
4. Verify the approved release using `scripts/release-images.py` with independently
   trusted repository, full revision, run ID and attempt. The scaffold validates
   syntax only. Existing images are verified but outdated for current changes.
5. Render reviewed inputs. Install namespace, CA/configs, SecretStore,
   ExternalSecrets and policies at wave -10, and wait for Secrets to exist.
   Apply PVC before workloads. Waves -5…-1 run project 001–006,
   infrastructure 001–013, deployment 001–006, AIOps schema and runtime grants.
   Require 25 Go SQL migration receipts; never use migration credentials in servers.
   These Sync waves require Argo CD configured to assess ESO readiness. Plain
   `kubectl apply` does not wait for waves or complete migrations automatically.
6. Start Deployments/HPAs/PDBs at wave 0. Wait for readiness, then substitute the
   exact `frontend_target_group_arn` into the TGB example and apply at wave +5 as
   a separately reviewed admin/controller resource. Existing GitOps tenant
   allowlists intentionally do not grant arbitrary TGB authority.
7. Verify registered pod IPs, healthy targets, SG/NACL return paths, API root,
   static assets, login/logout, cookies, CSRF rejection and role/project isolation.
   Test job submission, status polling, expiry and replica termination before GO.

## Long Terraform operations

Plan/apply/destroy-plan/destroy-apply return HTTP 202 only after a durable
PostgreSQL job insert. Frontend polls `GET /resources/{resource}/jobs/{job}` in
short requests. One worker per replica claims queued work using SKIP LOCKED.
Intake preserves authenticated actor/body; apply assertions are consumed at intake.
Workers recheck developer membership and existing plan hash/revision/approval
expiry/caller checks, distributed execution leases and fenced writes remain active.

Queued jobs expire after 5 minutes. Worker context is bounded to 35 minutes;
interrupted running jobs expire after 40 minutes and are **never replayed**.
SIGTERM cancels the worker and Terraform process group. A killed/stale worker may
leave partial AWS effects; reconcile remote state and lease ownership before a new
reviewed plan. A job receipt is not an approval, success, or exactly-once AWS proof.
Reloading loses the in-page poll loop; the receipt/status endpoint and resource
history remain available. Do not blindly resubmit an uncertain mutation.
The separate synchronous drift endpoint is bounded by the frontend proxy at 23
seconds; slow scans fail rather than outlive the gateway. Use the existing scheduled
drift job for longer scans. Interactive drift has no async job contract.

## Autoscaling and failure behavior

Cluster Autoscaler reacts to unschedulable requested pods, not Terraform subprocess
CPU spikes. CPU HPA can request more service replicas; it does not distribute an
already running Terraform operation. At two replicas each, application requests
sum to 1.6 vCPU / 2304Mi; at four, 3.2 vCPU / 4608Mi. Add controllers, DaemonSets,
monitoring, kube/system reservations, VPC CNI pod/IP limits and rollout surge.
Terraform subprocess shares infrastructure-service's 200m/256Mi request and
1000m/512Mi limit; load-test memory/CPU and adjust before accepting real execution.

Nodes now have min/desired/max 2/2/4, explicit 20Gi EBS each, and Terraform ignores
desired-size drift owned by Autoscaler. Discovery tags are set on the actual ASG,
not only the managed node group. Install a reviewed 1.35.x Autoscaler digest,
minor-matched chart, exact ASG IAM grants and trust identity. A single multi-AZ
ASG does not guarantee two-zone placement or topology-aware scale-up. Hard two-node
and two-zone spreads can leave pods Pending; validate capacity/zone recovery.
Infra HPA scale-down is disabled and PDB maxUnavailable=0/safe-to-evict=false mean
node drain/upgrades/scale-in can stall. Planned lease-aware drain is required.

## Cost and teardown

Use the audit budget, not the former $185–205 figure. All EKS, EC2, EBS, ALB, NAT,
API calls, storage and monitoring consume credits or billable usage. EFS PVC 10Gi
is a Kubernetes request, not a reserved EFS capacity cap.

Before teardown: stop new execution, reconcile queued/running jobs, drain/finish
leases and take reviewed backups. Remove the TGB and wait for its finalizer and
target deregistration **while the controller, Service, IAM and network still work**.
Do not remove the controller first. Delete workloads/unmount EFS, verify CSI/PV
reclaim behavior, and remove controller-owned resources. Only a separately
approved Terraform teardown removes API routes/integration/VPC Link and the ALB,
listener/TG, then EKS/network dependencies. Terraform references order AWS deletes;
Kubernetes finalizer completion is an explicit precondition. Retained snapshots,
backups, S3 versions, logs, secrets, EFS data/access points and scheduled KMS deletion
need an owner. Dev RDS defaults skip final snapshot and disable deletion protection;
change those policies before storing valued data. No teardown was executed here.
