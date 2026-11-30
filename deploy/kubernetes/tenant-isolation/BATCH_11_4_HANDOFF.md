# Batch 11.4 handoff — pending scanner/risk governance

KSV-0056 remains HIGH/open for core Services GET/CREATE/PATCH in each explicitly
bound `cf-PROJECT_UUID` namespace. Native apply and blue/green preview delivery
still require these permissions; GET is also needed for preflight/reconciliation.
No ignore, restored exception, threshold change, false-positive marking, bypass or
approval is introduced by Batch 11.3 closure.

Read the [exact disposition and pending narrow proposal](KSV_0056_REVIEW.md).

Required decisions/evidence for Batch 11.4:

1. Assign an independent security/risk owner and project owner; record exact reviewed
   source/boundary hash, cluster UID/context, project UUID list, principal, permitted
   operations, window and revocation owner. Proposal remains NOT APPROVED.
2. Evaluate whether a separately designed, authoritative Service inventory could
   narrow GET/PATCH resource names or move Service lifecycle to a distinct existing
   trusted authority. Do not remove verbs while silently breaking supported paths.
3. Demonstrate installed 8080 -> 8080 migration, real admission/CEL, effective RBAC,
   runtime identity/context, strict VPC CNI enforcement, network isolation and
   functional rollout/rollback/remediation. Static tests are not this evidence.
4. Decide the open scanner/risk governance path without misrepresenting the finding.
   The current mandatory High scanner failure prevents a green release path. Any
   future policy decision is separate, explicit work; this handoff authorizes no
   scanner/configuration change and no branch-protection or release-approval waiver.

The deterministic F2 canary fixes the prior random entropy flake without changing
Gitleaks rules. Provider approval remains pending, external inference disabled,
₹360/₹400 controls and mandatory PostgreSQL concurrency verification unchanged.
No release, deployment, infrastructure, provider or source-publication authorization
is conveyed by this handoff.
