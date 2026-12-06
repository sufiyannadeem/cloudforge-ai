> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.5 — immutable packaging, pending real artifact verification

Historical initial Batch 11.5 results below are superseded where indicated by
[verification closure](BATCH_11_5_VERIFICATION_CLOSURE.md). The candidate was found
in both release backups and real offline packaging/model checks now passed.

Status: source packaging corrections implemented; NOT a published or deployable
release. Batch 11.1–11.4 controls retained. No images built/published, no remote
artifacts uploaded/acquired, no workflows/settings/cloud changed. KSV-0056 is still
High/open; no acceptance or scanner threshold change. External inference disabled.

## Complete first-party image inventory

| Release name | Dockerfile | Deployment/use |
|---|---|---|
| project-service | services/project-service/Dockerfile | project API and project migration Job |
| infrastructure-service | services/infrastructure-service/Dockerfile | infrastructure API and its migration Job |
| deployment-service | services/deployment-service/Dockerfile | deployment API and its migration Job |
| aiops-service | services/aiops-service/Dockerfile | AIOps migration and database-grants Jobs |
| aiops-rag | services/aiops-service/Dockerfile.rag | operational AIOps API, glibc pretrained MiniLM runtime |
| inference-worker | services/aiops-service/Dockerfile.inference | isolated ai-inference overlay, provider disabled |
| finops-service | services/finops-service/Dockerfile | FinOps API |
| frontend | frontend/Dockerfile | frontend |
| postgres | deploy/recovery/Postgres.Dockerfile | recovery/database client and existing PostgreSQL consumers |

Migration images are explicit contract aliases to the SAME scanned app digests,
not separately rebuilt images. Five Jobs use four images; database-grants shares
aiops-service. `select_images` selects aiops-rag for operational AIOps, supplies
migration_images separately, and supplies inference_image for the separate reviewed
inference overlay. The main renderer preserves that distinct migration mapping.
The inference overlay still needs separately reviewed role/secret/ledger bindings;
its placeholders must not be applied. It is not automatically deployed or activated.

Platform/controller/monitoring/tenant application images are not first-party release
outputs; their separate pinned inventories/approvals remain required. No claim that
nine images alone constitute a complete cluster installation.

## Exact acquisition and offline behavior

Candidate archive SHA256:
`042eb86edbc7fa036ef81aea8cacf5ed2d4d396ff98cca05b528730d84566aa9`.
Preparation source: `5ae73d46166e0aa194c55023ae991892eabcb235`.
MiniLM revision: `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`.
Model ONNX: `6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452`.
Vocabulary artifact SHA256: `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037`.
Acquisition lock SHA256 remains
`8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`.
No lock, approval status or acquisition evidence was rewritten.

`package-semantic-release.py` only accepts the exact local archive, <=400 MiB,
before safe bounded no-link extraction. It checks original source/repository,
acquisition and corpus-source provenance, pinned glibc/model identity, all model
file hashes, wheel-lock hash, corpus inventory/content, model/index/config hashes.
The archive hash binds every wheel and vector. Actual build resolves all wheels
with --no-index --only-binary --require-hashes; no remote model/dependency fallback.
Generated binding includes candidate, acquisition, preparation source, configuration,
provenance and runtime hashes. The release source may differ from preparation source;
both identities remain explicit and independently reviewable, never falsely rewritten.

The RAG image includes model/corpus/index and startup contract read-only, UID/GID
10001. Startup verifies immutable runtime hash, fixed semantic paths and exact
pretrained mode, rejects conflicting env overrides, and loads verified knowledge
before HTTP serving. Missing/corrupt artifacts fail; no concept-v1 substitution.
HF/transformer offline flags set; no hub client introduced. Build and smoke/quality
checks use network=none. The isolated inference Dockerfile receives none of these
semantic contexts or local corpus. Its provider contract remains unapproved/disabled.
The synthetic corpus remains SYNTHETIC CI evidence, NOT production knowledge approval.

## One immutable release contract

All nine images remain exact registry manifest digests. Their signed provenance now
binds source/run/attempt, scanned image ID, image archive, SBOM, raw vulnerability/
secret/misconfiguration report hashes and the RAG semantic binding hash. Pre-push
validation checks every archive, scan hash/image ID and rejects High/Critical
findings; no ignore/threshold relaxation added. Semantic binding bytes travel in
the manifest and must match the RAG signed predicate and current acquisition lock.

Only after every image signature/predicate verifies does publication prepare canonical
release-contract.json, create its keyless Sigstore bundle and verify the bundle with
exact workflow/repository/ref/event/source constraints. Output images.json is a
convenience view, not an independently approved deployment receipt. Production
approval must bind SHA256 of the EXACT canonical contract file plus all independent
gates; format/reorder changes require a new file hash. Contract signature success
is technical authenticity, not independent production approval. No real keyless
signing or image scanning occurred locally in this batch.

## Durable persistence proposal — not provisioned or uploaded

Preferred minimal-cost primary: existing GHCR for the nine immutable images,
signatures/attestations, plus a separately reviewed OCI release-evidence package
holding canonical contract, bundle, raw scan/SBOM files, semantic binding, original
candidate archive and its preparation/verification evidence. Address package by
registry digest and candidate by SHA256; tags are discovery pointers only. Keep
wheel lock/wheelhouse in the original candidate for reproducible recovery; runtime
RAG image contains only runtime artifacts. No raw private corpus should be placed
in a public package. Review license/disclosure before choosing visibility.

This batch creates signed-contract output support but does NOT implement remote
OCI evidence upload/retrieval. Selecting an OCI client/action, permissions, durable
location and approval is pending. Current Actions uploads are temporary handoff
only (image tar retention three days); they are NOT the archive of record. Hosted
RAG job deliberately fails without the local approved candidate. Do not run it in
expectation that a GitHub artifact or public model download will silently fill it.

Retention proposal: keep active release and two known-good rollback releases for
at least 90 days; retain signed manifests/security/approval evidence for one year;
retain any candidate referenced by a retained contract. Deduplicate content by
digest. Exclude referenced images, attestations and candidate packages from cleanup.
Delete only after independent retention review and successful restore drill. GHCR
is not WORM storage: deletion/account compromise is a residual risk. Use a separately
approved encrypted, versioned object-store backup with retention lock if stronger
immutability/availability is required; no new AWS resources are authorized here.

Retrieval order: authenticate least-privilege read credentials; fetch exact evidence
digest into private staging; verify externally approved contract SHA and Sigstore
identity/source; verify every scan/SBOM/candidate hash; verify every image signature
and predicate; then prepare candidate offline and render exact images. Missing,
expired, revoked or mismatched evidence blocks deployment. Never refresh a tag or
rebuild/re-download a model to repair an unavailable rollback. Rollback selects a
retained signed contract and fresh independent deployment approval, checks database
schema compatibility/backups first; it does not automatically reverse migrations.
Test retrieval from a clean machine before any release approval.

Cost: GitHub currently documents container registry image storage/bandwidth as
free; evidence-package eligibility/format must be confirmed before relying on that
for non-image OCI payloads. A conservative optional S3 planning rate of
$0.023–$0.025/GB-month gives ~$0.12–$0.13/month for 5 GB or $0.46–$0.50 for 20 GB,
excluding requests, versions, KMS, egress, replication, taxes and retention overhead.
These are planning assumptions, not an Ireland/Mumbai quotation or a free-tier
promise. Actual compressed image sizes are unknown until builds. Three <=400 MiB
candidates alone are <=1.2 GiB before evidence/backup overhead.
Official pricing: [GitHub Packages](https://docs.github.com/en/billing/concepts/product-billing/github-packages),
[AWS S3](https://aws.amazon.com/s3/pricing/).

## Verification and remaining blockers

201 cached source/render/governance regression tests passed. AIOps production-RAG,
inference-isolation and model-governance suites: 75 passed, one real pretrained
artifact test skipped because AI_TEST_LOCAL_EMBEDDINGS/artifacts were not supplied.
Python/YAML/shell syntax checks passed. Packaging gate was actually invoked and
reported BLOCKED: missing approved AIOPS_GLIBC_BASE; no native success inferred.

Positive/negative tests cover distinct image/migration mapping, strict digest
selection, missing/corrupt archives/configuration, source/model/corpus binding,
configuration overrides/fallback, scan identity/High findings and changed signed
semantic evidence. They use nonfunctional synthetic model bytes, never substitute
for real ONNX, wheel resolution, image vulnerability scans or UID 10001 execution.
The source workflow requires an actual network-disabled, read-only, non-root,
resource-bounded semantic startup/quality benchmark before RAG scanning/publication.

Remaining: retrieve existing approved archive through a separately approved durable
path; verify original hosted evidence; real glibc/offline wheel installation and all
nine builds/scans/SBOMs; actual offline startup under UID 10001; hosted keyless
signatures; durable store configuration/client and restore drill; separate inference
overlay secret/IAM/TLS/ledger references; current-source mandatory PostgreSQL and
semantic verification; independent publication/production approvals; KSV-0056 High.
Existing mandatory PostgreSQL admission-concurrency wiring, semantic gates and
Batch 11.4 execution denial remain unchanged. No production readiness claim.

Final source snapshot Gitleaks: zero findings after clarifying a public hash label;
no scanner rules/allowlists changed. Unsuppressed cached Trivy on the four unchanged
tenant renders: exit 1, exactly KSV-0056 HIGH. Whitespace checks passed.

## Exact Batch 11.5 changed files

- `.github/workflows/release-images.yml`
- `deploy/release/immutable-images.template.json`
- `deploy/release/rag/README.md`
- `deploy/release/release-inputs.template.json`
- `docs/BATCH_11_5_RELEASE_PACKAGING.md`
- `scripts/check-release-readiness.py`
- `scripts/package-semantic-release.py`
- `scripts/release-images.py`
- `scripts/render-kubernetes.py`
- `services/aiops-service/Dockerfile.rag`
- `services/aiops-service/app/semantic_startup.py`
- `tests/test_deployment_foundation.py`
- `tests/test_release_images.py`
- `tests/test_release_packaging.py`
- `tests/test_release_readiness.py`
