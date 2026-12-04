> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.1 application security review

Baseline: `5ae73d46166e0aa194c55023ae991892eabcb235`.
Scope: F2, F3, F4, F6, F7 only. Source corrections await review; no release authorization.

## Login admission

The project database is the authority across replicas. Apply project migration
`007_login_admission.sql` and the updated runtime grants before deploying the
frontend/project service. Missing schema, database failure or lock timeout denies
login. Existing account lockout and four concurrent password hashes per project
process remain unchanged. Limits: 60 attempts/minute globally and 10 attempts per
15 minutes per client bucket, including unknown accounts and failed attempts.
Counters commit before password work. Storage is capped structurally at 4,097 rows;
4,096 hashed address buckets can collide conservatively. No raw IPs are stored.

By default all clients share one bucket, ignoring forwarded headers. This is safe
but restrictive. Set `CLOUDFORGE_TRUSTED_PROXY_HOPS` (1–4) only after verifying that
network policy prevents direct frontend access and the trusted ingress supplies
exactly that many validated IP entries, appending/overwriting the forwarding chain.
Injected prefixes, malformed addresses and unexpected chain lengths fail closed.
Header syntax alone cannot authenticate a proxy; the deployment trust boundary
must be demonstrated before enabling per-client differentiation. Do not enable
this setting based on an arbitrary incoming header. Limits are not cleared after
successful login. Shared/NAT clients can consume one another's allowance.

## Proxy and browser policy

Proxy requests: 64 KiB actual bytes, 3-second absolute body deadline. Responses:
8 MiB decoded bytes, 5-second absolute body deadline in addition to upstream
fetch timeouts. Missing lengths are supported only through bounded streaming;
malformed or mismatched request lengths are rejected. Upstream Content-Length is
not trusted for decoded/compressed response sizes. Slow/oversized streams cancel
without awaiting a hostile cancellation promise. Authentication, CSRF, signed
body construction and upstream authorization remain before forwarding.

Auth/proxy route handlers are excluded from Next Proxy matching (they already
perform their own checks), avoiding its unnecessary request cloning. Framework
cloning is also capped one byte above the route limit so truncation fails closed.
Nonce CSP forces dynamic HTML, replaces supplied nonce/CSP headers and permits
Next hydration without production unsafe-eval/unsafe-inline scripts. Inline styles
remain allowed for existing React charts. HSTS is production-only and does not
preload or force all subdomains. Validate the final HTTPS ingress/browser behavior
before deployment. FinOps docs, ReDoc and OpenAPI are absent in production;
health/readiness probes remain registered.

## Error and scanner contracts

Caught backend exceptions and unexpected application failures return stable text
and server-generated references. HTTP failures also expose X-Correlation-ID.
Ordinary error logs contain the reference, never exception text or tracebacks.
Existing status codes and JSON shapes remain; raw internal messages intentionally
change. Provider failure/telemetry adapters are included because their error fields
can reach API responses; provider selection/disclosure logic is unchanged.

Gitleaks explicitly extends default rules. The only exception matches the exact
metric false positive, without any path exemption. Existing synthetic fixtures use
obvious low-entropy test values; the secret example remains an invalid placeholder.
No rule, path or additional scanner exception was introduced.

## Verification boundary

The real concurrent PostgreSQL admission regression is integration-tagged and
requires an explicitly configured isolated database; compiling it is not execution.
The database boundary fixture now requires project counter access and denies
other service access, plus denies project DELETE. Hosted reruns and live proxy,
TLS, CSP/browser acceptance remain required after source review. No F1/F5,
admission-policy or release-packaging correction is part of this batch.

## Cached verification results

- AIOps: 301 passed, 10 skipped (real database/artifact checks not credited).
- FinOps: 241 passed, 1 skipped in the bounded offline run outside the sandbox;
  the sandbox run stalled in the existing AnyIO thread bridge and timed out.
- Frontend: all 21 test files passed, including five new security regression cases.
- Full frontend ESLint and TypeScript no-emit checks passed.
- Project accounts/handlers and deployment/infrastructure handler tests passed.
- New real PostgreSQL integration test compiled; not executed.
- Scanner/source regressions: 41 passed. Gitleaks current source: zero findings.
- Whitespace checks passed. No source publication or hosted dispatch performed.
- Acquisition SHA256 remains
  `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`.

## Exact changed-file review list

- `.gitleaks.toml`
- `deploy/kubernetes/cloudforge-secrets-example.yml`
- `deploy/postgres/002_runtime_grants.sql`
- `docs/BATCH_11_1_APPLICATION_SECURITY.md`
- `frontend/next.config.ts`
- `frontend/src/app/api/auth/login/route.ts`
- `frontend/src/app/api/proxy/[service]/[...path]/route.ts`
- `frontend/src/app/layout.tsx`
- `frontend/src/lib/auth.ts`
- `frontend/src/lib/bounded-body.ts`
- `frontend/src/lib/login-admission.ts`
- `frontend/src/lib/security-headers.ts`
- `frontend/src/proxy.ts`
- `frontend/tests/application-security.test.mjs`
- `frontend/tests/four-project-api.test.mjs`
- `frontend/tests/rollout-strategies.test.mjs`
- `scripts/fixtures/database-boundaries.go`
- `services/aiops-service/app/ai_enrichment_service.py`
- `services/aiops-service/app/ai_guardrails.py`
- `services/aiops-service/app/ai_provider.py`
- `services/aiops-service/app/analysis_service.py`
- `services/aiops-service/app/anomaly_routes.py`
- `services/aiops-service/app/anomaly_service.py`
- `services/aiops-service/app/deployment_client.py`
- `services/aiops-service/app/main.py`
- `services/aiops-service/app/prometheus_client.py`
- `services/aiops-service/app/remediation_routes.py`
- `services/aiops-service/app/remediation_service.py`
- `services/aiops-service/app/safe_errors.py`
- `services/aiops-service/app/slo_routes.py`
- `services/aiops-service/app/test_ai_enrichment_failure_modes.py`
- `services/aiops-service/app/test_remediation_lifecycle.py`
- `services/aiops-service/app/test_sanitized_errors.py`
- `services/deployment-service/internal/handler/router_test.go`
- `services/finops-service/app/aws_finops_client.py`
- `services/finops-service/app/aws_finops_routes.py`
- `services/finops-service/app/aws_finops_service.py`
- `services/finops-service/app/finops_optimization_routes.py`
- `services/finops-service/app/main.py`
- `services/finops-service/app/prometheus_client.py`
- `services/finops-service/app/safe_errors.py`
- `services/finops-service/app/terraform_plan_artifact_routes.py`
- `services/finops-service/app/terraform_pricing_routes.py`
- `services/finops-service/app/test_sanitized_errors.py`
- `services/infrastructure-service/internal/handler/inventory_readonly_test.go`
- `services/project-service/internal/accounts/accounts_test.go`
- `services/project-service/internal/accounts/admission.go`
- `services/project-service/internal/accounts/admission_integration_test.go`
- `services/project-service/internal/accounts/admission_test.go`
- `services/project-service/internal/accounts/handler.go`
- `services/project-service/internal/migration/migrations/007_login_admission.sql`
- `tests/test_batch_11_1_security.py`
