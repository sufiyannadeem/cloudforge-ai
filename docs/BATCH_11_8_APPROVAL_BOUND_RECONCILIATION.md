> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Approval-bound reconciliation — offline foundation, activation blocked

2026-11-26. Implemented only the minimum offline enforcement/state foundation in the existing security runtime. No webhook server/registration, new controller rights, application credential removal, execution activation or new service. Existing deployment executors/RBAC and all four capabilities remain unchanged. KSV-0056/0048 remain unresolved; no scan, waiver or permission transfer is claimed.

## Implemented contracts and boundaries

`release_reconciliation.Reconciler` accepts an exact signed intent containing project UUID, exact `cf-UUID` namespace, protected cluster identity, monotonic sequence/previous-intent digest, approval ID/reviewer, repository/source/workflow/run/attempt, protected scope and immutable release-contract SHA256, image digests, expiry, rollback target, concrete resource identities/UIDs and ordered transitions. Each transition binds the exact principal, CREATE/UPDATE/DELETE operation, subresource, complete normalized before/after manifests and persisted prerequisites. Canonical signatures cover all these fields. No name/manifest/controller wildcards, unpinned images, unexpected top-level intent fields or protected resource types are accepted.

`Boundary.offline_reconciler` is an explicit opt-in construction method, not an HTTP route. It reuses the existing durable approval signature validation, enrolled reviewer keys and mandatory hosted-gate verifier; verifies a separate signature over the intent; and binds the approval artifact hash to that exact intent. Existing approval purposes are reused. No approval is registered, reserved or consumed by registration/admission. The actual signed image/release-contract verifier must be supplied as a protected callback and return the exact digest/repository/source/image inventory; no callback or mismatched result denies. No real enrollment, passed-gate evidence, contract-verifier adapter or release authorization was manufactured.

The generic class's verifier callbacks are trusted code/configuration, not applicant input. Tests inject synthetic authorities; production callers must use the existing Boundary adapter and operator-protected authenticators. The adapter retains independent-reviewer enforcement; it adds no owner self-approval route. Separate solo portfolio governance is unchanged, and compatibility of its distinct authorization boundary remains unproven/disabled.

Only Services, Deployments, ReplicaSets, Pods and Rollouts can be intent resources. Namespace, trust, RBAC, policy, approval/witness state and Secret resources cannot be release targets. This is not a substitute for restricting actual API credentials: those existing protections and admission configuration must be independently accepted before activation. All existing CEL, workload-security, mTLS, strict CNI, image verification and application approvals remain required; an approved intent never overrides them.

## Admission and persisted-state protocol

1. Registration authenticates the entire intent and approval/gate/contract evidence; checks fresh revocation; then appends one immutable state event through the existing witnessed SQLite journal. New generations require the previous intent digest and reject reused IDs/approvals. Existing observed resource UIDs cannot be reset. Cross-project reuse of release/approval IDs denies. Rollback targets must refer to authenticated project history and still require a new signed intent/approval; history membership is not proof that a revision previously ran successfully.
2. `review` accepts an in-memory AdmissionReview from a **future protected API-server adapter**. It matches exact request resource/name/namespace, operation, principal and subresource plus before/after manifests. UPDATE requires exact UID and matching resourceVersion; DELETE requires exact UID/version preconditions and Foreground propagation. Unknown subresources/conversion mismatches or malformed requests deny. No controller identity bypasses checks. Dry-run/admission retries do not change state.
3. Admission does not append events, consume approvals, bind generated UIDs or claim success/persistence. Multiple identical admissions may be allowed before observation; the API's object preconditions remain necessary. A completed transition cannot be replayed as a fresh create/update/delete.
4. Only `observe` invokes an operator-protected independent object reader. Applicant-supplied object assertions cannot call this path through any new endpoint. Exact persisted desired state, UID and resourceVersion must match; deletion requires confirmed absence of a previously known UID. After observation, a journal transaction atomically records completion and the UID/version binding. Subsequent transitions require persisted prerequisites. Observation retries/restart return `already-observed` without duplicate events.
5. The journal uses full synchronous SQLite transactions plus external witness CAS and expected-head checking. Concurrent state writers cannot overwrite one another; conflicts require rereading authenticated state. Every snapshot checks journal integrity and witness agreement. Local backup restore/tampering denies. A crash after witness advance but before SQLite commit leaves a mismatch and **halts for independent recovery**, rather than silently repairing, replaying writes or accepting a rolled-back head. Already committed state can resume offline after restart; no automatic mismatch recovery is implemented.

Server-managed UID/version/timestamp/managedFields/generation are excluded from desired-manifest comparison; UID/version are checked separately and bound from observations. Desired spec, status, selectors, owner references and other metadata remain exact. No arbitrary status or controller-derived spec change is implicitly permitted. Actual API defaulting, conversion, managedFields and subresource semantics remain a compatibility blocker until proven.

Revocation is a protected callback, not request JSON. It must supply a scope/source-bound snapshot checked within30seconds, including revoked intent/approval/reviewer IDs; absence, outage, stale/future timestamp or any matching revocation denies. Existing enrollment/approval/gate expiry is rechecked on admission and observation. There remains an inherent interval between admission and API persistence: later revocation cannot retroactively cancel an admitted write. No distributed atomicity with Kubernetes is claimed; containment, subsequent-transition denial and independently approved recovery remain necessary.

## Preventing circular admission dependencies

No live wiring was added. The required activation design separates the owner-controlled root/control namespace from tenant mutations. Bootstrap/restore trust, webhook policy and approval storage through the existing independently authorized operator path before enabling tenant matching. Tenant credentials must have no ability to change that root, namespace membership, webhook configuration, signer keys or revocation/state inputs. Do not use mutable tenant-owned labels to escape matching.

The eventual hook must match all relevant tenant operations/subresources irrespective of controller username, fail closed, and avoid invoking admission or making Kubernetes writes itself. Its witnessed state/revocation inputs must already be readable without passing through the tenant hook. Observation is a separate protected read path. Control-plane/root administration is a separate trust boundary, not a controller exemption for tenant mutations. Actual RBAC/admission configuration and API-server mTLS authentication are not yet implemented or accepted; no API-server identity is inferred from caller-supplied `userInfo` over an ordinary HTTP connection.

## Lifecycle status and exact blockers

| Lifecycle | Foundation support | Remaining proof |
|---|---|---|
| First-create | Signed exact CREATE; no UID assumed; independent observation binds actual UID. | Actual rendered/defaulted objects, generated child names and parent UID discovery. Unknown/generated names are denied; no symbolic wildcard renderer is implemented. |
| Rolling | Exact approved Deployment transition and separately enumerated derived mutations. | Complete Deployment→ReplicaSet→Pod/scale/status graph from exact controller render/API behavior. |
| Canary | Ordered transitions with persisted prerequisites. | Actual Rollout step, replica, AnalysisRun and status graph. AnalysisRun creation is currently unsupported and denies; its schema/permissions must be reviewed before any extension. |
| Blue-green | Exact controller Service selector transition can be signed; base security restrictions remain external CEL requirements. | Real active/preview sequencing and controller-derived hash values, defaulting, drift and failure recovery. |
| Promotion | Exact principal/subresource/UID/version-bound status or selector update; no blanket status permission. | Complete promotion phase graph and mandatory application-approval integration. |
| Rollback | New authenticated generation and explicit prior-intent target. | Revision/object mapping, recreation, health and traffic rollback acceptance. |
| Reconciliation | Read-only admission; idempotent observation and witnessed recovery state. | Real independent API reader consistency, drift policy, retries after partial API writes and teardown. |

Exact manifests for controller-derived objects can be enforced once concrete identities/owner UIDs are known, but this foundation cannot safely predict them today. It deliberately denies unenumerated controller behavior rather than adding exemptions. Hence it does **not** prove lifecycle replacement compatibility. Existing paths remain intact, and shared application tenant credentials were not removed. Existing Argo observer roles were not granted writes. KSV findings remain visible; equivalent authority has not been transferred.

## Focused verification and changed files

**56 passed**: new reconciliation/adversarial tests, existing Batch11.7C approval/mTLS/proxy regressions, and strict credential/disposition tests. Final command: `python3 -m pytest -q tests/test_approval_bound_reconciliation.py tests/test_batch_11_7c_runtime.py tests/test_strict_credential_closure.py`. Log: `/tmp/phase3a-reconciliation-tests.log`. Initial sandbox run could not bind loopback sockets for five existing tests; final run permitted only local test listeners and all passed. No dependencies were downloaded. `git diff --check` passed.

Tests cover signed exact intent mutation, separate existing approval/contract/gate bindings, zero approval consumption, repeated read-only admission, observed UID binding, stale versions, bounded deletes, wrong namespace/principal/resource/subresource, converted-resource mismatch, exact derived owner reference/status enforcement, revocation/expiry, concurrent generation forks, replay, authenticated rollback history, restart/idempotence, disk rollback/tampering and crash after external witness persistence. Cryptographic test authorities, gate adapters and object observations are **synthetic**, not real API/controller/production evidence.

Only these files changed in this implementation:

- `services/security-runtime/approval_service.py`: authenticated snapshot/optimistic journal append and protected opt-in reconciliation adapter; existing routes unchanged.
- `services/security-runtime/release_reconciliation.py`: new offline contract/admission/observation state machine.
- `tests/test_approval_bound_reconciliation.py`: focused enforcement/security tests.
- `docs/BATCH_11_8_APPROVAL_BOUND_RECONCILIATION.md`: this report.

**Activation remains NO-GO.** Required next inputs are exact acquired controller/CRD renders, signed release-contract/gate/enrollment evidence, a protected independent API observation and fresh revocation adapter, complete derived-object/AnalysisRun/defaulting models, secure admission wiring and real API adversarial lifecycle acceptance. If those cannot eliminate the genuine authority without equivalent dangerous privileges, stop rather than activate. No scanner suppression, risk acceptance, credential changes, new service, AWS call, download, provisioning, commit or push occurred. Free Plan/zero-cash/$50 reserve constraints remain unchanged.
