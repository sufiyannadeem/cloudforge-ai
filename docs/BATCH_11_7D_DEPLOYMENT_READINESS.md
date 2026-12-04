> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.7D — frozen readiness review, mandatory existing Free Plan

2026-11-26. **NO-GO; both enterprise-production and portfolio-demonstration execution remain denied.** Scope and all four capabilities are preserved. CloudForge stays HTTP API v2; Argo stays disabled Regional REST STREAM; both HTTPS domains, GoDaddy/ACM, shared internal ALB/VPC Link V2, ASG registration, private EKS/RDS, strict CNI and no Ingress Controller remain. No sizing source was activated. No AWS account API, provisioning, DNS write, artifact acquisition/publication, plan upgrade, provider activation, commit, push or dispatch occurred. Only bounded public documentation/release metadata and the official public pricing UI were read. No executable, image layer, chart archive or CRD was downloaded.


Historical account evidence in `deploy/BATCH37_2_2_INTEGRATION_AUDIT.md` records FREE/ACTIVE, **$134.88983** remaining credits, expiry2027-03-27 and an8-vCPU eu-west-1 Standard quota. It is not fresh verification and was not re-queried. It conflicts with the requested $194.68 baseline: if still accurate, the protected-$50 spending ceiling would be **$84.88983**, not $144.68, and the3-worker combined estimate$115.58 fails. Preserve the requested budget as a maximum planning scenario, never as an asserted current balance. Existing usage also reduces quota headroom;3 workers plus one2-vCPU tenant already consume8 vCPUs before independently hosted witness or other instances. No quota increase or funding top-up is authorized.

## Current result and the source corrections

- The existing renderer now has an opt-in workload-mTLS hook **after** frontend transport, portfolio egress and inference shaping. It requires the exact existing monitoring namespace and separately enrolled monitoring leaf. It runs once, preserving existing signed application identity/authorization and strict CNI.
- Monitoring bindings now supply a deployment-service HTTPS8443 scrape, exact server-name verification, client certificate/key/CA mounts and the existing evidence bearer-token file. Server SAN authorization and the exact monitoring→deployment CNI edge are generated together. The helper produces the existing Prometheus Deployment patch/scrape config; the operator must merge it into the actual monitoring release and validate labels, mounts, token, certificate and live scrape. No new monitoring service or issuer was introduced.
- All create-update Terraform application execution, regardless of APP_ENV, now checks a fresh, RSA-authenticated **eligibility-only** receipt bound to the exact saved-plan hash, account and region before invoking `terraform apply`. Unknown/missing/stale signatures, Paid plan, inadequate credit/reserve or incomplete check inventory deny. The protected renderer can mount the receipt and pinned authority reference. A receipt is not deployment approval: existing saved-plan, scope and independent authorization controls remain separate; the approval service still denies execution. Existing independently approved destroy-plan controls remain intact so low credits do not create a cleanup deadlock.
- `free-plan-eligibility.py` adds an offline account/feature/credit/quota/resource-scope assessment with no AWS/TF invocation and `execution_allowed=false` even when its structural checks pass. Unknown resource types, m6a shapes, paid/expired/unverified accounts, unbound feature scopes, unresolved critical fields, cash exposure and upgrade triggers reject. The required hosted-gate inventory additionally includes Free Plan eligibility.
- The older `free-plan-preflight.py` is preserved **byte-identical** to the pre-batch snapshot (`4a7faa5dbf002e62fee12bc9d1853400a06e1a32b841adbcffe811392ae5302a`). An initial filename collision was caught by broad regressions and corrected; no historical preview audit/cost functions or tests were removed. Its older historical budgets are not the current four-day policy.

The existing proxy, native mTLS generation rotation, approval/witness CAS, OCI digest restore/keyless verification and disabled Argo REST source are retained. Their actual endpoints, secrets, enrollment, trusted publisher invocation, successful hosted attestation production and real recovery/protocol acceptance remain unbound. [Consolidation inputs](../deploy/readiness/schemas/deploy--readiness--consolidation-inputs.REVIEW-ONLY.json.schema.json) (historical input `../deploy/readiness/consolidation-inputs.REVIEW-ONLY.json`; instance retained privately) distinguish these external references from source defects. Argo's exact chart/native Redis/repo TLS render and the trusted publisher/gate-producer adapters still need completion against acquired inputs; they are not declared operational. ALB does not validate backend target certificates.

## Free Plan eligibility: documentation is not account authorization

[The full eligibility matrix](FREE_PLAN_ELIGIBILITY_MATRIX.md) ([machine version](reconciliation/artifact-catalog.json) (historical input `../deploy/readiness/free-plan-eligibility-matrix.json`; instance retained privately)) covers each requested service, selected feature, account/credit/quota status and required evidence. [The resource policy](../deploy/portfolio/free-plan-policy.REVIEW-ONLY.json) inventories individual Terraform resource types, including module networking/storage and upgrade-risk resources; unlisted additions reject.

Official [plan documentation](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/free-tier-plans.html) says Free accounts do not incur charges while they remain on that plan, close after six months or exhausted credits, and can automatically become Paid through specified account changes. It does **not** establish that this particular account remains FREE/ACTIVE for the deployment window. Joining Organizations/Control Tower, restricted purchases, paid Marketplace and other automatic-upgrade triggers are forbidden, not proposed solutions. No Free Plan→Paid upgrade or quota change is authorized.

The [current supported-services catalog](https://docs.aws.amazon.com/accounts/latest/reference/supported-services-sign-up-new.html) includes EKS, RDS, API Gateway, VPC/ELB, EFS/EBS/S3, ACM/KMS, STS/IAM, CloudWatch, ECR/PrivateLink and Cost Explorer for its **new sign-up/project experience**. Its context and per-feature exclusions matter; it is not proof of write permission, service-credit coverage or private-network feature eligibility in this existing account. In particular, a successful Describe, orderable RDS shape, a price, or an IAM Allow is not account-plan entitlement. Exact private EKS/AMI/add-on/RDS settings, REST STREAM/V2 link, internal ALB/NAT, encryption/retention and supplemental features remain **UNVERIFIED**. No blanket claim that EKS is unavailable or that all catalog-listed features are eligible is made.

[EC2's Free Tier page](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html) names m7i-flex.large/c7i-flex.large and selected micro/small types, plus selected EBS types/AMIs. m6a.xlarge/2xlarge are not accepted by this review's eligible-shape policy. A fresh m6a quote is retained only to evaluate the earlier proposal; it does not authorize using it. Current Terraform's single m6a.xlarge portfolio bounds therefore remain an explicit **source/profile mismatch**, not something to apply on this account.

Account-specific facts cannot be verified under the no-AWS-API instruction. [Prepared read-only commands](reconciliation/artifact-catalog.json) (historical input `../deploy/readiness/ACCOUNT_VERIFICATION_COMMANDS.REVIEW-ONLY.md`; instance retained privately) start with `GetAccountPlanState`, then type/AMI/AZ, actual quota/usage and feature evidence; none was executed. Capture expiration beyond four deployment days plus cleanup margin, exact remaining credits, invoice/tax/credit coverage and effective permissions. Do not infer remaining credits from a net-zero Cost Explorer chart or activate a paid service to test eligibility. [The plan-state API reference](https://docs.aws.amazon.com/aws-cost-management/latest/APIReference/API_freetier_GetAccountPlanState.html) identifies the actual account plan/expiry/credit fields to collect later.

The complete architecture is **not proven eligible**. If any required feature is unavailable without an upgrade, no full-capability deployment alternative is established under the frozen requirements. Keep NO-GO; do not remove API Gateway, ALB, private/TLS/CNI controls or capabilities to claim success. The permissible alternatives are the eligible worker candidates below **only if** the same required architecture and account entitlements are proven, or continued local/hosted verification with no AWS deployment. A Paid plan is not offered as an alternative.

## Four-day costs and security-inclusive capacity

Credits remain **$194.68**, reserve **$50**, maximum allowance **$144.68**. The target is four days. [Itemized estimates](../deploy/portfolio/planning-estimate.json) and [2–4 worker comparisons](../deploy/portfolio/free-plan-comparison.json) are review artifacts, not billing or account eligibility receipts.

The official [EC2 on-demand widget](https://c0.b0.p.awsstatic.com/#/ec2/on-demand-plan), linked from [AWS pricing](https://aws.amazon.com/ec2/pricing/on-demand/), was read with AWS Region / EU (Ireland) / Linux selected: m7i-flex.large **$0.10673/hour**, c7i-flex.large **$0.09097/hour**, m6a.2xlarge **$0.3852/hour**, t3.small **$0.0228/hour**. [Evidence selectors/rates](reconciliation/artifact-catalog.json) (historical input `../deploy/readiness/official-ec2-price-evidence.json`; instance retained privately) record that read. Other regional service rates remain carried conservative planning inputs; this is not a fresh all-service quote or credit attestation.

Per m7i-flex.large: nominal2 vCPU/8GiB, modeled1930m CPU and7518Mi memory after reservation/eviction; secondary-IP29 maxPods and conservative27 pod-IP slots. c7i-flex.large has the same modeled CPU/pod limits and3422Mi memory. These follow the [EKS node-sizing considerations](https://docs.aws.amazon.com/eks/latest/userguide/choosing-instance-type.html) and [official CNI table](https://github.com/aws/amazon-vpc-cni-k8s/blob/master/misc/eni-max-pods.txt), not an observed cluster. Each additional node repeats all four node DaemonSets:290m/704Mi/four pods; a further470m/1216Mi/three-pod safety reserve restores second CoreDNS/CSI controller replicas. Six TLS sidecars, proxy, approval service, issuer/renewal reserve, full Argo reserve, tenant peak, real drift and serialized migration/rollout are included. Witness CPU/storage belongs to independently administered hosting, not the controller workers.

| Candidate | Aggregate rollout/migration | Worker vCPU + tenant | Nominal allocatable CPU | Steady CPU demand |
|---|---|---:|---:|---:|
| 2×m7i-flex.large | Fails | 4+2 | 3860m | 4620m |
| 3×m7i-flex.large | Fits model only | 6+2 | 5790m | 4910m |
| 4×m7i-flex.large | Fits model only | 8+2 | 7720m | 5200m |
| 2–3×c7i-flex.large | Fails CPU and/or memory | 4–6+2 | 3860–5790m | 4620–4910m |
| 4×c7i-flex.large | Fits aggregate model only | 8+2 | 7720m | 5200m |

Three m7i workers model22554Mi/87pods/81IP slots; steady11272Mi/45pods, rollout5160m/11848Mi/46pods, migration5110m/11784Mi/46pods. Per-node/AZ/volume bin packing and live allocatable/ENI/subnet warm-address headroom remain unverified. [M7i-flex specifications](https://aws.amazon.com/ec2/instance-types/m7i/) provide a40% CPU baseline, not guaranteed sustained use of every nominal vCPU. None of these worker counts fits the modeled request demand at that guaranteed floor; stress/performance acceptance is mandatory. No additional Unlimited-credit bill is invented for flex workers; RDS surplus stress remains included. ARM micro/small alternatives need different multi-arch acquisition and are not silently substituted for the existing amd64 contracts.

The preserved node update strategy is MINIMAL/max_unavailable1, not default multi-AZ surge. [AWS documents](https://docs.aws.amazon.com/eks/latest/userguide/managed-node-update-behavior.html) that minimal updates terminate before replacement; maintenance/drain interruptions and PDB/volume/registration recovery must be tested. Do not claim spare-node/HA capacity. Worker+tenant vCPU quotas are8 for three nodes and10 for four, before any same-account witness or other usage; independent witness compute is another2 vCPU in its hosting account. No quota increase/upgrade is assumed.

| Four-day USD | Expected incl.$10 contingency/$6 cleanup | Combined RDS stress +18% tax | Allowance remaining |
|---|---:|---:|---:|
| 2×m7i-flex.large | 73.08 | 103.22 | 41.46 |
| 3×m7i-flex.large | 83.55 | 115.58 | 29.10 |
| 4×m7i-flex.large | 94.03 | 127.95 | 16.73 |
| 4×c7i-flex.large | 87.98 | 120.81 | 23.87 |

For three m7i workers the estimate explicitly includes separate t3.small witness compute, witness root20GiB plus ledger5GiB, controller ledger5GiB, witness IPv4/logs/transfer, a$5 unresolved identity/issuer cash-exposure reserve,7GB image/evidence/Argo/runtime storage, extra worker roots, all existing logs/LCUs/NAT/transfer/CE requests, cleanup and contingency. Public integrated ACM certificates add no certificate fee; exported/private-CA products are not selected. Independent hosting is not assumed co-located or financed by this account. The$5 reserve is not a paid identity product selection or a statement that credits cover it.

**Zero cash exposure and full credit eligibility are unverified.** Credits are not transferable to an independently owned account, and external GoDaddy/IdP/issuer/GHCR costs cannot be assumed covered. The table conservatively subtracts the whole modeled exposure from the allowance; it is not a credit-coverage proof. To meet the user's condition, genuine evidence must establish zero user cash obligation and eligible funding for every component. Otherwise NO-GO even when arithmetic is below$144.68. Tax18% is sensitivity on the entire RDS-stressed usage+contingency+cleanup; actual applicable tax, remaining credits, unposted usage and teardown retention remain unverified. No zero-out-of-pocket or readiness claim is made.

## Exact supplemental inventory and next acquisition actions

[The supplemental inventory](reconciliation/artifact-catalog.json) (historical input `../deploy/readiness/supplemental-acquisition-inventory.json`; instance retained privately) records versions, official source URLs, known SHA256s, sizes, licenses, trust method and individual pending fields. The current review candidate is chart10.20.0/appv3.6.3 at commit4591fe4aea0add2236597b315dd86c67b1fb297c. Publisher metadata gives chart251,937 bytes/SHA256 `1b0a923d9deba35ea51058434c12c102ea03d6b24e6d496bf44f559b0da01dda`, plus a2094-byte provenance file. This is metadata verification, not an acquired, approved or verified-signature installation.

The three chart CRD template byte counts and Git blob IDs are recorded; their SHA256 and rendered strict-schema hashes must be obtained in approved hosted acquisition. Git SHA1 is not substituted for SHA256. Argo v3.6.3 image and Redis8.6.4-alpine image manifest digests/layer sizes/signature evidence are explicitly pending; no digest is fabricated. Redis8 uses alternative RSALv2/SSPLv1/AGPLv3 licensing and needs an actual license decision. Disabled Dex/ApplicationSet/notifications/HA/exporter images are not silently acquired or activated; inspect all actual init/sidecar images in the exact render. Do not run `helm dependency update`.

Promtool3.5.0 reuses the existing121,127,234-byte Prometheus archive and approved SHA256; kubeconform0.6.7 reuses its6,264,184-byte archive/hash. Original Kubernetes1.35/Rollouts1.10.2/CSI1.6.2 source locks and deterministic bundle-manifest hash remain unchanged. Extracted binary hashes/sizes and missing schema source sizes are pending actual hosted acquisition. Current cache lacks promtool/kubeconform/the approved strict bundle. Use existing `scripts/ci/acquire-integration-inputs.py`/protected verification acquisition machinery after input approval; do not substitute permissive schemas or network fallbacks.

The supplemental security-runtime image has no valid version/digest/size until the frozen dirty source is reviewed and assigned an approved commit, then built/scanned/signed. Its compatible cosign/OpenSSL/trust material must be included and verified before approval mode is usable; the present Dockerfile is not claimed to contain a working approval toolchain. This missing build input is a concrete hosted/source integration blocker, not a reason to download arbitrary host binaries into Alpine or expand the existing nine-image approval implicitly. Actual archive/image/CRD/tool downloads remain unapproved and were not performed.

## Historical findings and solo governance

Six historical Gitleaks records remain visible and mandatory history scanning still exits1. Three are test signing/token fixtures, one a session-secret placeholder, two idempotency identifiers according to the prior metadata-only review. Those categories are not evidence that a deployed secret was never reused. Required resolution: independently establish actual use/non-use from protected deployment/configuration records; rotate the precise reused material/invalidate sessions if necessary; retain signed redacted disposition and the unchanged raw report. Rotation can fix actual risk without erasing history. Under the current no-rewrite/no-suppression/unchanged-zero-finding-gate constraints, classification alone cannot make the history scan pass. **Retain NO-GO rather than relabel a failed CI run.** No finding is waived or silently declared false positive.

KSV-0056 High and KSV-0048 Medium flag necessary current Service/workload mutations. The inactive exact-name/pre-registration candidate narrows authority but retains scanner findings because required PATCH still matches. Concrete choices are transactional independent pre-registration plus executor/recovery/watch migration, or a separately proven lifecycle design. Neither is a drop-in source change under the freeze; moving the same broad rights to a new broker merely moves the finding and is not justified. Existing admission/ownership/selector isolation mitigations and lifecycle tests remain. Independent adversarial proof and a genuine human risk/architecture decision are required; no active exception, resource/verb removal that breaks rollout, or CI threshold change was made.

[The governance proposal](reconciliation/artifact-catalog.json) (historical input `../deploy/readiness/governance.REVIEW-ONLY.json`; instance retained privately) separates enterprise production from an isolated four-day portfolio demonstration. Production requires actual independent enrollment and exact immutable successful evidence. The demonstration proposal has one disposable project, synthetic data/no customer credentials, bounded resources/traffic, the same private/HTTPS/CNI controls, no external AI, genuine independent evidence, expiry/revocation and pre-approved teardown. Owner consent is not independent approval. Self-signing or a synthetic reviewer cannot authorize either path. Both remain `execution_enabled=false`; there is no failed-CI bypass. A solo developer without an actual independent authority can continue local verification, not claim an approved AWS demonstration.

## One ordered checklist, with explicit ownership

The authoritative sequence is [deployment-readiness-checklist.json](../deploy/readiness/deployment-readiness-checklist.json). It classifies each item as source correction, hosted acquisition/verification, user action, independent approval or live AWS acceptance:

1. Approved read-only account verification: Free/ACTIVE, exact eligible features/AMI/quotas/credits/expiry and no upgrade triggers.
2. Independent witness/identity/issuer ownership and zero-user-cash funding proof.
3. Genuine historical/KSV disposition and acknowledgment that unchanged failed CI currently prevents GO.
4. Review eligible sizing source and monitoring integration using conservative offline models; no resize yet.
5. Approve and quarantine exact supplemental acquisitions; preserve failed outcomes and raw evidence.
6. Complete exact-chart/strict-schema/non-executing protocol and protected publisher/gate-producer wiring.
7. Enroll the real independent root-of-trust/reviewer/witness; bootstrap may not approve itself.
8. Read-only state/CMK recovery/connectivity/endpoint inventory; bind saved create/update and separately approved teardown plans.
9. Independently review a prospective bounded bootstrap-test scope with mandatory CI retained. This is not activated by the proposal or an enterprise/portfolio GO.
10. Only after a separate explicit authorization and successful prerequisite gates: live AWS CMK restore, restricted node/proxy pulls, CNI, TLS/monitoring rotation, Argo streaming/SSO, PG/semantic/lifecycle and OCI/witness recovery acceptance.
11. Full execution readiness additionally requires those live receipts; bounded operation and independently approved teardown follow, never an automatic Paid upgrade.

This removes logical cycles: the undeployed controller does not approve its own trust root; new ARNs use reviewed resource references before creation and actual-ID receipts afterward; live proof follows a separately approved test fixture rather than being claimed before that fixture exists. It **does not** authorize bootstrap against failed CI. Current history/KSV, actual Free Plan eligibility/funding, acquisition/schema/tooling, CMK recovery, private connectivity, monitoring/Argo integration and real independent approval remain blockers. If those constraints cannot be jointly satisfied, the finite outcome is NO-GO, not another permissive workflow.

## Cached verification and raw findings

The final broad Python regression run returned **489 passed, 2 skipped, 1 failed**. The failure is the unchanged mandatory full-history Gitleaks gate. Focused security regressions returned **121 passed, 1 skipped**; the final eligibility/legacy-preview focused run returned **32 passed**. Infrastructure-service Go tests passed, including signed eligibility receipts, wrong signature/scope/account/expiry/credits and development-environment bypass rejection. Synthetic signed receipts are test fixtures only and convey no deployment authority. An initial filename collision was corrected by restoring the historical preflight byte-for-byte; its assertions remain intact.

Cached native Helm and Kustomize checks passed. Promtool and strict schema verification remain **BLOCKED** by absent approved cached inputs; no replacement schemas or tools were downloaded. Terraform source was not changed in this batch; prior validation evidence is historical, not a new live/account acceptance result.

Unsuppressed cached Terraform scanning returned **3 Medium, 9 Low**, exit1. Rendered scanning returned **4 High, 24 Medium, 200 Low**, exit1. These include the existing tenant KSV-0056 High/KSV-0048 Medium. Three additional High findings are in the deliberately partial monitoring strategic patch: KSV-0001, KSV-0012 and KSV-0014 cannot establish security context without the actual existing Prometheus Deployment. Merge and scan the full protected baseline before acceptance; the partial patch is not a deployable readiness claim. Consolidated manifests also retain KSV-01010/KSV-0125 findings, including unresolved account KMS identity and synthetic fixture registries. No severity is filtered or waived.

Full-history Gitleaks returned **6 findings**, exit1. Redacted raw results remain at `/tmp/117d-history-gitleaks.json`, `/tmp/117d-iac-trivy.json`, `/tmp/117d-rendered-trivy.json`; native results are `/tmp/117d-native.json`. Regression logs are `/tmp/117d-broad-final.log`, `/tmp/117d-security-final.log`, `/tmp/117d-focused-final.log`, and `/tmp/117d-go-infrastructure-final.log`. These local logs are review evidence, not durable OCI publications or hosted gate attestations.

## Exact Batch 11.7D changed files

Compared with the pre-D workspace snapshot (including previously untracked B/C work), the following files changed. All other existing batch changes were preserved. The historical `scripts/free-plan-preflight.py` is unchanged.

- `deploy/RELEASE_CHECKLIST.md`
- `deploy/github/SOLO_MAINTAINER.md`
- `deploy/portfolio/cost-inputs.json`
- `deploy/portfolio/free-plan-comparison.json`
- `deploy/portfolio/free-plan-policy.REVIEW-ONLY.json`
- `deploy/portfolio/planning-estimate.json`
- `deploy/readiness/ACCOUNT_VERIFICATION_COMMANDS.REVIEW-ONLY.md`
- `deploy/readiness/consolidation-inputs.REVIEW-ONLY.json`
- `deploy/readiness/deployment-readiness-checklist.json`
- `deploy/readiness/free-plan-eligibility-matrix.json`
- `deploy/readiness/governance.REVIEW-ONLY.json`
- `deploy/readiness/official-ec2-price-evidence.json`
- `deploy/readiness/supplemental-acquisition-inventory.json`
- `deploy/security/runtime/connectivity.REVIEW-ONLY.json`
- `deploy/security/runtime/enrollment.REVIEW-ONLY.json`
- `docs/BATCH_11_7C_OPERATIONAL_SECURITY.md`
- `docs/BATCH_11_7D_DEPLOYMENT_READINESS.md`
- `docs/BATCH_11_7_PORTFOLIO_PROFILE.md`
- `docs/FREE_PLAN_ELIGIBILITY_MATRIX.md`
- `docs/MANDATORY_AWS_EDGE_ARCHITECTURE.md`
- `scripts/free-plan-eligibility.py`
- `scripts/integrate-workload-tls.py`
- `scripts/portfolio-free-plan-model.py`
- `scripts/portfolio-plan.py`
- `scripts/render-kubernetes.py`
- `services/infrastructure-service/internal/terraform/free_plan.go`
- `services/infrastructure-service/internal/terraform/free_plan_test.go`
- `services/infrastructure-service/internal/terraform/runner.go`
- `services/infrastructure-service/internal/terraform/runner_test.go`
- `services/security-runtime/approval_service.py`
- `tests/test_batch_11_7b_durability.py`
- `tests/test_batch_11_7d_readiness.py`

The final working-source Gitleaks scan also returned **2 findings**, exit1, at the two `trusted_signing_key_fingerprint` fields in the supplemental inventory (lines32/43). The values are a publisher's public OpenPGP fingerprint, not secret signing material. The unmodified redacted raw report is `/tmp/117d-working-gitleaks.json`; independent disposition is still required under the unchanged mandatory scanner gate. No allowlist, encoding trick, threshold change or omission was applied to force a clean result. `git diff --check` passed.
