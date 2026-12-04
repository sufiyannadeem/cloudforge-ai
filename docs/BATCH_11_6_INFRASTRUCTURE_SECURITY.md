> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.6 — infrastructure security corrections, pending live acceptance

Status: review-only source changes. No AWS calls/provisioning, settings mutation,
provider activation, registry publication, workflow dispatch, commit or push.
Batch 11.1–11.5 acquisition/model/release/approval/tenant scanner controls retained.
The current working tree is not a hosted-verified production release.

## RDS IAM and connection compatibility

Confirmed gaps: the RDS instance did not enable IAM authentication, most runtime
clients/pools still used DSN passwords, migration Jobs had no IAM role or STS egress,
and principal-audit SQL rejected even the required RDS authentication membership.

The opt-in enterprise IAM profile now enables RDS IAM and supplies exact
`rds-db:connect` resources using the database RESOURCE ID (not instance name),
region/account and specific users. Runtime identities are cf_project,
cf_infrastructure, cf_deployment, cf_aiops, cf_finops_project/cf_finops_audit;
cf_migrator, cf_drift and cf_inference remain separate. No master-user credentials
are delivered to applications and no database token/password is stored in Terraform.

Go pgx pools install BeforeConnect for every physical connection, including startup,
reconnections and migration/drift use of the shared connection constructors. A fresh
900-second RDS SigV4 login token is generated per connection. Established sessions
are not recycled merely because the login token expires. The small standard-library
IRSA adapter signs locally, uses only fixed regional HTTPS STS, reads the rotating
projected token again on credential refresh and caches one credential set per pool.
It refreshes before expiry, bounds responses/timeouts, rejects redirects and returns
stable sanitized errors with no credential/body logging. Static credentials, profiles,
unknown auth modes, DSN passwords, aliases/multiple hosts, wrong principals and TLS
fallbacks are rejected. Hostname verification and explicit CA roots are required;
TLS minimum is at least 1.2. No Go SDK was cached, so no dependency/download was added;
the SigV4 implementation is checked against an independent cached botocore oracle.
It still needs independent security review and actual STS/RDS acceptance.

Python AIOps, FinOps (including separate project-read/audit DSNs), readiness, migration,
DBA budget import and the isolated reservation worker use a per-connection adapter.
The worker forces IAM even if the generic profile is password. The bounded SDK-client
cache uses private IRSA-only sessions with SDK credential refresh, ignores shared
credential/config files and configured endpoint URLs, and rejects static credentials
and endpoint override environment variables. A new RDS token is generated for each
connection; stale-token/password fallback is forbidden. Signer failures are sanitized.
CA/hostname/region/port/principal and connect-argument overrides are checked before
signing. Production readiness keeps its existing bounded sanitized failure response.

AWS SDK imports are lazy, so standalone password-mode DBA tooling does not acquire
a new SDK dependency. The explicit password profile remains compatible with existing non-IAM verification
and the future cost-optimized preview. It is not a fallback from a failed IAM login.
Do not grant rds_iam to a password-profile principal: IAM takes precedence on RDS.
IAM support here targets direct regional PostgreSQL instance endpoints on 5432;
custom aliases, nonstandard ports, Aurora/proxy identity mapping, China partitions,
EKS Pod Identity credentials and arbitrary credential chains are not supported.

DBA-only 006_rds_iam.sql grants only the authentication role, with ADMIN, INHERIT and
SET all false, and clears password credentials. Principal audits allow only that
exact non-delegable membership and still reject every other membership/unsafe role
attribute/DDL ownership or unauthorized object privilege. Existing table/sequence/
column ACL guards and privilege restrictions remain unchanged. This uses PostgreSQL
16 membership options; it is not compatible with older PostgreSQL schemas. Actual
RDS authentication with these membership settings has NOT been executed, and must
pass before rollout; membership/ACL syntax checks are not RDS IAM proof.

Official references: [RDS IAM tokens](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.html),
[exact resource scope](https://docs.aws.amazon.com/service-authorization/latest/reference/list_rds-db.html),
[required DB membership](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/UsingWithRDS.IAMDBAuth.DBAccounts.html),
[PostgreSQL membership options](https://www.postgresql.org/docs/16/sql-createrole.html).

## Workload identities, networking and isolated inference

Fresh IRSA roles trust exactly one EKS provider, sts.amazonaws.com audience and
workload service-account subject, using equality rather than wildcard matching.
Existing infrastructure/FinOps/drift roles with other AWS duties can receive only
the scoped DB policy through database_existing_role_names. Their actual trust policy
is read and must satisfy the same exact restriction; no trust rewrite or replacement
of their existing operational policies occurs. Fresh roles are DB-only: blindly
replacing an existing operational role with one would break its other duties.
Role/account bindings still need actual target read-back and separate policy review.

RDS ingress changes from every private-subnet address to the EKS node/cluster SG.
This is a network reduction, not per-Pod identity: all workloads on those nodes still
need enforced NetworkPolicy, IAM scope and database ACLs. Node CNI permissions are
retained to avoid breaking bootstrap; moving them to CNI IRSA requires a separately
verified adoption sequence. IMDSv2/hop-limit 1 remains; application metadata fallback
is disabled. Host-network/platform-admin compromise remains a separate risk.

IAM migration Jobs now get the dedicated migrator SA/role, regional STS config,
CA mount and restricted STS HTTPS egress. Runtime IAM workloads get the same regional
identity configuration. AWS HTTPS egress in IAM mode must be exact private endpoint
ENI host routes, not public IPs, broad subnets or metadata addresses. Default-deny,
DNS and database 5432 restrictions remain. Endpoint SG replies are stateful; no
initiated endpoint egress is allowed. A Secrets Manager interface endpoint is added
ONLY if the disabled-provider isolated worker is explicitly enabled; no new NAT,
proxy, cluster or database is added by these changes. STS is required for IRSA;
RDS token signing is local and uses direct database traffic, not an RDS API endpoint.

The renderer now consumes the signed release selection's inference_image with an
immutable digest and explicit enabled/binding inputs. It emits the isolated worker,
SA, NetworkPolicy and SecretProviderClasses after validating exact same-account/
region auth/TLS secret ARNs, distinct secrets, ledger hostname/database, CA ConfigMap
and separate role. No placeholders or tag-only image is accepted. IAM is required;
external provider must be disabled. The operational AIOps image receives only the
request-auth secret and public inference CA, never worker TLS key or provider API
secret. Its UID/GID/group match the glibc image (10001) in this overlay. The worker
receives no corpus, model, business DSN, migration role, operational API or Kubernetes
execution authority. Its IAM permissions are only its exact DB login plus two CSI
secrets; optional CMK decrypt is exact-key, regional ViaService and exact SecretARN.
No Gemini API-secret permission, value or ARN is introduced.

The old optional AIOps patch incorrectly selected Gemini, concept-v1 and UID 1000;
it now stays provider-disabled and preserves immutable semantic startup selection.
Inference client TLS uses its dedicated CA context with hostname checks and no
redirects, rather than overwriting the monitoring SSL_CERT_FILE trust. Public HTTPS,
health endpoints, monitoring trust and aggregate-only disclosure remain intact.

Reference-level bindings are NOT validation of real secret contents/certificates.
Actual secret version ownership, CA bytes/fingerprint, SAN, expiry, CSI group-readable
0440 mounts and IAM delivery must be checked on the approved target. Enable/review
CSI rotation separately; request keys are read per request, but Uvicorn certificates
and Go CA pools need controlled rollout on renewal. Passwords supplied through env
also require controlled rollout on rotation. No automatic restart/deployment approval
or provider activation was added. ConfigMap/secret administrators remain trusted.

Existing private endpoints cover STS/EC2/CloudWatch, plus conditional Secrets Manager;
they do not prove public billing/IAM/registry/Google connectivity. IAM mode's private
host-route policy intentionally cannot make Cost Explorer/Budgets/global IAM/public
GHCR reachable. Those features remain blocked pending an explicitly reviewed existing
network route or endpoint design; no broad 443 exception or new paid proxy was added.
Kubelet/controllers, registry pulls, logs, S3/ECR, EFS and operator private access have
separate endpoint/NAT/SG requirements. Regional availability and actual ENI addresses
must be verified before rendering; failovers/replacements require revalidation.

Official references: [private-cluster endpoints](https://docs.aws.amazon.com/eks/latest/userguide/private-clusters.html),
[CSI secrets](https://docs.aws.amazon.com/eks/latest/userguide/manage-secrets.html),
[rotation behavior](https://docs.aws.amazon.com/secretsmanager/latest/userguide/eks-choose-ascp-or-agent.html).

## Kubernetes 1.35+, strict CNI and profile separation

Terraform rejects Kubernetes below 1.35. Production requires explicit strict-CNI
management; the CNI version must be an exact separately reviewed >=1.21 eksbuild.
No actual build was selected: the enterprise example is deliberately BLOCKED on its
empty version input. A source test's version is only a synthetic format fixture.
Managed add-on configuration enables NetworkPolicy and strict startup enforcement,
with NONE conflict handling to prevent silent takeover/overwrite. Import/adoption,
CoreDNS/controller policies and add-on compatibility must be reviewed first.

Tenant 8080->8080, operational service/container ports and inference 8443->8443 stay
matched. Existing tenant admission/network/quota and live acceptance logic is
unchanged. Terraform configuration is NOT actual admission/network enforcement.
EKS EC2 Linux, correct kernel/primary interface, single address family, policy-agent
health and actual no-connectivity negative tests remain required. Strict mode does
not cover host-network pods, and can break DNS if prerequisites are not installed.

Enterprise security examples are separate from the unchanged future preview profile.
IAM/inference/CNI flags default inactive; production guards fail closed until reviewed
inputs are supplied. Keep distinct backend keys/accounts/naming for enterprise and
preview. enterprise.backend.hcl.example is a review-only override, NOT authority to
initialize/migrate state; never point production tfvars at the existing dev key.
No HA sizing, extra paid endpoints beyond required optional secret delivery, alternate
CNI or new infrastructure service was silently introduced. Existing single-AZ endpoint
and database availability limitations still need a separately costed decision.

Official references: [CNI version/port constraints](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy.html),
[strict startup behavior](https://docs.aws.amazon.com/eks/latest/userguide/cni-network-policy-configure.html).

## State, encryption and destructive operations

State retains S3 encryption, versioning, public-access blocking, TLS policy, access
logging, lockfile locking and the existing separation between state-object rights
and lock deletion. Added prevent_destroy to the state bucket. Existing version
retention is 30 days; this is not an independent backup or tested recovery strategy.
Protected backend names/ownership, restore drill, lock contention and recovery still
need target evidence. Terraform lifecycle protection cannot defeat an administrator
who removes source controls or independently deletes resources.

Production RDS now requires deletion protection and a final snapshot, with an explicit
unique reviewed snapshot identifier. No automatic timestamp/replacement or DB teardown
was performed. RDS/EKS KMS deletion windows increase to 30 days; storage encryption and
key rotation remain. Existing nonproduction deletion controls remain separately
configurable, not production defaults. No managed master secret is reused by apps.

A review-only, no-download IaC scan removed existing inline Trivy annotations ONLY
in a temporary snapshot and omitted the remote VPC module block to prevent acquisition.
Module outputs are unresolved there; this is not a full initialized-module scan.
It still reports AWS-0132 HIGH (state SSE-S3 rather than CMK) and AWS-0054 CRITICAL
(the existing internal ALB HTTP hop). Both predate this batch. Source annotations were
neither added nor extended. SSE-S3 is encrypted, but does not meet that scanner's CMK
policy; private ALB HTTP is still plaintext despite public TLS and narrow SGs. No
false-positive or waiver claim is made. Exact CMK/operator policy and internal-hop
certificate/transport decisions remain unresolved production blockers; this batch
does not invent ARNs, provision paid keys or silently approve those tradeoffs.

## Executed verification and limits

- Cached Terraform validation: dev and bootstrap valid. Security tests and existing
  bootstrap trust/state tests run with mocked AWS only, no backend initialization.
  Mock execution is not real infrastructure provisioning. Final counts are recorded
  below with the exact file manifest.
- Go tests: all packages passed for project, infrastructure and deployment services;
  shared identity suite passed, including independent botocore signature vector,
  credential refresh/rotation, stale-failure rejection and unsafe identity/TLS cases.
- AIOps offline full suite passed; FinOps full suite passed with bounded 45s wrappers
  that remove DB credentials and deny outbound sockets. An initial harness set AWS
  config-file environment variables, correctly tripping the inference credential
  boundary; corrected only the harness, not production isolation. Integration skips
  remain real limitations, not PASS evidence.
- Source/render/approval/tenant regressions passed. Strict pinned schemas passed for
  61 preseeded IAM/inference objects, including CSI resources. The cached bundle lacks
  external-secrets.io/v1 SecretStore/ExternalSecret schemas: no claim of validation for
  that alternative profile; no acquisition hash or schema bundle was changed.
- Rendered platform Trivy config scan had zero High/Critical findings; unsuppressed
  tenant scan retains KSV-0056 HIGH. The two pre-existing IaC findings above remain.
  These are configuration scans, not native image vulnerability scans.

Not executed: actual STS/RDS login, >15-minute pool reconnects, real CA/SAN/expiry
rejections, CSI secret rotation, PostgreSQL role-membership/ACL execution, live CNI/
admission/RBAC/egress, backups/restores, cluster upgrades/adoption, image builds/scans,
publication or production deployment. Existing mandatory PostgreSQL/semantic hosted
gates, independent execution denial, immutable release contract and unapproved model
contract are unchanged. KSV-0056 remains explicitly High/open.

## Required acceptance before production GO

Bind approved account/region/DB resource ID, existing role trust/policies and exact
RDS DNS/CA. Stage reviewed DBA migrations/grants before IAM activation; coordinate
rds_iam membership, no-password DSNs and workload mode so no password/IAM mixture or
unreviewed fallback is used. Prove each runtime, migration and worker principal's
allowed operations and negative table/sequence/column/cross-project grants.

On an independently approved existing isolated target, prove fresh connections
before/after token and IRSA credential expiry/rotation; wrong role/user/region/CA/SAN,
revoked access and unavailable STS must deny. Verify TLS/CSI reload and actual secret
scope, then real strict-CNI/admission/network/port matching and generic-error-resistant
live acceptance. Keep external inference disabled throughout these checks. Complete
state/DB restore and existing release/semantic/PostgreSQL gates with independent
approval. Resolve open High/Critical governance/transport/key blockers without
weakening scanners. No production GO or live-test authorization is conveyed here.

## Final recorded results

- Terraform dev validation and bootstrap validation: PASS with cached provider schemas.
- Terraform security suite: 11 passed (10 mocked plans and one fully mocked execution).
  Existing bootstrap trust/state suite: 8 passed. No real cloud operation or backend init.
- Source/render/security regression set: 225 passed.
- Full AIOps: 344 passed, 10 skipped. Full FinOps: 255 passed, 1 skipped; both bounded
  to 45 seconds with outbound sockets denied. Skips include real PostgreSQL and
  pretrained integration inputs, not silently counted as successful execution.
- All Go packages in project/infrastructure/deployment services and shared identity:
  PASS using offline module/toolchain caches. SigV4 oracle, timeout and rotation tests pass.
- Current-source strict pinned Kubernetes schemas: 61 preseeded IAM/inference objects
  passed. SecretProviderClasses are staged at wave -10 before workloads. External
  Secrets v1 schemas are missing from the cache, so that profile remains unvalidated.
- Rendered platform config scan: no High/Critical. Unsuppressed tenant scan: exit 1,
  KSV-0056 HIGH. Review-only unsuppressed IaC snapshot: exit 1, AWS-0132 HIGH and
  AWS-0054 CRITICAL. Remote VPC module was intentionally not scanned/acquired.

Auth SDK refresh uses bounded connect/read timeouts and one attempt, in addition to
DB connection bounds; no unbounded credential lookup or network retry was introduced.
The plain standby worker policy/template also omit provider API-secret access;
DescribeSecret is limited to the same exact two CSI secrets to support delivery/rotation.
The generated image digest, identity/TLS/secret references and ledger bindings still
require independently reviewed real inputs and live validation before use.

## Exact Batch 11.6 changed files (42)

- `deploy/kubernetes/enterprise-security-inputs.example.json`
- `deploy/kubernetes/inference/README.md`
- `deploy/kubernetes/inference/aiops-patch.yaml`
- `deploy/kubernetes/inference/workload.yaml`
- `deploy/postgres/001_principals.sql`
- `deploy/postgres/003_inference_grants.sql`
- `deploy/postgres/006_rds_iam.sql`
- `deploy/postgres/README.md`
- `deploy/security/inference/iam-policy.json`
- `docs/BATCH_11_6_INFRASTRUCTURE_SECURITY.md`
- `infrastructure/terraform/bootstrap/s3.tf`
- `infrastructure/terraform/environments/dev/eks.tf`
- `infrastructure/terraform/environments/dev/enterprise-security.tfvars.example`
- `infrastructure/terraform/environments/dev/enterprise.backend.hcl.example`
- `infrastructure/terraform/environments/dev/private_endpoints.tf`
- `infrastructure/terraform/environments/dev/rds.tf`
- `infrastructure/terraform/environments/dev/security.tftest.hcl`
- `infrastructure/terraform/environments/dev/tenant_network.tf`
- `infrastructure/terraform/environments/dev/variables.tf`
- `infrastructure/terraform/environments/dev/workload_database.tf`
- `scripts/import-ai-budget.py`
- `scripts/render-kubernetes.py`
- `services/aiops-service/Dockerfile.inference`
- `services/aiops-service/app/database.py`
- `services/aiops-service/app/inference_client.py`
- `services/aiops-service/app/main.py`
- `services/aiops-service/app/postgres_ledger.py`
- `services/aiops-service/app/rds_auth.py`
- `services/aiops-service/app/test_inference_tls.py`
- `services/aiops-service/app/test_rds_auth.py`
- `services/aiops-service/app/test_secure_integration.py`
- `services/deployment-service/internal/database/database.go`
- `services/finops-service/app/finops_anomaly_audit.py`
- `services/finops-service/app/main.py`
- `services/finops-service/app/project_costs.py`
- `services/finops-service/app/rds_auth.py`
- `services/finops-service/app/test_rds_auth.py`
- `services/infrastructure-service/internal/database/database.go`
- `services/project-service/internal/database/database.go`
- `services/service-identity/rds.go`
- `services/service-identity/rds_test.go`
- `tests/test_batch_11_6_infrastructure.py`

Final source snapshot Gitleaks: zero findings. One nonfunctional mock SG identifier
initially matched the generic credential heuristic; it was replaced with an explicit
low-entropy synthetic ID, without changing scanner rules or allowlists. Terraform
formatting, Python syntax and git diff --check passed. Index remains untouched.
Acquisition SHA256 remains
`8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`.
All artifacts, caches and test logs remain outside Git; no model/archive/credentials
were added to the source tree. Real target bindings and production GO remain blocked.
