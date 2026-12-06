> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 12.2 AWS deployment plan

**NO-GO.** Release identity remains main `763c55cf00e611ce05a3b8b23aee148aebc9adfb`, run `46238320999`, contract SHA256 `c62203ae8e9ca42aff7eb5c1656f7c06e7f6804bee186abf5cb9fc17291f92d7`. The Git-ignored Batch 12.1 ZIP is the input for the nine signed image digests. The infrastructure and manifest source require their own reviewed commit. Swagger SRI changes do not alter the published image bytes.

## Account and capacity

- Read-only AWS checks on 29 November 2026 returned FREE/ACTIVE, USD 194.53, plan expiry 27 March 2027 17:59 IST, 8 Ireland standard vCPUs and zero existing Ireland EC2 instances. There were no visible S3 buckets or regional ACM certificates. AWS publishes service-level Free Plan availability. The account owner must confirm exact selected-feature eligibility, credit expiry and applicable charges in Billing or with AWS, including the account's invoicing entity, any payable tax and existing commitments. Free Tier credits are subject to their own terms. AWS advertises zero charges for supported usage on an unchanged Free Plan. Promotional credit terms exclude applicable transaction taxes and the team has no account-specific tax receipt.
- Candidate: fixed three amd64 m7i-flex.large workers, plus one 2-vCPU tenant. No same-quota witness, autoscaling or surge. The region reports 3 ENIs and 10 IPv4 addresses per ENI. With secondary IPv4 addressing this models 27 pod IPs and 29 total pod slots per node, or 81 and 87 across three. The three planned private /24s have 251 usable IPv4 addresses each before allocations. The modeled peak is 46 pods for serialized rollout or migration. Check actual node placement, ENI warm pools, available subnet IPs and the reserved IPs for ALB/VPC Link/EKS/RDS/endpoints. Cluster-wide totals cannot prove per-AZ placement or volume scheduling.
- Modeled worker requests versus allocatable: 4,910m steady, 5,160m rollout and 5,110m migration, against 5,790m nominal. The full simultaneous surge requires 6,060m. The 40% baseline gives at most 2,400m before reservations, leaving a 2,510m steady deficit. A one-node drain also leaves only 3,860m nominal capacity. Hold deployment until the owner supplies exact rendered workload sizing and evidence of sustainable request/service capacity, recovery and rollout behavior without relying on guaranteed bursting. Require the operator role, a reachable VPC-connected operator SG, private DNS/443 and a reviewed placement and network-policy test plan.
- Four-day estimate for this candidate: $67.55 usage, $83.55 with $10 contingency and $6 cleanup, $97.95 with RDS surplus stress, or $115.58 with illustrative 18% tax. The stress balance is $78.95 if covered, $28.95 over reserve. The tax sensitivity adds $17.63 and is not proof of a payable amount. Validate logging storage/requests, other accrued usage, retained items and all external obligations against the allowances and prove zero payable. Current ceiling is $144.53 less other committed spend. Start teardown by T+90h, complete active-resource shutdown by T+96h from first billable resource, and sooner if the reserve, credit expiry or account eligibility is threatened. Owner sets actual UTC dates and reserves cleanup capacity before any deployment.

## ALB logging and TLS

The portfolio guard requires an existing reviewed bucket. Prepare a dedicated eu-west-1 bucket with all four public-access blocks, Bucket owner enforced, S3-managed AES256 encryption, TLS-only access and a 14-day lifecycle expiry for the log prefix. Leave versioning off for this dedicated bucket. Keep human read access restricted to approved operators and do not put credentials in URLs. Bind this delivery statement using the approved bucket and account values:

```json
{
  "Sid": "AllowAlbLogDelivery",
  "Effect": "Allow",
  "Principal": {"Service": "logdelivery.elasticloadbalancing.amazonaws.com"},
  "Action": "s3:PutObject",
  "Resource": "arn:aws:s3:::BUCKET/cloudforge/internal-alb/AWSLogs/ACCOUNT_ID/*",
  "Condition": {
    "ArnLike": {
      "aws:SourceArn": "arn:aws:elasticloadbalancing:eu-west-1:ACCOUNT_ID:loadbalancer/*"
    }
  }
}
```

Add a separate deny for S3 actions on the bucket and its objects when `aws:SecureTransport` is false. Verify region, policy, delivery test object and real log records after separate authorization. Disable delivery before removing the bucket. Include its retained logs in the final bill reconciliation. This addresses S6258 in the portfolio configuration. SonarCloud reported a failed new-security gate on the release SHA. Local Swagger SRI pins both assets to the CDN alias’s observed version, 5.36.0. SonarCloud must analyze the reviewed commit before closure can be recorded. Hosted scanner warnings still require the owner’s analysis task access.

The existing edge overlay addresses S5332 with internal HTTPS 443, the listener ARN and API Gateway `tls_config.server_name_to_verify` on the approved public hostname. A regional ACM public **non-exportable** certificate with that SAN can serve the listener and Regional custom domain without an ACM certificate fee. Owner must approve external DNS cost and complete the validation CNAME before routing. Validate successful private integration and failure with mismatched/untrusted certificates. No plaintext listener or verification bypass. ALB-to-node HTTPS encrypts the backend hop, and ALB target connections do not validate the target certificate. The existing HTTP API remains the frontend edge. Keep the review-only Argo edge gated and require its existing protocol/identity acceptance before exposure.

## Plan and deployment gates

1. Review the infrastructure and GitOps commits and the state/account boundary. Resolve the absent backend, log bucket, certificate/DNS validation, exact VPC operator access, final snapshot identity and CNI build. A fresh state and a privately reachable operator SG must be planned explicitly. Separate the bootstrap/network prerequisite plans as needed and approve them before any dependent stage. Retain the state, locks and review artifacts in controlled storage.
2. Verify the release ZIP with the source verifier in portfolio mode. Render the protected GitOps commit using exact digest refs from the verified contract. Approve separate controller artifacts and image locks for Argo CD, Valkey, CSI and monitoring. Only enable supported components from the preserved profile. Verify selectors, deny-by-default rules, admission, actual overlays and controller RBAC with the exact renders.
3. With an authorized existing locked backend and verified non-secret inputs, run `terraform init -lockfile=readonly -backend-config=OWNER_BACKEND_FILE`, `terraform validate` and `terraform plan -input=false -lock-timeout=60s -var-file=OWNER_INPUTS -out=RESTRICTED_PLAN` from each applicable root. Review the resource/feature allowlist, IAM, DNS, spend, state lineage and teardown dependencies. Bind the saved plan hash to the reviewed source and owner approval. Store plan and state securely. Portfolio backend settings are separate from the release SHA’s hard-coded dev backend. This procedure is deferred until the owner verifies plan-time reads and backend operations fit the zero-cash boundary. Local Terraform validation, two mocked plans and 28 targeted Python tests passed. The cached Trivy configuration scan returned 3 medium and 9 low results. The medium checks cover RDS IAM authentication, deletion protection and VPC flow logs. Verify the first two against the exact saved plan and obtain a decision on the flow-log finding and its cost. Mock plans do not verify AWS eligibility or deployment behavior.
4. After separate execution authorization, establish RDS verified TLS and independent DB roles and grants, then bind the workload IAM identities. Bootstrap ESO and Argo with scoped repository and registry access, seed Secrets Manager through the owner channel, and verify metadata and Ready conditions without emitting values. Keep payloads out of Git, image layers, Terraform inputs/state and CI. Confirm migrations precede workloads and test dashboard/alert routing, image rollback, tenant isolation and the HTTPS edge before DNS cutover.
5. At the deadline remove workloads and controller-owned resources before network teardown, disable log delivery, retain only approved recovery state, and reconcile DB snapshots, storage, keys, logs and delayed billing. Keep the protected $50 reserve and verify zero payable before closeout.

[AWS Free Plan](https://aws.amazon.com/free/) · [AWS promotional credits](https://aws.amazon.com/awscredits/) · [AWS-supported services](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html) · [ALB access logging](https://docs.aws.amazon.com/elasticloadbalancing/latest/application/enable-access-logging.html) · [HTTP API private integration TLS](https://docs.aws.amazon.com/apigateway/latest/developerguide/http-api-develop-integrations-private.html)
