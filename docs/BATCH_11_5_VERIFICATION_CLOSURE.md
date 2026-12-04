> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 11.5 verification closure — local evidence, release still blocked

Preserved the reviewed uncommitted Batch 11.1–11.5 changes. HEAD remains
`5ae73d46166e0aa194c55023ae991892eabcb235`; this dirty working tree is not a newly
verified hosted release. No commits, pushes, registry uploads, image publication,
AWS/GitHub settings changes, provider activation or workflow dispatch.

## Candidate integrity — corrected availability finding

Both the release backup under `~/CloudForge-Releases/rc1/` and the verified Downloads
backup under `~/Downloads/semantic-review/` contain the 161,635,127-byte archive.
SHA256 was recomputed independently for both copies and is exactly
`042eb86edbc7fa036ef81aea8cacf5ed2d4d396ff98cca05b528730d84566aa9`.
The earlier absence claim resulted from an incomplete search; repository absence
was not evidence of backup absence. Originals were only read, never modified,
committed, uploaded or exposed as downloadable artifacts.

The real package-semantic-release.py path extracted the approved archive only into
`/tmp/cloudforge-115closure-semantic`. Checks passed for bounded safe extraction,
source/repository/preparation provenance, current acquisition identity, pinned model
revision and component files, glibc profile, offline lock, corpus content/inventory,
model/index manifests and configuration. Original provenance remains unchanged:
preparation run 45577663106, attempt 1; source is the HEAD above; repository is
sufiyannadeem/cloudforge-ai. Original candidate status remains
CANDIDATE_REQUIRES_SEPARATE_HUMAN_HASH_APPROVAL; independent archive hash approval
is separate from production release/corpus approval, never rewritten into evidence.

Verified acquisition SHA256 (unchanged):
`8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`.
Verified internal hashes:

| Component | SHA256 |
|---|---|
| model manifest | 562922869dec4b6c2d78e836a30cc31303f525bb0e83cc088cf88f36d79eb219 |
| corpus manifest | ba76763fae72636b3e5c11de2548990e08de9079691442b8b0ad13026c3d825d |
| index | 4b6df99cc8269f1fef0c6570bfbcd08fa89cd4c23d7b47681d4a6cbcd0a03b7a |
| offline dependency lock | 4c616f53e1fe02c2e8a4ce95b6a4e9b844c347167ce2b55925ecc146e356ef7f |
| generated immutable runtime | d7851d28023f26f19eef304bbea187e0a9a6c733b2ec9f014df7695734e14c60 |

All 49 wheel-file SHA256 values occur in the reviewed lock. The package-generated
release-binding.json passes the actual release helper's binding validator.
No model regeneration, dependency resolution from an index or concept-v1 fallback.

## Executed versus blocked

Executed using cached tools and original archive only:

- Fresh Python 3.12 glibc venv in /tmp; pip --dry-run --ignore-installed --no-index
  --only-binary=:all: --require-hashes resolved BOTH operational and embedding locks.
- Installed all 49 packages offline with the same flags; pip check found no broken
  requirements. Ran the actual verify-rag-release.py packaging() gate: PASS.
- Real semantic_startup.configure and load_knowledge passed at non-root host UID
  1000 with the verified runtime and five real indexed corpus chunks. A harness
  translated the fixed /semantic paths to /tmp AFTER verifying the startup contract;
  production source/path restrictions were not weakened. No HTTP server or production
  app/database startup was claimed. Python socket connections were denied by harness.
- Actual pretrained MiniLM/ONNX benchmark: 25 queries, quality PASS, p95 61.12071 ms,
  median 60.51965 ms, RSS 317.69922 MiB. Configured ceilings remain 8000 ms/1024 MiB.
  These are host measurements, not EKS cgroup/CPU-limit performance guarantees.
- Production RAG suite with AI_TEST_LOCAL_EMBEDDINGS=1: 28 passed, zero skips, including
  the formerly skipped real pretrained paraphrase test. Application dependencies came
  from the new offline locked venv; cached pytest tooling was reused separately.
- Cached Cosign v3.1.4 local-key fixture drill: valid signature/attestation accepted;
  changed payload, wrong key and changed signed provenance rejected; temporary keys
  removed. Fixture-only no-transparency configuration is NOT production verification.
- 208 focused cached source/render/approval/tenant/F2/PostgreSQL-wiring regressions
  passed, including new contract hash/signature/source/snapshot and raw-scan tests.

Blocked/unexecuted:

- Docker socket access denied; isolated user/network namespace attempt also failed
  with Operation not permitted. No privilege bypass attempted. UID/GID 10001 container
  execution, read-only container mounts/cgroups, base-image presence and all nine
  actual image builds/scans/SBOMs remain unexecuted. Native UID 1000 is NOT that proof.
- No registry retrieval, clean-machine restore or real GitHub OIDC/keyless signing.
- No real PostgreSQL rerun or live Kubernetes/RBAC/admission/CNI/rollback execution.
  Existing mandatory PostgreSQL and semantic verification remain mandatory and unchanged.

Raw local logs are under /tmp/cloudforge-115closure-*; archive/model bytes remain
outside the repository. The source workflow still blocks on missing hosted candidate
cache; a separately reviewed durable retrieval integration is required, not another
model download or reconstruction under the approved hash.

## Confirmed source corrections

1. The consumer previously checked per-image signatures but never verified the
   detached signature of the combined release contract. It now requires exact
   --contract-file, --contract-bundle and an externally approved --contract-sha256,
   validates source, verifies the bundle with exact workflow/repository/ref/event/SHA,
   then performs all existing image predicate checks. Optional legacy --manifest must
   equal authenticated content. Failure occurs before image selection/output.
2. Hashing one path then passing that mutable path to Cosign could verify different
   bytes. Verification now uses a private snapshot of the exact hashed bytes. A race
   regression changes the original input during the mocked verifier call and proves
   the verifier receives the unchanged snapshot. No artifact code is executed.
3. images.json previously used pretty formatting, so its bytes differed from signed
   canonical release-contract.json. Publication now emits identical canonical bytes,
   removing hash ambiguity while retaining the detached bundle and all image checks.
4. Failed Trivy image scans skipped later artifact preservation. An always-run raw
   scan upload now retains scan.json for each matrix entry/attempt even on scan
   failure. Original High/Critical exit code 1, job failure and publication needs
   remain intact; a missing report warning never converts a failed build/scan to PASS.
   Actions retention remains temporary, not durable archival.

## Nine-image/consumer/rollback review

Matrix and SERVICES set match exactly: project-service, infrastructure-service,
deployment-service, aiops-service, aiops-rag, inference-worker, finops-service,
frontend, postgres. Every Dockerfile is pinned directly or, for RAG, uses the exact
validated acquisition-lock glibc digest. No tag-only output or mutable consumer
fallback was introduced. Actual built image identities remain unverified.

Operational AIOps selects aiops-rag; the AIOps migration and database-grants Jobs
select aiops-service explicitly. Other three migration Jobs reuse their matching
app digests, not a separate rebuild. The fixture renderer/regressions confirm these
mappings and reject mutable migration references. PostgreSQL selects the recovery/
database-client digest; existing local recovery fixture image ID is deliberately
separate from a published registry digest and is not production release evidence.

inference_image is selected for the separate ai-inference overlay, NOT automatically
consumed by the main six-app renderer. Its image placeholder plus role/secret/TLS/
ledger bindings still require a reviewed overlay/rendering integration before any
full installation. Treat this as an explicit missing end-to-end consumer blocker,
not deployment coverage or permission to auto-activate it. Provider remains disabled
and inference image receives no semantic context/corpus. Platform/controller/monitoring
images retain their separate inventories; tenant app images are not release outputs.

Current validator intentionally requires the RC1 candidate/current acquisition lock.
For future rollback across changed locks, use the matching independently trusted
verifier/acquisition policy and fresh approval for the older signed contract; do not
relax pins to make arbitrary old images pass. OCI retention must preserve that source,
policy, signatures and compatible database migration/backup evidence. No automatic
migration reversal or operational rollback has been tested here.

## Durable OCI proposal and unresolved release blockers

See [concrete OCI implementation proposal](RC1_OCI_EVIDENCE_PROPOSAL.md): exact private
package names/types, non-circular inventory/receipt trust graph, pinned-client work,
least-privilege publication/read roles and actual package-admin caveats, protected
bootstrap sequencing, digest-bound retrieval, clean-machine/adversarial restore,
retention and rollback compatibility. Proposal only; no uploads or provisioning.

Remaining release blockers: durable client pin/location/permissions and retrieval
integration; clean-machine restore proof; nine real image builds/vulnerability scans,
container UID 10001 startup and resource-constrained benchmark; hosted keyless contract/
image signatures; inference overlay consumer bindings; current-source mandatory
PostgreSQL/semantic hosted gates; independently approved publication/production risk
and execution. KSV-0056 remains High/open, no acceptance/ignore/threshold change.
The independent production execution denial, unapproved provider model contract,
external inference disabled and acquisition lock are byte-identical to pre-closure.

## Exact closure changed files

- `.github/workflows/release-images.yml`
- `deploy/release/rag/README.md`
- `docs/BATCH_11_5_RELEASE_PACKAGING.md`
- `docs/BATCH_11_5_VERIFICATION_CLOSURE.md`
- `docs/RC1_OCI_EVIDENCE_PROPOSAL.md`
- `scripts/release-images.py`
- `tests/test_release_images.py`
- `tests/test_release_packaging.py`

Final scans: source snapshot Gitleaks zero findings; Python/YAML/shell syntax and
whitespace passed. Unsuppressed cached Trivy on the four unchanged tenant renders
exited 1 with exactly KSV-0056 HIGH; config scanning all three AIOps Dockerfiles
exited 0 with no High/Critical findings. These are configuration scans, NOT image
vulnerability results. Index remains untouched; all binary artifacts stay outside Git.
