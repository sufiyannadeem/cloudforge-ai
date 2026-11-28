# Batch 11.4 — pending governance review

## Source corrections and authority boundaries

Technical build/scan produces evidence; publication signs exact scanned immutable
images but confers no deployment authority. The existing `release` publication
job is conservatively tightened to independent review rather than introducing a
new environment or extending the synthetic exception. Required reviewers are now
accepted, missing/empty/malformed reviewer configuration and self-review-enabled
configuration rejected. Administrator bypass must explicitly be false. The helper
rechecks the environment before any image push, and requires revision=GITHUB_SHA.
Existing digest/signature/provenance verification remains mandatory.

Restricted portfolio demonstration is a separate authorization for synthetic data,
fixed cluster/project/source/artifacts, limited time and credentials, no external
inference, production data or production credentials. Production release and
production deployment each require independent approval of their exact purpose;
publication, demo success and self-approval cannot substitute for it.

`release-authorization.py` validates an offline proposed contract only. It binds
purpose, source, artifact-set hash, exact scope hash, run/attempt, requester,
independent approver and a maximum one-hour window, with used/revoked ID rejection.
It is NOT authentication or a durable replay ledger. Its execution entry point
always denies. No deployment/acceptance workflow or credentials are introduced.
Production remains blocked until a trusted controller authenticates actual GitHub
approval evidence, checks reviewer independence from requester/source authors/
last pusher, atomically consumes IDs in durable storage, checks revocation at use,
and revalidates all evidence before side effects. Caller-provided JSON or sets
are never sufficient authority. No production success is claimed by offline tests.

## Required GitHub settings — not applied

Keep existing required CI/Security checks, strict main updates, no bypass actors,
no force push/deletion. Configure `release` required human reviewers,
prevent_self_review=true, can_admins_bypass=false, protected branches only; workflow
also restricts exact main. Replace example ID 0 with separately approved actual
reviewer IDs. Team membership and reviewer/source independence require trusted
read-back; environment configuration alone cannot prove them. Restrict environment
administration and audit changes. Review repository-plan availability of protection
features before relying on them; unsupported enforcement blocks release.

Create separately approved restricted-acceptance and production environments only
when their controller, evidence store, expiry/revocation and credential scopes are
reviewed. They require independent reviewers, self-review prevention and no admin
bypass. Production should require independent PR review, stale dismissal and last
push approval as well as environment approval. Settings changes need separate
approval. GitHub environment approval does not itself provide our proposed artifact
contract, expiry or durable single-use guarantee.

The documented solo synthetic exception remains confined to release-verification,
semantic-preparation and semantic-verification, synthetic inputs and no production
credentials. It grants neither publication nor demonstration/deployment permission.

Official references: [environment protection](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/manage-environments),
[deployment review](https://docs.github.com/en/actions/how-tos/deploy/configure-and-manage-deployments/review-deployments).

## KSV-0056 High/open — proposal NOT APPROVED

Retain raw unsuppressed scanner JSON and its SHA256, scanner/rules version and
invocation. Retain Service GET/CREATE/PATCH only in each explicitly named tenant
namespace for its exact RoleBinding subject (deployment-service service account).
Do not authorize all namespaces, wildcards, another principal, other verbs/resources,
or future source/artifacts through this proposal. Record actual Role/RoleBinding
names, UID, cluster UID, namespace/project UUIDs and approved service inventory in
the scope; the scope is incomplete until these exist. Source and rendered-boundary
hashes, image-set and policy hashes must all be exact, never branch/tag aliases.

Alternatives evaluated: resourceNames can narrow GET/PATCH for a fixed inventory,
but Kubernetes CREATE cannot be resourceNames-constrained and dynamic app/preview
names require an authoritative inventory. Removing CREATE breaks native/blue-green
preview creation; removing PATCH breaks apply/recovery; removing GET breaks
preflight/reconciliation. Moving creation and selector updates to a separate
trusted controller or GitOps authority could remove the application principal's
network authority, but needs a reviewed authenticated request boundary and complete
rolling/canary/blue-green/promotion/rollback/remediation compatibility tests. No new
controller or unjustified permission removal is implemented here.

A future acceptance must enumerate one exact KSV-0056 finding/resource/principal
scope, source/artifacts, raw scanner digest, independent security and project owner
approval, explicit start/expiry (at most proposed one hour), immutable decision ID,
revocation owner and durable consumed/revoked state. New source, permissions,
selectors, policies, identities or expired/missing evidence invalidate it. Require
live fail-closed admission, selector/project ownership, restricted Service types,
strict EKS VPC CNI isolation, effective RBAC, quota headroom and rollout/rollback/
remediation evidence. Compromise of the authorized principal, cluster admins or
policy/controller drift remains residual risk; admission does not remove the
scanner's network-authority finding. No ignore, threshold change or acceptance is
activated. Policy-window duration and approvers remain decisions for human review.

## Sequencing and blockers

Current High threshold still blocks the normal green source/release path. Risk
approval requires live compensating-control evidence, but production cannot be
used to obtain that evidence. An isolated pre-production acceptance would need
already verified immutable artifacts, synthetic fixtures, an independently
approved isolated target and short-lived namespace-limited credentials, preserving
all CI and release protections. No unreachable target or generic API error counts
as PASS. If reviewed source cannot reach that path through existing mandatory CI,
STOP: obtain a separately reviewed architectural fix or explicit governance decision.
A risk document cannot manufacture green CI. No alternate permissive workflow is
created. AWS/cluster execution and even restricted acceptance are not authorized
by this batch.

Live environment settings, actual independent approvals, atomic replay/revocation
integration, registry signing/publication, EKS admission/CNI, real PostgreSQL
admission concurrency and production acceptance remain unverified here. External
provider remains disabled. Acquisition lock and prior batch controls unchanged.

## Local validation and exact batch changes

125 cached Python regression tests passed. Source snapshot Gitleaks: zero findings.
Unsuppressed cached Trivy on the four tenant render files: exit 1, one HIGH
KSV-0056; no waiver or clean-scan claim. git diff --check passed. No live execution.

- `.github/workflows/release-images.yml`
- `deploy/github/SOLO_MAINTAINER.md`
- `deploy/github/release-environment.example.json`
- `docs/BATCH_11_4_RELEASE_GOVERNANCE.md`
- `scripts/release-authorization.py`
- `scripts/release-images.py`
- `tests/test_release_authorization.py`
- `tests/test_release_images.py`
