# Batch 12 deployment decision

**NO-GO.** The deployment inputs remain the nine signed image digests in the contract for main `763c55cf00e611ce05a3b8b23aee148aebc9adfb`, run `46238320999`, contract SHA256 `c62203ae8e9ca42aff7eb5c1656f7c06e7f6804bee186abf5cb9fc17291f92d7`. The retained ZIP still matches GitHub's archive checksum. Source fixes do not alter the signed image bytes.

## Capacity and evidence

A local Docker cache comparison found zero exact matches for the nine signed image content IDs. Three read-only samples of the existing development stack were mostly idle and used different image builds. Peak CPU and memory across the samples were frontend 0.00%/95.95 MiB, FinOps 0.33%/74.64 MiB, Prometheus 0.10%/116.10 MiB, AIOps 0.31%/66.10 MiB, infrastructure 0.05%/10.45 MiB, deployment 0.24%/13.58 MiB and PostgreSQL 0.23%/55.76 MiB. Historical ONNX RSS was 317.70 MiB. These observations cannot justify reducing requests. Use verified cached release images and the exact controller stack when available. Measure startup, warm representative concurrency, migration, one-workload rollout and node loss. Record CPU rate and throttling, working-set p95/p99 and peaks, OOM/restarts and latency by container. Re-run placement and rollout against measured requests, reserved CPU, subnet/ENI capacity and PVC topology.

The 8-vCPU Ireland standard quota fits three 2-vCPU workers and one tenant. Three m7i-flex.large workers have a 2,400m aggregate CPU baseline before reservations versus 4,910m steady and 5,160m serialized rollout requests. The c7i-flex.large has the same CPU floor and half the memory, which also fails three-node aggregate memory sizing. Free Tier eligible non-Flex T instances are burstable, with 1–2 GiB each, and cannot meet the worker capacity at this node count. The AMD64 image contract also excludes substituting Graviton workers without architecture proof. Fixed-performance m6a/m7i candidates are outside the documented eligible instance list. A possible quota increase from 8 to 10 would permit four workers plus one tenant, but the Flex CPU floor would still be only 3,200m versus 5,200m steady demand. The owner may check Service Quotas in Ireland for the standard On-Demand quota (L-1216C47A). Request only if AWS confirms it is free and keeps the account on Free Plan, and if measured capacity identifies an effective target.

## Cost and account owner confirmations

The three-worker model remains a pricing sensitivity for a blocked candidate. It includes $10 contingency and $6 teardown allowance in each window, plus RDS CPU surplus in stress. All values are USD. The last column assumes full offset, including the tax sensitivity, solely to show reserve arithmetic.

| Billable window | Expected incl. teardown | RDS stress before tax | Stress with 18% tax | Credits left |
| --- | ---: | ---: | ---: | ---: |
| 24h | 32.89 | 36.49 | 43.06 | 151.47 |
| 48h | 49.78 | 56.98 | 67.23 | 127.30 |
| 96h | 83.55 | 97.95 | 115.58 | 78.95 |

The recorded $194.53 balance leaves $144.53 before other commitments after protecting $50. The tax sensitivity does not establish the amount payable. Start teardown six hours before the selected T+24/48/96h deadline and finish active-resource shutdown by that deadline, measured from first billable usage. Stop earlier if eligible spend, retained liabilities or expiry threaten the reserve.

In **Billing → Free Tier / Credits**, confirm FREE/ACTIVE, the balance net of unbilled usage, each usable credit's expiry beyond teardown, and coverage for the exact plan line items. In **Billing → Bills / Tax Settings**, confirm invoice entity, tax jurisdiction, treatment of covered usage and **$0 payable**, including any uncovered tax. Confirm with AWS that the selected EC2/AMI, private EKS, RDS and backups, NAT/endpoints, VPC Link/internal ALB, S3 logging, ACM, KMS, Secrets Manager, disks and logs are allowed on this account without activating paid features. Confirm external DNS/registry/operator/witness obligations cost $0. Record a redacted owner receipt. Keep the account on Free Plan.

## Reproducible saved plan

1. Approve a clean infrastructure source and manifest SHA. The checked-in release baseline and local Batch 12.2 HTTPS/portfolio overlay are distinct. Review and land the deployment overlay with its Terraform, manifest and immutable controller inputs before authorizing use. Bind the nine digest references from the signed contract. Do not substitute the older local image tags.
2. Bind the owner-approved IAM role and existing VPC-connected operator SG, and establish private DNS/routing on 443. Review a bootstrap/network stage if this SG cannot exist before the reviewed VPC. Bind the dedicated Ireland ALB bucket with public access blocked, Bucket owner enforced, SSE-S3, TLS-only policy, account/region-scoped delivery writes and 14-day retention. Bind a regional non-exportable ACM certificate for the exact hostname after the owner validates DNS. Require API Gateway TLS hostname validation on the internal ALB listener and prove trusted-certificate success and wrong-name/untrusted-certificate failure before public DNS cutover.
3. Bind only external secret ARNs, approved property names, workload IAM subjects, registry references and the RDS verified CA/hostname in Terraform/GitOps. The owner enters secret payloads directly in Secrets Manager. Require scoped access, readiness and successful rotation without publishing values. Review the approved CNI version, exact workload and rollout, state backend, DB final snapshot and teardown arrangements.
4. With an authorized existing encrypted locked backend, no-paid-operation confirmation and exact non-secret inputs, run from each reviewed Terraform root:

   ```bash
   terraform init -lockfile=readonly -backend-config="$BACKEND_CONFIG"
   terraform validate
   terraform plan -input=false -lock-timeout=60s -var-file="$REVIEWED_INPUTS" -out="$RESTRICTED_PLAN"
   sha256sum "$RESTRICTED_PLAN"
   ```

   Keep the plan and state restricted. Review the complete resource and pricing inventory, approval binds, secure logging, and deletion/retention sequence. Obtain separate owner approval before any execution. The exact saved plan was deferred because the approved deployment baseline and real account bindings are incomplete.

[AWS EC2 Free Tier](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html) · [AWS Flex CPU](https://docs.aws.amazon.com/ec2/latest/instancetypes/) · [AWS quota requests](https://docs.aws.amazon.com/ec2/latest/UserGuide/ec2-resource-limits.html) · [AWS Free Plan](https://aws.amazon.com/free/) · [AWS promotional credit terms](https://aws.amazon.com/awscredits/)
