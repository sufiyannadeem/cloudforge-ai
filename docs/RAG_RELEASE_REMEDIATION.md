# RAG OpenSSL release remediation — 2026-12-03

Local review package only; no publication, workflow dispatch, approval, or production authorization.
Baseline: exact origin/main `337861a0315f5c8fd9ed8312d9ef14aeef75081d`, isolated clean reconciliation worktree. Existing dirty worktrees were left intact.

## Root cause and authoritative evidence

Release run `47053642055`, attempt 1, supplied scan evidence
`~/.cloudforge-rotation/rag-trivy.m33KB7/scan.json` has verified SHA256
`a448277a19f3403ab235a272e9726ccd06e85f7307dff849b97c06ba9e6f70bc`.
Its only vulnerability entries are CVE-2026-107493 HIGH in `openssl` and
`openssl-libs`, both `3.3.7-7.azl3`, fixed in `3.3.7-9.azl3`.
The other eight images and previous startup/quality outcome are supplied run context,
not independently re-executed hosted evidence in this remediation.

Microsoft [November CVRF](https://api.msrc.microsoft.com/cvrf/v3.0/cvrf/2026-Nov)
maps affected product `22824-17084` (azl3 openssl 3.3.7-7, Azure Linux 3.0)
to vendor FixedBuild `3.3.7-9` for
[CVE-2026-107493](https://msrc.microsoft.com/update-guide/vulnerability/CVE-2026-107493).
The official [MCR tags API](https://mcr.microsoft.com/v2/azurelinux/distroless/python/tags/list)
and manifest list for `3.12.16-2-azl3.0.20261128` resolve linux/amd64 to the new
platform digest below. HTTPS retrieval of the [platform manifest](https://mcr.microsoft.com/v2/azurelinux/distroless/python/manifests/sha256:5e67aa0fbda77597bb8c7f13ca909d8b998c7d92886ad5eef91ee0b5ddad2fc9)
independently hashes to that digest; Docker pull verifies its referenced blobs.
Both `/var/lib/rpmmanifest/container-manifest-1` and Trivy package inventory
confirm the fixed releases. This is the upstream image, not a locally patched derivative.

| Contract | Previous | Replacement |
|---|---|---|
| Repository | mcr.microsoft.com/azurelinux/distroless/python | same |
| Runtime SHA256 | 6a7114c0debbe0b58718c7040f7cc2b02245c7a526f7f581d8b3292941a57d4f | 5e67aa0fbda77597bb8c7f13ca909d8b998c7d92886ad5eef91ee0b5ddad2fc9 |
| openssl | 3.3.7-7.azl3 | 3.3.7-9.azl3 |
| openssl-libs | 3.3.7-7.azl3 | 3.3.7-9.azl3 |

## Contract trace and scope

`ci/integration-acquisition.json:semantic.glibc_base` feeds
`prepare-semantic-artifacts.py` → candidate `configuration.json` and
`provenance.json` → `select-semantic-candidate.py` and
`package-semantic-release.py` → `release-binding.json`/`runtime.json` →
release workflow build argument → final `Dockerfile.rag` stage.
Packaging binds the acquisition lock hash, configuration, provenance, model,
corpus, index and wheel lock. Verification requires an independent archive hash
and exact run/source bindings. The release workflow retains offline non-root
quality, Trivy, SBOM, credential-layer inspection and signing gates.

Only the runtime acquisition pin, regression coverage and this review package
change. The builder pin `e313bff6397a9b36059990af1383bcde23f84126751d8dc6d8763601f5ecc314`
is unchanged: its OS packages are not copied into the final stage. Model identity
remains `sentence-transformers/all-MiniLM-L6-v2` revision
`1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Dependency hashes, offline execution,
RBAC, scanners, signing, quality/resource ceilings and approval policy are unchanged.
Regression coverage pins the reviewed manifest and rejects an old-base configuration.
No suppression, floating reference, exception or fabricated approval was introduced.

## Runtime validation

The actual Dockerfile built with `--network=none --pull=false`, pinned cached
builder/runtime and cached wheels using pip `--require-hashes --no-index`.
Local image ID: `sha256:466ceb2947ad19bbce97eb7f78c407a47328a1aede87b0b7362a9c6946766b8a`.
The cached archive predates the current configuration; its model/wheels/corpus/index
were used for compatibility validation only. Locally derived runtime metadata and
`release-binding.json` are explicitly unapproved and cannot authorize release.

Trivy 0.76.2, DB updated `2026-12-03T01:13:53.815589918Z`, with
`--config /dev/null --ignorefile /dev/null --severity HIGH,CRITICAL --exit-code 1`:
base vulnerability scan and complete-image vulnerability/secret/misconfiguration
scan pass with zero HIGH/CRITICAL findings. No ignore-unfixed flag was used.
Raw local evidence:

- `/tmp/rag-patched-base-trivy.json`, SHA256 `c0b2ada1d59920c17508b57f5a8ac02641194329edbf377a51fe642f9df11f8a`.
- `/tmp/rag-patched-app-trivy.json`, SHA256 `fc1bc1d6107885fc21c51ce6845c4a012d3325c5134fb6c6aa6d29308874e2ae`.
- `/tmp/rag-build.log`, `/tmp/rag-quality.log`, `/tmp/rag-upstream-manifest.json`.

Release-equivalent startup configuration plus benchmark passes: network none,
read-only, UID/GID 10001, all capabilities dropped, no-new-privileges, 64 MiB
tmpfs, 1 GiB memory and 1 CPU. Pretrained ONNX retrieval/paraphrase/negative gates:
25 queries, RSS 321.785 MiB, p95 116.562 ms (ceilings 1024 MiB / 8000 ms).
Python is 3.12.16. Final image has no sh/bash, tdnf, rpm or pip executables.
The real `app.semantic_startup` entrypoint also reaches HTTP application startup and
clean shutdown in production mode under the same offline/non-root restrictions,
with a static loopback hostname entry, a synthetic local-only key, disabled provider
and a non-routable, hostname-verified PostgreSQL DSN. No database connection, TLS
serving or deployment readiness is claimed. An initial unmapped-hostname probe failed
DNS under network-none; a development-mode SQLite probe failed because this service
requires PostgreSQL. Neither required a source or security-policy change.
See `/tmp/rag-http-startup.log` for the successful entrypoint probe.

## Required owner approvals and regenerated artifacts

1. Review this minimal protected PR and final source SHA S. All required PR checks,
   exact-head credential-closure attestations and branch protections remain mandatory.
   No PR was pushed or created remotely.
2. Review the new acquisition lock SHA256
   `2cd91c153fff0dc9a5b3d2b23cdeeeedcfdea27af77a14c763a6794bf9d9f8e1`.
   Existing approval of its previous hash cannot authorize this lock. An authorized
   owner must supply any protected `CI_ACQUISITION_LOCK_SHA256` approval separately;
   no settings are changed here.
3. Follow `docs/GITHUB_HOSTED_VERIFICATION.md` at S: fresh consolidated verification,
   then protected semantic preparation approval with the actual human reviewer.
   Regenerate candidate `configuration.json` (new base), `provenance.json` (S,
   acquisition hash, run ID/attempt), `semantic-candidate.tar.gz` and its SHA256.
   Model/wheel source bytes and their hash locks may be reused only through the
   existing verified reuse path. Review regenerated manifests/index; do not substitute
   model identity or infer acceptance from this local compatibility build.
4. Independently approve the inner candidate archive hash via
   `SEMANTIC_CANDIDATE_SHA256`, then run same-source protected semantic verification.
   Regenerate verified-semantic artifact and exact preparation/verification run and
   attempt bindings. Old archive/config/provenance/approval hashes are stale.
5. Regenerate packaged `runtime.json` and `release-binding.json`; runtime bytes may
   remain identical, but acquisition/configuration/provenance/candidate bindings must
   be recomputed. Rebuild and rescan the final RAG image using that approved candidate.
   Regenerate image archive/config/layer metadata, scan, SBOM, semantic metadata,
   signatures/attestations and canonical release contract/bundle and approved hash.
   All nine image and signing gates remain required for a new release revision.
6. Publication/deployment requires the existing independent release/PE approvals.
   Local tests provide no production corpus, signing, publication or deployment approval.
   No AWS provisioning, push, merge, workflow dispatch or secret/variable mutation occurred.

## Regression and broader validation results

- Focused release packaging/image/consolidated regressions: **99 passed**.
- Full repository `pytest tests`: **1817 passed, 2 skipped, 10 subtests passed,
  1 failed**. The failure is `test_pki_argument_security.py::test_valid_absolute_arguments`:
  the PKI policy correctly rejects the managed worktree's group-writable ancestors
  (`.codex`, `worktrees`, worktree directory and checkout are mode 0775).
  That test and `deploy/release/valkey-core/pki.py` are unchanged from the baseline.
  No path-security check or existing parent permission was weakened to obtain green.
  Final log: `/tmp/rag-full-tests-final.log`.
- The initial restricted run had 1802 passed, 11 failed, 5 errors, 2 skipped and
  10 subtests passed. Local listener/write restrictions, system Go 1.22.2,
  missing psycopg and an untrusted system scanner explained additional failures.
  The final run used installed service dependencies, system security dependencies,
  cached Go 1.26.11, checksum-pinned Gitleaks 8.24.3 and local listener permissions.
  An intermediate venv-only attempt could not collect security tests because that
  venv lacks cryptography/jsonschema; it is not counted as a passing suite.
- AIOps service suite: **345 passed, 11 skipped** using its existing venv.
- Go `test ./...`: **all four modules pass** (project, deployment, infrastructure,
  service-identity), cached Go 1.26.11, GOPROXY=off. Database integration cases may
  skip without their explicit isolated PostgreSQL settings; no integration closure
  or external database validation is claimed.
- FinOps full suite: **incomplete**. System Python initially had 27 collection
  errors from missing service dependencies. Existing service venv progressed through
  41 tests, then stalled at the next anomaly-audit case and was terminated after
  several minutes. No complete pass is claimed; log `/tmp/rag-finops-service-venv-tests.log`.
- Frontend Node suite: **10 passed, 12 failed**; unavailable TypeScript/React packages
  prevent dependent cases from loading. E2E/build/browser validation was unavailable
  without the frontend dependency installation. Log `/tmp/rag-frontend-tests.log`.
- Checksum-pinned actionlint **1.7.12 passes** all workflows. `git diff --check` passes.
- Hosted semantic regeneration, protected PR checks, all-nine release execution,
  hosted signatures/SBOM/attestations and final canonical contract approval remain
  **unexecuted** by instruction. Production HTTP TLS, PostgreSQL/RBAC integration,
  AWS infrastructure and deployment were not validated or provisioned.

Proposed protected PR title: **Fix RAG distroless OpenSSL runtime pin**.
The local commit's final SHA is obtained with `git rev-parse HEAD`; approvals must
bind the final approved source, not this document's baseline or a prior run.
