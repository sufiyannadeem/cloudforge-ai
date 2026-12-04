> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.8 — release readiness

**Release readiness: NOT READY. Deployment: NO-GO.** Current Git HEAD remains
f7024b3d8f4f819a2950ec5381d3cb3988f80855 while required source is dirty/untracked.
There is no honest current-source release SHA/run/digest to bind. No commits,
pushes, publishing, workflow dispatch, AWS API calls/mutations or account upgrades
were performed. Local disposable containers/volumes/networks were removed.

## Source review and minimal fixes

`source-inventory.json` hashes every Git-visible tracked/untracked file outside
this batch's generated evidence directory (excluded to avoid recursive hashing).
The snapshot is **not** a Git commit or release attestation. It includes the
previously untracked lease/job implementation, migrations012/013, frontend polling,
Terraform resources, renderers and capacity/security tests. Ignored local .env,
credentials, node_modules, virtualenvs and build output are not candidate source.
Review the status/path list before any later user-authorized source commit.

Reviewed release-sensitive paths include durable queue intake/status, request
body/project/role rechecks, approval consumption, DB leases/fenced writes,
process-group cancellation, frontend public-origin/CSRF and polling behavior,
new migration grants, Free-plan flags, native monitoring TLS and preview strategy.
Targeted checks below support these paths; no claim of a complete penetration
test, current image vulnerability scan or live cloud acceptance is made.

- Applied **gofmt only** to four files rejected by the existing CI formatting gate:
  infrastructure model/resource.go, service/provisioning_service.go,
  terraform/runner_test.go and service/lease_loss_safety_test.go. No runtime logic
  changed. Whole-tree diff whitespace check now passes.
- Strengthened the existing DB harness: schema-isolated lease/job tests run under
  an isolated fixture-only administrator, while production-role tests retain
  restricted credentials. Existing migration SQL is mounted read-only for the
  packaged job test. Explicit PASS names are required; exit0/SKIP is insufficient.
  **No production grant was widened.**
- Added a targeted CI step for the same four integration tests, binding only
  the existing disposable CI database. No workflow was dispatched.
- Added offline candidate freshness checks: exact independent SHA/run/attempt,
  seven expected GHCR names, scanned-artifact bindings, clean main source/content
  binding, and rejection of historical revision/digests, tags/local IDs and missing
  images. This validator never signs, publishes or substitutes for Cosign.

Existing non-preview limitation: infrastructure_jobs retains a resource FK.
Hard-deleting a record with job history is consequently rejected and currently
reported as HTTP400/database error, rather than an explicit audit-retention result.
Preserve the history; do not add cascading deletion to get around it. This needs
an explicit retention/reconciliation decision before general Terraform-enabled
release acceptance. The preview disables Terraform intake/workers, so this is
not permission to enable those operations during the preview.

## Targeted verification

| Area | Result |
|---|---|
| Python release/render/monitoring/Compose suite | 117 passed, including six actual localhost TLS tests after socket-permission retry |
| CI hardening | 23 offline policy tests passed; provider-initialization case excluded from offline retry |
| AIOps | 37 targeted DB/security, remediation authorization and telemetry tests passed |
| FinOps | 6 targeted DB/security and disabled-billing SDK guards passed |
| New release freshness gate | 9 tests passed; historical manifest rejected by CLI before crypto/network calls |
| Go project/infrastructure/deployment | 10 tested config/handler/service/runner/migration packages passed; three native service/migration binaries built by DB harness |
| Isolated PostgreSQL | 25 one-shot migrations, AIOps schema, seven runtime principals, DDL/identity negatives, verified TLS/hostname checks and non-owner HTTP startup passed |
| DB execution proof | Both scheduled-drift checks plus three lease exclusion/heartbeat/expiry tests and durable-job claim/result/no-replay test executed; no skipped success counted |
| Frontend | 13 actual assertions across origin/CSRF, polling, role access, service identity and deployment mode passed; direct TypeScript check and scoped ESLint passed |
| Monitoring/manifests | New safety/native-config/Kubernetes1.35 schema and existing deployment-render assertions passed within the117; real target certs/objects remain unbound |
| Source hygiene | Final offline Trivy secret scan: zero findings in672 Git-visible source files; gofmt and diff whitespace checks pass |
| Terraform/capacity | 37.2.7 validation and model evidence carried forward; no Terraform logic changed or AWS/capacity audits repeated |

Python total: **192 targeted tests passed**. Go/frontend/fixture checks are listed
separately, not inflated into that count. One CI-helper selection attempted Terraform init/provider discovery, which was
blocked by sandbox DNS/socket restrictions. That network-dependent case was
excluded from the offline retry; no lockfile change, plan or AWS call occurred.
Prior unchanged Terraform validation is carried forward. The ordinary repository TestMain can
exit0 when TEST_DATABASE_URL is absent; its initial package result was **not**
counted as DB execution proof. The strengthened harness verifies real execution.
Two intermediate fixture attempts correctly failed: restricted migrator cannot
CREATE SCHEMA, and the packaged job test lacked its relative SQL mount. Final
fixture passes with isolated administrator/mount and cleanup_failures=[].

Frontend validation caveat: initial `node --test` output reported file-level
success without assertion names. Direct file execution established the13 actual
assertions. TypeScript `--showConfig` initially returned empty subprocess output;
direct CLI with NODE_DISABLE_COMPILE_CACHE=1 produced parsed configuration and a
successful noEmit check. **The exact production frontend build did not pass**:
Turbopack fails creating/binding host IPC even with escalation; webpack fallback
also fails parsing TypeScript subprocess --showConfig output. Root cause is not
resolved here. Do not infer the release build works from TypeScript/unit checks.
A clean supported builder must successfully run the exact Docker/default build
before release. No dependency upgrade or build-mode change was made to hide it.
Local attempts loaded ignored .env.local and are not clean-container release proof.

The final DB report is copied as `database-evidence.json`; no passwords, DSNs,
private fixture keys or full logs were copied. Native optional FinOps image checks
were not enabled; FinOps targeted Python/real principal boundary checks passed.
A zero-finding source secret scan is not an image vulnerability/license approval.

## Exact signed-release inputs and immutable mapping

`release-inputs.template.json` fixes repository, workflow, main ref, event,
environment, issuer and seven image names. Approved revision, run/attempt and
approved content digest remain **null**, publication defaults **false**.
`immutable-images.template.json` has all seven images **null** and is deliberately
unconsumable. Never insert historical digests as placeholders to make rendering pass.

The seven run44886817455 images remain **verified historical images, outdated for
this dirty source**, not unpublished images. Registry/signature proof is reused
from37.2.2. No registry or Cosign re-audit was performed. Preserve Docker inspect
image_id as observed: store-dependent IDs may equal a manifest/index digest or a
config digest. Do not require config ID == registry digest or rewrite old signed
predicates. The new positive fixture deliberately permits distinct IDs/digests.

Minimal source review scope is the three changed runtime build contexts
(infrastructure, frontend, FinOps), test-only project changes, shared identities,
DB grants/migrations and deployment/monitoring assets. **The existing release
contract emits seven same-revision artifacts**: use that matrix unchanged for a
new release, not a hand-mixed manifest of historical and fresh images. Every image
has the current Git revision label, exact scanned archive/SBOM hashes and signed
service/repository/revision/workflow/run/attempt predicate. `push:false` in the
build stage is not evidence that the separate publish job or historical run failed.

After separate future authorization only:

1. Review all source/status paths, resolve build/retention limitations as applicable,
   include required untracked files, commit/push approved clean **main** source.
   Re-run relevant checks on that exact SHA in a supported builder; bind independent
   approved SHA/content hash in the policy. This task does none of those Git writes.
2. Separately approve release publication. Existing protected workflow/environment
   must pass its own policy checks; bind exact run_id/run_attempt when known.
   Build/scan all seven images; preserve the exact scanned archives/SBOMs and publish
   without rebuilding. No publish command or workflow dispatch was executed here.
3. Collect actual registry manifest digests and signed provenance; bind all seven
   mapping entries. Run the offline freshness check against independent policy.
4. Use existing `scripts/release-images.py` non-publish verification path with
   explicit trusted `--repository`, `--revision`, `--run-id`, `--run-attempt`,
   `--manifest`, reviewed `--config` and a new `--output`. Its Cosign verify and
   verify-attestation must pass exact issuer/identity/SHA/ref/event/predicate/subject
   with transparency verification. No insecure/log-skipping flags or fixture keys.
   Only that verified output may bind app images and the Postgres migration client.

A structural freshness PASS alone always reports cryptographic verification
required and is not deployment authorization. Controller/monitoring pins have
separate inherited trust/security acceptance; app signatures do not cover them.

## Required bindings and minimal authorization checklist

`required-bindings.json` indexes existing unbound templates and lists required
Secret keys. Supply real metadata through approved private handling; never invent
values or store secret values in source/evidence.

**Owner/offline/clean-builder blockers (not mislabeled live-only):** clean-source
approval/SHA; exact frontend/container build; fresh image scans/signatures and
independently approved run mapping; third-party image acceptance; operator trust,
CIDRs and IAM metadata review; real preseeded credential/CA material and offline
chain/key/SAN/validity verification once supplied; explicit monitoring/teardown
ownership. General Terraform-enabled deletion/history behavior needs a decision.

**Actual AWS/account/target checks:** refresh read-only Free-plan/feature/credit/
tax/quota evidence without upgrade, including permission/capacity for m6a.large;
verify real operator IAM/EKS access/OIDC/controller roles and scoped TGB permissions;
actual state/log storage/locking, private subnets/endpoints/NAT/DNS/SGs/VPC Link,
internal ALB listener/healthy target registration, API Gateway origin/stage/auth/
throttle/routing; actual node allocatable/CNI/IP/two-zone placement and startup/
steady/failure headroom; EFS/EBS mounts/AZ bindings; RDS endpoint/selected CA,
principals/Secret readiness and25 migration receipts; actual monitoring CA-verified
scrapes/datasource/authenticated alerts; end-to-end HTTPS login/CSRF/polling and
lease-aware shutdown/teardown with settled billing. Read-only account checks do not require provisioning; node/controller/data-plane
checks require an actual target. Neither was performed here. Offline schemas cannot prove
these conditions, and no extra acceptance pod is automatically admitted.

Deployment authorization requires **all** of these boxes, with no unknowns:

- [ ] Clean approved source + successful exact build + fresh scanned/signed seven-image mapping; all offline checks recorded for that SHA.
- [ ] Independently verified FREE account, permitted services/features/instance type, current quotas/credits/tax coverage and reviewed operator/controller IAM/access.
- [ ] Bind actual private network/ALB/VPC Link/API origin, secrets, RDS CA, storage and monitoring TLS; no nulls, wildcard trust/CIDRs, stale images or public ALB.
- [ ] Explicitly authorize the initial AWS deployment separately; then require live node/controller/storage/network/security/capacity acceptance before admitting apps. Unknown/failure stops progression.
- [ ] Keep **2 fixed m6a.large**, all six apps fixed2/no surge, one EFS controller; no ESO/MSK/Kafka/AI/drift/Rollouts/application AWS roles or Terraform execution. Run ordered migrations with apps stopped, verify receipts, start services one at a time, stop on failed readiness.
- [ ] Named operator owns billing/monitoring/teardown: maximum5days, **$105 cap/$29 reserve**, stop at projected accrued spend85 or remaining credits49.89, preserve cleanup8+lag12; no unattended scale-out or unbounded usage. Separately approve any later service exposure/continuation only after live checks pass.

Inherited m6a envelope remains **$97.03**, captured credits remaining **$37.85**
before unknown tax/coverage/usage. Five days is a ceiling; stop controls can end
it earlier. No AWS-enforced hard cap or node-loss recovery guarantee is claimed.

## Exact batch changes

Existing: `.github/workflows/ci.yml` (targeted lease/job test step),
`scripts/test-database-boundaries.py`; formatting only in
`services/infrastructure-service/internal/model/resource.go`,
`services/infrastructure-service/internal/service/provisioning_service.go`,
`services/infrastructure-service/internal/terraform/runner_test.go`,
`services/infrastructure-service/internal/service/lease_loss_safety_test.go`.
New: `scripts/check-release-readiness.py`, `tests/test_release_readiness.py` and
this directory's README, source-inventory.json, release-inputs.template.json,
immutable-images.template.json, required-bindings.json, database-evidence.json,
validation.json. Existing batch37.2.7 preview configuration/evidence is unchanged.
