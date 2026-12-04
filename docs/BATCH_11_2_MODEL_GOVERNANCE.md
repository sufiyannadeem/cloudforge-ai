> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.2: provider approval remains pending

Scope: F5 and mandatory wiring of Batch 11.1's login admission concurrency test.
Batch 11.1 source corrections remain intact. No model replacement is selected or
activated, no provider account is inspected and no external inference is invoked.

## Hosted test wiring

The original PostgreSQL gate executed eight real Python cases and native Go
approval dispatch, but not `TestReplicaSafeLoginAdmission`. It now additionally
runs that exact integration-tagged case in project-service, with caching disabled,
a timeout, offline Go resolution and `DATABASE_URL` bound to the existing isolated
release-test DSN. Missing PASS, SKIP or nonzero exit blocks the whole gate. Both
hosted and dedicated profiles call this same gate. The hosted acquisition step
explicitly resolves project-service's existing pinned modules within the existing
Go acquisition boundary; no module versions or acquisition hashes change.

The new wiring is source-verified with synthetic negative tests. The real
concurrency test has only been compiled locally, not executed against PostgreSQL.
No workflow has been dispatched. A future approved hosted run must demonstrate it.

## Model contract

`app/gemini-model-contract.json` remains `approved: false`, `reviewed_by: null`,
with no request model, returned versions or approval expiry selected. Existing
disclosure/terms/free-only flags cannot override this pending source contract.
A later explicit approval must separately review a source contract containing:

- An exact request model and exact returned modelVersion values (no wildcards,
  prefixes, whitespace normalization, automatic aliases or discovery).
- Named reviewer and future timezone-aware expiry; absent, malformed, duplicate,
  expired or revoked contracts fail closed.
- Account eligibility, terms/disclosure, pricing, request-parameter compatibility
  and a conservative per-call cost bound. The current request still uses the
  existing generation parameters; replacement compatibility is not claimed.

Before any secret/provider I/O the configured request model must match the
approved contract. A response must contain an approved modelVersion; an optional
contradictory model field also rejects the response. Successful results report the
actual returned version. Duplicate JSON fields are rejected. Approval is rechecked
after the call to reject revocation/expiry during I/O. The worker respects disabled provider selection; the manifest explicitly sets
AI_PROVIDER=disabled and leaves AI_MODEL empty. Disabled calls do not reserve or
contact a provider. No redirect, retry or provider fallback is introduced. Rejected calls do not refund spent reservations.

The isolated image copies only the new contract module/JSON and the safe-errors
module already required by Batch 11.1, alongside its existing explicit module
allowlist; no operational routes, business stores or knowledge corpus are added.

## Official provider review — 2026-11-25

Google documents `modelVersion` as the version used to generate the response:
https://aistudio.google.com/api-reference/generate-content

Gemini 2.5 Flash is deprecated. Google states that from December 1, 2026 requests
will route to Gemini 3.5 Flash-Lite at that model's rates. A successful request to
the old name is therefore not evidence of the previously approved model:
https://aistudio.google.com/docs/deprecations#gemini-2.5-flash-models

Options for human review only (standard text API rates, USD per million tokens):

| Option | Input | Output including thinking | Availability qualification |
| --- | ---: | ---: | --- |
| Gemini 3.5 Flash-Lite | $0.30 | $2.50 | Documented migration target; no shutdown date announced |
| Gemini 3.1 Flash-Lite | $0.25 | $1.50 | Documented shutdown date May 7, 2027 |
| Gemini 2.5 Flash-Lite | $0.10 | $0.40 | Legacy access limited to existing active users; no shutdown date announced |

Pricing lists free standard input/output tiers, subject to actual project/model
eligibility and quotas. These rates exclude tax/FX effects and optional tools.
No option is approved, activated or validated with a live request:
https://aistudio.google.com/docs/pricing#gemini-3.5-flash-lite
https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite
https://aistudio.google.com/docs/pricing#gemini-2.5-flash-lite
https://aistudio.google.com/docs/models/gemini-3.5-flash-lite
https://aistudio.google.com/docs/models/gemini-2.5-flash-lite

Unpaid content/responses can be used for product improvement and human review;
sensitive/confidential/personal input is prohibited. Paid-service content is not
used for product improvement but may be logged temporarily for abuse prevention.
Clients made available in EEA/Switzerland/UK require Paid Services. Account/billing
status affects applicable terms; deployment region alone does not establish it:
https://aistudio.google.com/docs/terms

CloudForge continues to disclose only fixed-vocabulary aggregates. Runbooks, local
semantic RAG, raw logs, identifiers and credentials must remain local regardless
of tier. No model receives execution tools or approval authority.

## Billing and approval blockers

₹360 cutoff, ₹400 policy ceiling, pre-I/O reservations, replay/rate controls,
historical-import gate and reservation retention are unchanged. ₹1 reservations
are application accounting, not a demonstrated worst-case provider invoice bound.
Response rejection occurs after potential billing. Account quota exhaustion,
provider-side alias routing, price changes, other keys/projects, FX/taxes and
unreconciled historical usage prevent claiming an absolute ₹400 invoice guarantee.
`free_only` is not proof that a Google account cannot incur charges. Provider
approval must establish account restrictions, tier/terms, exact versions, token
and generation bounds, cost headroom, reconciliation and revocation procedures.
No refund/reset or paid fallback is authorized by this batch.

## Validation

- AIOps cached suite: 327 passed, 10 skipped; provider traffic mocked and sockets blocked.
- New gate regressions: pass/missing/skip/failure paths and isolated-image inputs.
- Wider source-check attempt: 13 passed, one failed due missing cached jsonschema;
  no dependency installation performed.
- Reservation-retention regression uses a durable synthetic ledger at the worker
  seam; it does not claim real PostgreSQL or provider billing execution.
- Real hosted PostgreSQL/concurrency execution and production provider approval
  remain pending. No source publication or workflow dispatch performed.

Focused source/scanner/gate regressions: 46 passed. Full AIOps suite includes 26
new governance cases. The acquisition lock and Batch 11.1 files remain unchanged.

## Batch 11.2 changed files

- `.github/workflows/consolidated-release-verification.yml`
- `deploy/kubernetes/inference/workload.yaml`
- `docs/BATCH_11_2_MODEL_GOVERNANCE.md`
- `scripts/verify-consolidated-release.py`
- `services/aiops-service/Dockerfile.inference`
- `services/aiops-service/app/gemini-model-contract.json`
- `services/aiops-service/app/gemini_provider.py`
- `services/aiops-service/app/inference_main.py`
- `services/aiops-service/app/inference_security.py`
- `services/aiops-service/app/model_contract.py`
- `services/aiops-service/app/test_inference_security.py`
- `services/aiops-service/app/test_model_governance.py`
- `services/aiops-service/app/test_secure_integration.py`
- `tests/test_batch_11_2_governance.py`
