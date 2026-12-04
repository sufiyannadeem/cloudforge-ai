> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](../FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 37.2.9 — release build blocker closure

**Build verification: GO. Release authorization: NO-GO.** The exact unchanged
frontend Dockerfile builds successfully from the same frozen source that was
blocked in37.2.8. No application defect was confirmed and no application, lockfile,
Dockerfile, workflow or security setting was changed. Only this evidence directory
was added. No AWS audits/API calls/mutations, Git writes, image publishing or
workflow dispatch occurred.

## Root cause and fix

Three local-environment problems were distinguished from application defects:

1. **Missing Buildx:** the installed Docker CLI fell back to the legacy builder
   and rejected --progress before reading the Dockerfile. Installed an official,
   checksum-verified Buildx0.39.0 binary under `/tmp/cloudforge-3729-docker-cli`
   only; no user Docker configuration, daemon or project dependency upgrade.
   [Official release](https://github.com/docker/buildx/releases/tag/v0.39.0), asset
   `buildx-v0.39.0.linux-amd64`, SHA256
   `5fb31a097304fbf6dd4038649a0decf32c2b9510e4047acd7d68b9d700c46194`.
2. **Host IPC/process restrictions:** host Turbopack reported EPERM binding its
   worker port. A controlled TypeScript child-process probe also returned
   `error.code=EPERM`, empty stdout and misleading status0, with both detached
   modes. This explains why Next could not parse --showConfig; an exit code alone
   was not valid compiler proof. Do not suppress TypeScript errors to work around it.
3. **Container control:** the same installed TypeScript files mounted read-only
   into the pinned Node image returned valid JSON in both child-process modes
   (5722 bytes, no error). Host Node is22.23.2; the actual pinned release Node is
   **22.23.5**. This is not an assertion that those runtimes are identical; the
   explicit host EPERM and successful exact container build establish an
   environment restriction rather than an application parse/type defect.

The production build used a separate Git-visible source export at
`/tmp/cloudforge-3729-source`: **672 files**, no .git, .env.local, node_modules,
.next or virtualenv/cache contents. Canonical content snapshot:
`5eff7fdc71386043ebdb0a5552aabe8f5f3bd6d5f983d4ad04cf37424718f841`, exactly
matching37.2.8. This is a **content snapshot**, not a clean/new Git revision.
Generated37.2.8 evidence is excluded by the inherited inventory definition.

## Exact build and artifact results

All seven release-matrix Dockerfiles/contexts built **without cached RUN layers**,
using the Docker default BuildKit driver, linux/amd64, local --load output and
provenance=false as in the existing scanned-archive workflow. Content-addressed
base layers were reused by their existing digest. No application or dependency
cache was copied from the host. Publication flags were never used. Local tags
are `cloudforge-3729-SERVICE:local` (frontend uses `cloudforge-3729-frontend:local`).
Commands, status and local image IDs are in [build-results.json](../reconciliation/artifact-catalog.json) (historical input `build-results.json`; instance retained privately).
Labels requiring an approved new Git revision were not fabricated.

Frontend command from the clean export:

```sh
docker --config /tmp/cloudforge-3729-docker-cli buildx build \
  --builder default --no-cache --load --provenance=false --progress=plain \
  -f frontend/Dockerfile -t cloudforge-3729-frontend:local frontend
```

- Fresh `npm ci --ignore-scripts` added371 packages and reported0 audit findings.
- **Default Next16.4.5 Turbopack compiled successfully**, with TypeScript checking,
  page-data collection and **23/23 static pages**, then complete standalone/static
  copying into the final runner. No webpack switch, type-check bypass, custom
  Next config or local .env was used. Captured build/export output:
  [frontend-build-tail.txt](../reconciliation/artifact-catalog.json) (historical input `frontend-build-tail.txt`; instance retained privately).
- Project, infrastructure and deployment used the workflow's exact named context
  `service_identity=./services/service-identity`. Each native Go binary was
  extracted from its actual image entrypoint; all **6+13+6=25 SQL files** occur
  byte-for-byte in those binaries, including012/013. Source hashes/counts:
  [migration-artifacts.json](../reconciliation/artifact-catalog.json) (historical input `migration-artifacts.json`; instance retained privately).
- Both Python images installed hashed binary-only lockfiles successfully. Every
  packaged app file matched the clean source tree (61 files each), including
  AIOps database.py and FinOps policy/client modules. Both images passed pip check
  and native SSL/psycopg/service-identity imports without network or writeable root.
- The Postgres patched/scratch image built successfully, retaining USER70:70 and
  its native su-exec compatibility checks. All seven resulting images are
  linux/amd64 and retain their nonroot runtime users.

[Packaged artifacts](../reconciliation/artifact-catalog.json) (historical input `packaged-artifacts.json`; instance retained privately) records the three Go and two Python
checks. SQL bytes were checked in actual image binaries; the unchanged25-migration
execution/principal/lease/job proof from37.2.8 is carried forward, not re-audited.

## Runtime, CI and security checks

- **13 frontend assertions passed inside the pinned Node container**, with actual
  assertion names/counts, covering public-origin/CSRF, roles, service identity,
  deployment mode and durable-job polling. No host file-only success was counted.
- **11 targeted Python image-security/release-readiness contract tests passed.**
  No unchanged AWS/Terraform or broad service audit was repeated.
- The final standalone frontend served **GET /login HTTP200** as nextjs with a
  read-only root, no network, cap-dropALL, no-new-privileges,512Mi/1CPU and only
  /tmp writable. Required runtime URLs/session material were explicitly synthetic
  .invalid fixtures, never deployment inputs. Real CA/backend/auth acceptance
  remains unproven. [Runtime result](../reconciliation/artifact-catalog.json) (historical input `frontend-runtime.json`; instance retained privately).
- A negative smoke test without PROJECT_SERVICE_URL returned HTTP500 with the
  required-binding error. This is the existing fail-closed production guard,
  not an application build defect. Supplying the required fixture URL bindings
  fixed the test; no guard or authentication setting was weakened.
- **7/7 release-equivalent image scans passed**, HIGH/CRITICAL vulnerability,
  secret and misconfiguration settings, no ignore-unfixed waiver, Docker-only
  image source and no registry fallback. Zero findings at those severities.
  [Scan results](../reconciliation/artifact-catalog.json) (historical input `security-results.json`; instance retained privately).
- **7/7 additional image-configuration/secret scans passed**, zero HIGH/CRITICAL
  findings, including actual image configurations. Misconfiguration rules were
  Trivy0.76.2 embedded checks; no newer downloaded policy is claimed.
  [Image-config results](../reconciliation/artifact-catalog.json) (historical input `image-config-results.json`; instance retained privately).
- Trivy0.76.2 vulnerability DB was freshly downloaded from the public GHCR mirror:
  UpdatedAt **2026-11-22T12:38:44Z**, DownloadedAt **14:45:11Z**. No AWS account API
  was used. These results do not cover future advisories or substitute for the
  future hosted release scan. Runtime fixtures were removed; no cf3729 container
  remains. Only the seven named local build images and /tmp tool/results persist.

Initial artifact-probe retries corrected test assumptions only: project binary
lives at /app/project-service, and standalone runtime requires all production
service URLs. Final checks used image metadata and explicit synthetic bindings.
No image/application edits were needed. Whole-tree git diff whitespace check passes.

## Minimal clean-source release checklist

- [ ] Review dirty/untracked37.2.1–37.2.8 source and these results; include required
  source, migrations, scripts/tests and CI changes in a user-approved clean main
  commit. **No such commit/SHA was created here.** Confirm the built snapshot or
  rerun relevant checks if its source changes.
- [ ] On that independently approved SHA, run the existing protected seven-image
  workflow in a Buildx-capable clean builder. Keep exact Dockerfiles, locked
  dependencies, named contexts, normal TypeScript/security checks and current
  vulnerability DB. Separately authorize any commit/push, workflow dispatch and
  publication; none is implied by build GO.
- [ ] Preserve the exact scanned archives/SBOMs; after separately authorized
  publication collect actual registry digests and verify exact Cosign identity,
  issuer, SHA, workflow/ref/event, run/attempt and predicates for all seven images.
  Bind the37.2.8 independent policy/mapping only then. **Local image IDs in this
  report are not signed registry digests.** Historical run44886817455 images remain
  verified historical artifacts, stale for this dirty source; no repeated registry
  audit or claim that those images were unpublished.
- [ ] Keep real operator/IAM/secret/CA and account/deployment bindings blocked until
  supplied and verified. Carry forward37.2.7/37.2.8 live prerequisites without a
  new AWS audit. Do not enable deployment merely because local builds pass.

**Unchanged preview:** two fixed m6a.large workers, six services fixed2, one EFS
controller, serialized no-surge updates, maintenance-only migrations, all existing
Free-plan feature exclusions and fail-closed checks. **$105 cap/$29 reserve** and
existing85 accrued/49.89 remaining-credit stop controls remain; inherited97.03
five-day envelope is not a new quote or AWS-enforced cap. Actual capacity, account
eligibility, tax/credit coverage, target bindings and security acceptance remain
separate deployment gates.

**Changed files:** only this directory's README, build-results.json,
migration-artifacts.json, packaged-artifacts.json, frontend-runtime.json,
frontend-build-tail.txt, security-results.json, image-config-results.json and
validation.json. Application/workflow files are unchanged from37.2.8. Prior failed
build evidence is retained historically and superseded by this successful build.
