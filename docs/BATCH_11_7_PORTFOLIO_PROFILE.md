> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.7 — temporary full-capability portfolio profile

Current mandatory policy: [Batch 11.7D](BATCH_11_7D_DEPLOYMENT_READINESS.md), four days on the existing Free Plan only. Earlier sizing and duration tables are historical; no m6a or Paid upgrade is approved.

Current source/cost review: [Batch 11.7C](BATCH_11_7C_OPERATIONAL_SECURITY.md). Argo-only REST source remains disabled; five-day security-inclusive sizing/cost and unresolved gates supersede earlier planning totals.

Current planning: initial duration is five days; see [Batch 11.7B](BATCH_11_7B_DURABILITY_AND_ARGO_DECISION.md) for current costs and conditional Argo REST proposal. Tables below are historical batch evidence.

Review snapshot: 2026-11-25, baseline main `5ae73d46166e0aa194c55023ae991892eabcb235`, preserving uncommitted Batches 11.1–11.6. Source implementation and offline design only. No deployment authorization, account access, image publication, backend initialization, workflow dispatch, commit or push occurred.

## Corrected budget — Batch11.7A, 2026-11-26

Total credits are **$194.68**, protected reserve **$50**, and net deployment allowance **$144.68**. The reserve is deducted once. Earlier $94.68 figures and the budget-only NO-GO conclusion were incorrect and are superseded. Seven days now models $97.32 including $10 contingency/$6 cleanup, or **$144.58 with combined RDS CPU-credit stress and illustrative18% tax on the entire envelope**, leaving only $0.10 within the net allowance. This is arithmetic, not a billing guarantee or deployment GO. Exact account eligibility, regional rates, tax and technical gates remain unverified. See [Batch11.7A](BATCH_11_7A_SECURITY_AND_ARGOCD.md) for the authoritative current itemized costs, complete Argo components and blockers.

## Implemented profile and capability preservation

A separate `deployment_profile=portfolio` binds eu-west-1, isolated `cf-portfolio-dev` names/state, one fixed on-demand nonburstable m6a.xlarge worker, single-AZ db.t4g.small, IAM database authentication, strict managed VPC CNI, one NAT, one STS endpoint and disabled inference worker. Portfolio plans require explicit TLS and a syntactically valid teardown timestamp. These bounds do not prove account eligibility, a future deadline, an implemented cleanup mechanism, price freshness or capacity. Example inputs deliberately remain incomplete and cannot be deployment evidence.

Enterprise defaults, its reviewed example files and the old limited preview remain separate. The old preview disables drift, billing access and Rollouts; it is not reused as this profile. Portfolio rendering requires real scheduled drift and Argo support, keeps provisioning authorization, service identities, signed frontend identity, RBAC, approvals, local semantic RAG and immutable image digests. It keeps tenant non-root/seccomp/read-only/Service 8080 admission and isolation controls. It does not activate any external AI provider or worker.

All six application Deployments are rendered with one replica and HPA maximum one. The temporary single-node profile changes topology minimum domains to one and permits infrastructure-service disruption; enterprise retains its two-domain behavior and protected infrastructure PDB. There is no HA or uninterrupted node-drain promise. Rollouts still have surge capacity; tenant quota permits four 100m/128Mi default-request pods, sufficient for active two plus preview two, with Prometheus-based analysis. Larger or multiple simultaneous tenant deployments can be rejected by quota; rollback must be tested at this bound. Four-probe live admission tests need an empty test namespace, before normal tenant deployment. No quota bypass is added.

The four capabilities remain enabled in source: authorized Terraform provisioning and real read-only drift; AWS billing/inventory and Kubernetes FinOps; project-owned self-service rolling/canary/blue-green deployments, promotion/rollback/remediation; and offline pretrained local semantic AIOps. Real AWS functionality is **not verified**: restricted API connectivity, quotas, exact identities and live acceptance remain blockers. One approved EC2 demonstration resource and one tenant namespace are cost assumptions, not globally enforced account/project limits. More namespaces or AWS resources invalidate the estimate.

## Capacity model

`python3 scripts/portfolio-plan.py` reads the six actual application request definitions, raises AIOps and infrastructure memory requests to 512Mi, and includes explicit cached system/controller/monitoring budgets. This is request arithmetic, not measured cluster scheduling or load acceptance.

| Phase (one node) | CPU requests | Memory requests | Pods |
|---|---:|---:|---:|
| Steady, admitted tenant peak and real drift | 3010m | 6408Mi | 26 |
| All six applications surging, tenant peak and drift | 3810m | 8072Mi | 32 |
| Ordered migration with old release, tenant peak and drift | 3210m | 6920Mi | 27 |

Node model: 4000m/16384Mi raw; 3920m/14819Mi after conservative reservations; 58 pod slots and 56 secondary IPs (4 ENIs × 14 secondary addresses). All phases conservatively fit those IP counts. Migration plus simultaneous all-app surge plus drift would need 4010m and must not overlap; existing migration sync ordering remains required. Actual AMI memory/maxPods/allocatable, controller sidecars, CNI overhead and subnet IP availability require readback. System/controller budgets assume one replica each on the sole node, including CoreDNS; default two-replica charts/add-ons cannot be applied unchanged. Argo is budgeted at 100m/256Mi, authenticated proxy at 100m/128Mi, monitoring at 450m/1024Mi. Proxy implementation and those budgets are unverified. Additional admission/secret/controller sidecars invalidate the fit.

Real prior semantic evidence measured 317.69922MiB RSS. Portfolio requests 512Mi and limits 1Gi for AIOps; that does not prove concurrent-request memory or rule out OOM. Infrastructure requests 512Mi/limits1536Mi for native Terraform. Python request concurrency is bounded at four in this profile; Go pools reduce from default ten to two (only values 2–10 accepted). An illustrative connection peak is 6 for three Go services, 2 drift, 2 migration and up to 8 Python connections: 18, with a required live database connection ceiling/readback allowing at least 32 including administration. Pool limits do not limit PostgreSQL memory per query. RDS IAM overhead on a 2GiB instance is a blocker until measured. Worker 4 vCPU plus a 2-vCPU tenant EC2 instance needs at least six relevant regional on-demand vCPU quota; none is assumed granted. The demonstration t3.micro's Standard CPU-credit setting is a proposal, not implemented in the existing generic EC2 generator; Unlimited surplus would be additional expense.

Storage model: encrypted node20GiB, monitoring20GiB, tenant EC2 root8GiB; RDS20GiB gp3 with automatic growth disabled; EFS5GiB assumed actual usage; state2GiB; durable OCI5GB; excess backups2GiB. EFS PVC size is not an EFS storage quota. Pod ephemeral limits can contend with the node disk, and image pulls/ONNX extraction must leave eviction headroom. All nine release images and signed contracts remain required, including inactive worker and migration images. No image was rebuilt or published. Immutable candidate/acquisition contracts were not changed.

## Pricing and account evidence

Official sources were checked read-only on 2026-11-25. EKS standard support is $0.10/cluster-hour, extended support $0.60. Kubernetes 1.35 is currently standard-supported; portfolio source explicitly selects STANDARD support to avoid silently pricing extended support. Exact compatible managed CNI build remains unbound; official documentation requires VPC CNI 1.21+ on EC2 Linux, strict network-policy support and matching Service/target ports. Existing 8080→8080 tenant controls are preserved. Sources: [EKS pricing](https://aws.amazon.com/eks/pricing/), [version lifecycle](https://docs.aws.amazon.com/eks/latest/userguide/kubernetes-versions.html), [CNI requirements](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html).

The official cached EC2 Price List capture in `deploy/preflight-37.2.6/ec2-catalog.json`, checked 2026-11-22T10:24:42Z, lists eu-west-1 m6a.xlarge Linux shared On-Demand SKU EDH4MHKR5RBUU87K at $0.1926/hour, 4vCPU/16GiB. This exceeds the existing deployment price-freshness window; it is planning evidence only. Public regional pricing tables did not expose every dynamic regional quote during this audit. **Other exact regional numbers below are unverified planning inputs, not newly verified official offers.** No AWS Pricing API was called. Fresh regional quotes for every line and applicable taxes remain mandatory before authorization. See [EC2](https://aws.amazon.com/ec2/pricing/on-demand/), [RDS](https://aws.amazon.com/rds/postgresql/pricing/), [VPC](https://aws.amazon.com/vpc/pricing/), [PrivateLink](https://aws.amazon.com/privatelink/pricing/), [EBS](https://aws.amazon.com/ebs/pricing/), [EFS](https://aws.amazon.com/efs/pricing/), [ALB](https://aws.amazon.com/elasticloadbalancing/pricing/), [API Gateway](https://aws.amazon.com/api-gateway/pricing/), [KMS](https://aws.amazon.com/kms/pricing/) and [ECR](https://aws.amazon.com/ecr/pricing/).

RDS T3/T4g uses Unlimited credits; excess CPU is $0.075/vCPU-hour across regions. There is no EC2-style Standard switch for this DB. Stress adds 2 × $0.075 × runtime hours conservatively, not a prediction of utilization. Cost Explorer charges $0.01 per paginated request: 50/day is an explicit usage allowance, not an enforced limit; existing reads/pagination can exceed it. [RDS credit pricing](https://aws.amazon.com/rds/postgresql/pricing/), [Cost Explorer pricing](https://aws.amazon.com/aws-cost-management/aws-cost-explorer/pricing/).

The current new-signup service table includes EKS, EC2, RDS, EBS/EFS and ECR, but warns about restricted networking/security features and cross-region features. Its presence does not prove this account, IAM federation, custom VPC, global billing endpoints or existing promotional credits are eligible. Verify actual signup date/plan, service/feature availability, available credit amount, expiration, eligible charges, tax/currency and billing permissions without upgrading. The user-provided $144.68 is an allowance, not verified account balance. Any upgrade or inability to use required security features is a NO-GO. [Supported services](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html), [Free Tier terms](https://aws.amazon.com/free/free-tier-faqs/).

## Restricted connectivity design and unimplemented boundaries

Runtime pods retain default deny. STS uses a single private regional endpoint and narrowly bound /32 destinations. CE, Budgets, Pricing and public AWS APIs do not become reachable merely by adding STS. Portfolio rendering binds distinct authenticated HTTPS CONNECT proxy credentials for infrastructure, FinOps and drift, TLS public trust bundle and explicit private API host. It only permits those pods to reach the selected in-namespace proxy on8443, alongside existing approved private database/API/monitoring dependencies. No 0.0.0.0/0 runtime rule is added. Go rejects non-HTTPS/arbitrary proxy destinations/wrong principals; FinOps additionally requires an existing trust file, finite timeouts and one attempt. Certificate/hostname verification must remain enabled; proxy credentials never belong in source or logs.

**No proxy image, workload, ACL implementation, certificate or registry/node integration was selected or deployed.** Deployment is blocked until a digest-bound reviewed implementation proves per-principal authentication, destination/port443 allowlists, safe DNS resolution/no rebinding, TLS CONNECT without TLS interception, request/connection/byte limits, audit redaction and fail-closed behavior. Its trust bundle must contain approved proxy roots AND required public AWS roots; setting a bundle path is not proof of trust correctness. Private Kubernetes API, DB, local services and exact regional STS bypass the proxy; NO_PROXY host/IP readback must prove no unintended bypass. No proxy egress policy is fabricated here.

Proposed exact destinations, to be reduced against actual native provider traces and IAM policies before approval:

- FinOps: ce.us-east-1.amazonaws.com, budgets.amazonaws.com, api.pricing.us-east-1.amazonaws.com, ec2.eu-west-1.amazonaws.com, monitoring.eu-west-1.amazonaws.com; regional STS privately. Global/region billing compatibility and credit treatment need account confirmation.
- Infrastructure: ec2/rds/eks regional endpoints, iam.amazonaws.com and exact approved state/application-bucket S3 endpoints; native Terraform dependencies only from approved immutable acquisition, never a public provider/module download at runtime. Include only service endpoints justified by reviewed provisioned resource types.
- Drift: same reviewed Describe/Get endpoints plus exact state bucket reads; never provisioning/write permissions. The existing IAM action restrictions remain authoritative; hostname allowlisting alone cannot make read-only authorization.
- Nodes/controllers: exact approved GHCR/ECR registry/token/blob hosts, regional ECR API/dkr and required S3 layers, EKS/EC2/ELB, regional STS and CSI dependencies. A bounded node/containerd registry path or equivalent reviewed egress filter must be implemented and tested separately. Pod policies do not constrain host networking, kubelet or containerd. The existing node/NAT path is NOT a restricted-egress proof. Standard NetworkPolicy has no FQDN filtering. No wildcard *.amazonaws.com, arbitrary CONNECT destinations or Google/Gemini access is approved.

## State CMK, plaintext and identity findings

Optional binding to an existing exact regional/account state CMK enables SSE-KMS plus S3 bucket keys. Writer policy adds only Decrypt/GenerateDataKey for that key, conditioned on regional S3 ViaService and the bucket encryption context; read-only drift adds only Decrypt under the same conditions. Bucket keys use bucket context, while existing S3 object-prefix permissions still restrict state reads/writes. Existing backend encryption/locking/versioning/public block/TLS policy/prevent_destroy remain. An independent key policy must permit only reviewed operators/runtime/drift and recovery principals; key ownership, rotation, deletion prevention and restore remain unverified. No CMK or key-policy change was made. Four CMKs are modeled at $4/month plus request allowance. **AWS-0132 remains open for the unbound default AES256 state configuration**; conditional source scanning is not proof that the deployed bucket uses CMK.

An optional existing ACM certificate and exact SNI hostname enable API Gateway verified HTTPS → internal ALB443 and scoped VPC-link rules. Public HTTPS remains. No domain, private CA or certificate acquisition is introduced. Certificate ownership, trust chain, hostname and rotation must be verified. This addresses only that hop: target group remains HTTP3000, and other internal HTTP service traffic remains. Simply changing ALB targets to HTTPS would not establish verified target identity: ALB does not validate target certificates. A reviewed workload TLS/identity termination design and integration testing are still needed; no expensive private CA is silently added. **AWS-0054 remains Critical/open**. [API Gateway private TLS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html), [ALB target certificate behavior](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/load-balancer-target-groups.html).

The custom Go SigV4 path remains narrow (rds-db/host signed, 900-second token, fresh per physical connection, regional HTTPS STS, projected JWT reread/refresh, bounded response/timeouts/no redirects/no static/node credential fallback). Its SDK-oracle deterministic signature regression passes. No signer refactor is justified by this offline review. Python retains SDK web-identity refresh and verify-full direct RDS TLS. Live RDS IAM grants with PostgreSQL16 nondelegable rds_iam membership, reconnection after credential rotation, clock skew, CA rotation and recovery still need proof. No RDS Proxy or new paid identity service is introduced.

KSV-0056 remains **High/open**: essential tenant Service GET/CREATE/PATCH are retained. Batch11.4 independent evidence-bound risk governance remains pending, without a waiver or altered scanner threshold. Release execution remains denied pending independent approval; all PostgreSQL/semantic/acquisition/immutable-artifact gates remain mandatory.

## Alerts, backup and teardown proposal

Before a later approved deployment, require billing-owner notification at $50/$65/$75/$80 gross run spend, forecast-to-$94.68 alerts, 6-hour operator checks, credit-expiry checks, and recorded teardown owner/deadline. Alerts are delayed and do not stop billing. No budget, alarm, automatic teardown or approval setting was created. Stop new demos when remaining usable credits minus unbilled usage cannot cover reserve plus cleanup. Retries, rollouts and rejected requests can still consume money.

RDS backups retain seven days; deletion protection and explicit unique final snapshot approval remain. Test encrypted restore and application authorization, not merely snapshot existence. Stop is not teardown; RDS can restart automatically, and storage/backups remain billable. Capture drift/state/immutable release/DB restore evidence before approved destruction. Delete tenant resources and controller-created ALBs/target groups first, then endpoints/NAT/EIPs, volumes/snapshots, DB after approved recovery snapshot, EFS/mount targets, logs and unneeded secrets/images. Audit final billable inventory and delayed charges. Protected state/versioned objects, retained OCI evidence, snapshots and KMS keys may intentionally survive; assign owners/retention and include residual costs. Do not remove prevent_destroy, delete backups/keys or bypass approvals to achieve the budget.

## Verification and remaining blockers

- Final focused source/security/rendering suite: **140 passed**. New portfolio regressions: 12 passed (budget/rate rejection, disabled inference, fixed capacity, drift/Rollouts required, distinct proxy credentials, tenant quota/security equivalence).
- Shared Go identity tests and all three Go service suites passed using cached toolchain/modules, GOPROXY off. Includes pool/proxy adversarial cases and SigV4 oracle.
- AIOps: 344 passed, 10 skipped. FinOps: 256 passed, 1 skipped, bounded offline runs. PostgreSQL-dependent skips are NOT live database success.
- Terraform development: 13 mocked tests passed; bootstrap: 9 mocked tests passed. Both cached validates pass (bootstrap existing deprecated expected_bucket_owner warning). No backend initialization or real cloud execution.
- 58 preseeded portfolio documents pass cached strict schemas after per-schema manifest SHA256 verification. ExternalSecret v1 is absent from the cached bundle, so that alternative is not validated here. No Kubernetes API/admission/CNI/CSI/Argo/live endpoint acceptance ran.
- Unsuppressed cached Trivy: 58 platform documents have zero High/Critical results; tenant baseline has KSV-0056 High; IaC source scan reports AWS-0054 Critical. Raw JSON retained in /tmp/cloudforge-117-{platform,tenant,iac}-trivy.json. Source snapshots remove old inline ignores only in /tmp and omit the VPC module reference to prevent downloads. AWS-0132 default risk remains explicitly open even where conditional scanning does not emit it. This is not an all-clear or waiver.
- Working-source Gitleaks scan: zero findings; separate full-history scan finds six generic-api-key records in earlier commits. No values are printed. History is not rewritten and no ignores added. CI history scan is therefore NOT green; these need independent triage.
- Broad cached source suite (loopback-only Python networking, existing dependencies): 422 passed, 2 skipped, 6 failed. One is the six historical Gitleaks records; five monitoring TLS tests load package-relative-import modules as standalone files and fail ImportError following earlier Batch11.1 changes. These are existing harness failures outside the profile correction, not proven TLS defects or a security bypass. No tests or required gates were skipped to claim success. Initial system-Python run additionally lacked psycopg and could not open local sockets; bounded rerun resolved those environmental limitations. New final quota test was verified separately after that broad run.
- Whitespace checks pass. No model/archive/wheel or credentials were added. Acquisition source/evidence and enterprise examples are unchanged against the Batch11.7-start snapshot. Acquisition SHA256 remains `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`, reviewed_by null/pending human approval. Source main SHA and Git index remain unchanged.

Release blockers: only $0.10 modeled combined-stress/tax headroom; fresh regional quotes/account/credit/tax eligibility; regional vCPU/IP quotas; exact CNI build; bounded controllers/observability; authenticated proxy and node registry path; aggregate tenant/AWS provisioning/cost limits; RDS IAM/low-memory/Unlimited-credit acceptance; storage/image extraction/zone and full rollout/rollback headroom; encrypted backup restore; durable image/evidence publication and verification; internal TLS and state CMK binding; six historical secret-scan findings and monitoring test harness failures; real admission/network/isolation acceptance; mandatory hosted PostgreSQL/semantic verification; and independent risk/release approvals. No production or portfolio GO is issued.

## Historical pre-Argo itemized planning costs (superseded by Batch11.7A)

Rates and quantities are in `deploy/portfolio/cost-inputs.json`; totals use unrounded Decimal arithmetic. Monthly means 730 hours, not an eligible monthly commitment.

| Item | Daily | 7 days | 10 days | 730 hours |
|---|---:|---:|---:|---:|
| EKS standard control plane | 2.40 | 16.80 | 24.00 | 73.00 |
| m6a.xlarge nonburstable worker | 4.63 | 32.36 | 46.23 | 140.60 |
| RDS db.t4g.small Single-AZ base | 0.84 | 5.88 | 8.40 | 25.55 |
| single NAT gateway | 1.16 | 8.07 | 11.52 | 35.04 |
| NAT public IPv4 | 0.12 | 0.84 | 1.20 | 3.65 |
| internal ALB | 0.61 | 4.24 | 6.05 | 18.40 |
| ALB capacity average 0.1 LCU | 0.03 | 0.15 | 0.21 | 0.62 |
| STS interface endpoint one AZ | 0.24 | 1.68 | 2.40 | 7.30 |
| one approved tenant t3.micro Standard credits | 0.28 | 1.92 | 2.74 | 8.33 |
| gp3 node20 + monitoring20 + tenant8 GiB | 0.14 | 0.98 | 1.39 | 4.23 |
| RDS gp3 20 GiB | 0.09 | 0.59 | 0.84 | 2.54 |
| EFS assumed 5 GiB actual not quota | 0.06 | 0.38 | 0.55 | 1.65 |
| S3 state/evidence 2 GiB | 0.01 | 0.02 | 0.02 | 0.05 |
| four customer-managed keys incl state | 0.14 | 0.93 | 1.32 | 4.00 |
| backup excess assumed 2 GiB | 0.01 | 0.05 | 0.07 | 0.19 |
| logs ingestion/retention allowance | 0.15 | 1.05 | 1.50 | 4.57 |
| API requests allowance 10000/day | 0.01 | 0.08 | 0.10 | 0.31 |
| NAT data 1 GB/day | 0.05 | 0.34 | 0.48 | 1.46 |
| cross-AZ data 1 GB/day | 0.01 | 0.08 | 0.10 | 0.31 |
| internet egress 1 GB/day no free deduction | 0.09 | 0.63 | 0.90 | 2.74 |
| KMS/S3 requests allowance | 0.01 | 0.08 | 0.10 | 0.31 |
| Cost Explorer 50 paid paginated requests per day | 0.50 | 3.50 | 5.00 | 15.21 |
| durable OCI image and evidence storage assumed 5 GB | 0.02 | 0.12 | 0.17 | 0.50 |

| Total scenario | Daily | 7 days | 10 days | 730 hours |
|---|---:|---:|---:|---:|
| Usage | 11.53 | 80.67 | 115.24 | 350.51 |
| Usage + $10 contingency + $6 cleanup | 27.53 | 96.67 | 131.24 | 366.51 |
| Plus conservative RDS CPU surplus | 31.13 | 121.87 | 167.24 | 476.01 |
| 18% usage-tax sensitivity (not an asserted tax rate) | 29.60 | 111.19 | 151.98 | 429.60 |

## Exact Batch 11.7 changed files

Compared with the per-file SHA256 snapshot taken before this batch (earlier batches remain unstaged).

- `deploy/portfolio/cost-inputs.json`
- `deploy/portfolio/kubernetes-profile.example.json`
- `deploy/portfolio/planning-estimate.json`
- `docs/BATCH_11_7_PORTFOLIO_PROFILE.md`
- `infrastructure/terraform/bootstrap/drift.tf`
- `infrastructure/terraform/bootstrap/iam.tf`
- `infrastructure/terraform/bootstrap/runtime_trust.tftest.hcl`
- `infrastructure/terraform/bootstrap/s3.tf`
- `infrastructure/terraform/bootstrap/state_cmk.tf`
- `infrastructure/terraform/environments/dev/api_gateway.tf`
- `infrastructure/terraform/environments/dev/eks.tf`
- `infrastructure/terraform/environments/dev/locals.tf`
- `infrastructure/terraform/environments/dev/portfolio.backend.hcl.example`
- `infrastructure/terraform/environments/dev/portfolio.tf`
- `infrastructure/terraform/environments/dev/portfolio.tfvars.example`
- `infrastructure/terraform/environments/dev/private_endpoints.tf`
- `infrastructure/terraform/environments/dev/security.tftest.hcl`
- `scripts/portfolio-plan.py`
- `scripts/render-kubernetes.py`
- `scripts/render-tenant-isolation.py`
- `services/aiops-service/app/semantic_startup.py`
- `services/deployment-service/internal/database/database.go`
- `services/finops-service/app/aws_finops_client.py`
- `services/finops-service/app/main.py`
- `services/finops-service/app/rds_auth.py`
- `services/finops-service/app/test_rds_auth.py`
- `services/infrastructure-service/internal/database/database.go`
- `services/project-service/internal/database/database.go`
- `services/service-identity/rds.go`
- `services/service-identity/rds_test.go`
- `tests/test_drift_security.py`
- `tests/test_portfolio_profile.py`
- `tests/test_private_terraform_security.py`
