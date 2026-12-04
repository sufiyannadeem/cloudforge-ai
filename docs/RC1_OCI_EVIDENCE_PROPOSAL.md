> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# RC1 durable OCI evidence implementation proposal — NOT ACTIVATED

This is a concrete implementation plan, not upload authorization. No registry
client was installed, registry contacted, permissions changed or package uploaded.
ORAS 1.3 CLI syntax is based on the official documentation linked below; release
binary/source pin and SHA256 must be reviewed before adding it to acquisition.
Do not invent a checksum or acquire it during this batch.

## Objects and trust graph

Use two private packages under the existing owner, subject to explicit visibility,
license, storage/billing and repository-access review:

- `ghcr.io/sufiyannadeem/cloudforge-ai-semantic-candidate`: original approved tar.gz,
  configuration/provenance review metadata and signed inventory; artifact type
  `application/vnd.cloudforge.semantic-candidate.v1`.
- `ghcr.io/sufiyannadeem/cloudforge-ai-release-evidence`: canonical release contract,
  Sigstore contract bundle, nine raw scan reports and SBOMs, per-image provenance,
  semantic binding and verification reports, exact candidate descriptor receipt and
  canonical file inventory; artifact type `application/vnd.cloudforge.release-evidence.v1`.

Nine image repositories remain those selected by release-images.py. No model,
corpus or wheelhouse goes into the inference image. Neither evidence package may
be public by default, even if this RC1 candidate corpus is synthetic.

Candidate SHA256 is the approved `042eb86edbc7fa036ef81aea8cacf5ed2d4d396ff98cca05b528730d84566aa9`.
OCI descriptor digest is a DIFFERENT value: compute and record it only after actual
publication. Tags `candidate-<archive-sha>` and `release-<source>-<run>-<attempt>`
are human discovery aids; consumers must use repository@sha256:... exclusively.
Never treat a tag spelling, existence or successful pull as authorization.

Inventory entries: exact relative filename, byte size and SHA256; sorted canonical
JSON. Reject duplicate paths, absolute paths, links, traversal, unknown files,
unsupported media types and expansion beyond the reviewed budgets. Do not include
secrets, DSNs, credentials, environment dumps or production runbook content.
Candidate hash binds original archive, including all 49 offline wheels. Inventory
excludes itself and the external OCI manifest to avoid circular hashes. Registry
manifest digest and its signature authenticate the entire inventory/layer set.

The release contract contains image digests and artifact hashes; evidence package
contains that contract, never its own final package digest. A separate receipt,
created AFTER push, records package digest, contract SHA256, archive SHA256, source,
workflow/run/attempt and signature verification. Independent release approval binds
that receipt/package digest. This avoids making a contract contain its own digest.
Preparation source and release source are separate explicit identities; never
rewrite original provenance to the newer source or infer production corpus approval.

## Least-privilege implementation jobs

1. Read-only preparation/verification: contents:read, packages:read only when
   authenticated retrieval is needed; no OIDC, write token, production secrets or AWS.
2. Candidate bootstrap publication: separately authorized, independently reviewed
   protected environment, exact archive hash/preparation evidence, contents:read,
   packages:write limited by package/repository ACL, id-token:write only for signing.
   No workflow-repository, settings, environment or cloud write permissions. Candidate
   persistence does not need to wait for a release image build: seed the EXISTING
   approved candidate first, then enable digest-bound retrieval as separately reviewed
   source work. It does not bypass failed scans or authorize a release.
3. Release evidence publisher: existing independently reviewed publication boundary;
   require all nine builds/scans, mandatory exact-source PostgreSQL/semantic evidence
   and every existing CI/security protection. Use exact source/run/attempt, no skipped
   gates. If KSV-0056 blocks the path, stop: this proposal grants no waiver. Publish
   evidence only after image/contract signature checks; verify it again by digest.
4. Restorer: read:packages only, no publish/delete, no OIDC or deployment credentials.
   For clean machines, a separately approved classic token needs only read:packages
   plus actual package read access; send credentials via stdin and private ephemeral
   auth config, never command args/logs/artifacts. Do not introduce broad repo scope
   automatically. Review GitHub's supported credential options at implementation time.

`packages:write` is not per-package scoping on its own: package ACL and granted
repository access must be read back. Workflows that create/manage packages may
receive package admin authority, including deletion ability. Do NOT claim token
permissions alone prohibit deletion. Avoid unnecessary package admin grants; audit
actual authority. If current GitHub primitives cannot remove that residual power,
record it and require an independently controlled backup before production approval.
No new settings or grants are applied here. Rotation/revocation are separate owner
operations. No delete API is used in publication or restore tooling.

## Proposed upload implementation

Implement an explicit protected-job command using a reviewed, checksum-pinned ORAS
binary. Build a fresh private staging directory, reject unexpected files, validate
inventory and all signatures locally, then permit only two exact package names,
TLS registry ghcr.io, expected owner and immutable digest output. No shell-evaluated
paths from artifact metadata; no `--insecure`, symlink, overwrite or fallback options.

The implementation should invoke subprocess argument arrays equivalent to:

```text
oras push --artifact-type application/vnd.cloudforge.semantic-candidate.v1 \
  --export-manifest candidate-oci-manifest.json \
  ghcr.io/sufiyannadeem/cloudforge-ai-semantic-candidate:candidate-<archive-sha> \
  semantic-candidate.tar.gz:application/gzip \
  inventory.json:application/json
```

Compute SHA256 of the exact exported manifest bytes, then retrieve that manifest
by expected repository@digest and require byte/hash equality. Sign the immutable
reference using the protected GitHub OIDC identity; attest archive/inventory/source/
run hashes and verify all claims. Publish evidence similarly with explicit allowed
files/media types. No metadata URI may trigger an arbitrary network fetch. A partial
upload or failed signing produces NO successful receipt or release authorization;
orphaned content is not a usable release. Retry must verify the same immutable
payload and retain run/attempt identities, never silently reuse another attempt.

This proposal requires an actual GHCR compatibility test for custom artifact media
and signatures/referrers before relying on it. No success is assumed. Existing
Actions artifacts are transfer caches only; never the archive of record.

## Proposed retrieval and clean-machine acceptance

Start with empty cache and no source artifacts on a separate isolated machine;
install only separately approved/pinned lightweight tools and trusted verifier source.
Operator supplies the independently approved evidence package digest, exact contract
SHA256, release SHA/run/attempt, and candidate descriptor/hash. These values must not
come solely from the downloaded package. Verify the registry signature/attestation
with exact repository/workflow/ref/event/source constraints FIRST, fetch the exact
OCI manifest by digest, enforce allowed descriptor media/size/path inventory, then
pull into a new private directory. No archive or code execution before verification.

Verify inventory hashes, contract hash and detached signature with
`release-images.py --contract-file ... --contract-bundle ... --contract-sha256 ...`
plus trusted --repository/--revision/--run-id/--run-attempt. Verify all nine immutable
image signatures and predicates, raw scan/SBOM hashes and mandatory gate evidence.
Fetch candidate only by its separately approved descriptor, check its archive SHA,
then use package-semantic-release.py to verify original source/acquisition/components.
Corrupt/missing/unauthorized/expired/revoked/unsupported evidence is a hard failure.
A signature proves authenticity, not current risk acceptance or deployment approval.

Pull the nine exact image digests in a separately authorized restore drill; repeat
network-disabled, read-only UID/GID 10001 semantic startup/quality under the reviewed
resource limits. Verify no model/dependency downloads, provider disabled and isolated
inference manifest has no corpus/semantic mounts or execution authority. Render all
app/migration references and the separately reviewed inference overlay bindings;
reject placeholders, tags or consumer/digest disagreement. Do not apply to Kubernetes
as part of evidence retrieval. Current independent execution denial remains intact.

Adversarial restore cases required before activation: wrong package/repository/digest,
changed contract/SBOM/scan/model/index/wheel, wrong signer/source/run, extra layer or
traversal/link, missing package, denied credentials, moved tag, deleted signature,
replayed approval and revoked evidence. Each must fail, never mark an unreachable
registry as PASS. Compare a completed restore inventory to the reviewed receipt.

Keep active plus two rollback releases >=90 days and audit/security/approval evidence
one year; preserve every referenced candidate/layer/signature. Enforce reference-aware
cleanup with independent deletion review and tested backup. For rollback, restore
an explicitly approved older contract with its matching trusted verifier/acquisition
policy and fresh independent authorization; do not relax current RC1 pins globally.
Check database migration compatibility and backup recovery first. No auto-downgrade
or automatic database reversal. GHCR deletion/availability risk remains until a
separately approved independent backup exists.

Official references: [ORAS push](https://oras.land/docs/commands/oras_push/),
[manifest fetch](https://oras.land/docs/1.3/commands/oras_manifest_fetch/),
[pull](https://oras.land/docs/how_to_guides/pushing_and_pulling/),
[GitHub package permissions](https://docs.github.com/en/packages/learn-github-packages/about-permissions-for-github-packages).
