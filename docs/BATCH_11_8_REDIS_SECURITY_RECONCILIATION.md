> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Redis security reconciliation — 8.6.4 remains blocked

2026-11-26. **Acquisition is not authorized.** Corrected the prior claim that no fixed release existed for the three original CVEs. No version, registry, image permission, approval or gate was activated.

## Verified original fixes

| Original finding | CVE | First fixed release in8.6 |
|---|---|---|
| GHSA-93m2-935m-8rj3, unblock flow | CVE-2026-23479 | 8.6.3 |
| GHSA-c8h9-259x-jff4, RESTORE | CVE-2026-25243 | 8.6.3 |
| GHSA-8ghh-qpmp-7826, replica/Lua | CVE-2026-23631 | 8.6.3 |

[Redis's announcement](https://redis.io/blog/security-advisory-cve202623479-cve202625243-cve-2026-25588-cve202625589-cve-2026-23631/) and [8.6.3 release](https://github.com/redis/redis/releases/tag/8.6.3) identify the fixes. OSV's [23479](https://osv.dev/vulnerability/BIT-redis-2026-23479), [25243](https://osv.dev/vulnerability/BIT-redis-2026-25243) and [23631](https://osv.dev/vulnerability/BIT-redis-2026-23631) records explicitly mark8.6.3 fixed. Those fixed-release records supersede stale GitHub `TBD` fields; ambiguous “up to8.6.3” prose does not override an explicit fixed event. Original GitHub advisory fields remain preserved, not suppressed.

GitHub's exact8.6.3→8.6.4 comparison reports ahead23/behind0, with merge base equal to8.6.3 release commit `bd3b38d41070b478c58bc8b72d2af89cbccd1a40`. The8.6.4 source therefore inherits these original fixes. That is release ancestry plus vendor fixed-version evidence, not a runtime binary test.

## Why8.6.4 cannot be retained as secure

[Later official8.6 release notes](https://redis.io/docs/latest/operate/oss_and_stack/stack-with-enterprise/release-notes/redisce/redisos-8.6-release-notes/) identify additional fixes absent from8.6.4:

- 8.6.5: stream RESTORE shared-NACK memory safety correction.
- 8.6.6: blocked-client reprocessing, TLS pending-data memory safety, TLS certificate CN-NUL authentication bypass, ACL key checks and malformed-RDB handling.
- Additional module corrections appear in8.6.5/8.6.6. The exact amd64 build recipe enables modules; their active configuration is not assumed absent.

These are additional security corrections in related paths, not an assertion that the original three CVEs were reopened. No ACL/TLS/CNI workaround is substituted for fixed code.8.6.6 documents required follow-up fixes, but this review does **not** establish a supported, currently dependency-clean and publisher-verified replacement image. Per instruction, leave blocked rather than invent a safe upgrade.

## Exact image, provenance, license and dependencies

The freshly queried official Docker Hub candidate is unchanged:

- `docker.io/library/redis:8.6.4-alpine` index: `sha256:2cc044fc5a07c9b701f8f1255a309ae9ad7856e694ac03513bf3648c01e40763`.
- linux/amd64 manifest: `sha256:c64af41b8fc06a2d9b8fde812dd781aa157bed6fcf8ae1656ad4e79f3f9fc9b1`; compressed layers34,478,673 bytes. Runtime layers were not fetched.
- Official-images library commit `64ee04ef58c8a8f66b125dad2ccc4f62919cea75` maps this tag to Redis's build repository commit `0076c90a8028d29b25313f7272fa2d1245c3be76`, directory`alpine`. Digest-associated provenance names the same build context. Dockerfile and image config declare8.6.4 on Alpine3.23; the recipe pins the source archive checksum.
- Published SBOM and provenance payload hashes are `6002d6c56e100d256932a4df594457b3d46d354af3e837395c9457cfb599f98d` and `578b32cc0e2f339481f8e625463b944f3e45c5ee9d857913389bf97fa55263e0`. Descriptor hashes/sizes, subjects and source mapping were checked. This is content-addressed metadata consistency, **not independent publisher-signature verification**, reproducible build proof or complete image scanning.
- [Exact8.6.4 license text](https://github.com/redis/redis/blob/8.6.4/LICENSE.txt) offers RSALv2/SSPLv1/AGPLv3 alternatives. No license was selected. SBOM Redis license is`NOASSERTION`; transitive compliance remains open.
- The SBOM lists30 packages, including28 APK packages.21 deduplicated origin/version queries to OSV `Alpine:v3.23` returned **24 advisory matches**: OpenSSL15, musl1, util-linux6, zlib2. The [official Alpine security database](https://secdb.alpinelinux.org/v3.23/main.json) records corresponding later fixed-version entries. Exact queries, source-origin mapping and all IDs are preserved in the evidence. This is partial metadata vulnerability assessment, not24 confirmed reachable exploits or a full scanner result. Bundled Redis/modules require separate coverage. No empty query result proves the image clean.

The selected ECR mirror remains unverified: no AWS endpoint was queried and Docker Hub equivalence/registry replacement is not inferred. No upstream image was added to the acquisition objects or selected automatically. Known acquisition-byte accounting is unchanged.

## Shortest remaining path

1. **Redis:** choose an upstream-supported release containing the later fixes, then establish its exact current-base image, publisher trust, SBOM/advisory status and license. A fixed source version alone cannot clear image dependencies. If none meets those conditions, remain NO-GO; owner approval cannot waive them.
2. **Publisher:** independently enroll the existing chart key, pin actual Sigstore verification inputs and authenticate exact image/attestation subjects, source and release identities. Finish runtime image evidence. Do not trust a generic builder identity or self-sign an unauthenticated upstream image.
3. **Harness:** finish the existing current-patch proposal; do not silently use the older1.35.8 node or switch minors. The prior queried1.35.11 node tag was unavailable. A reviewed current-patch build/image remains necessary.
4. **Schemas:** after separately approved exact input quarantine, authenticate/render the pinned chart and CRDs, derive the separate strict extension with the existing generator, and review its output hashes before consumption. Keep the existing314-schema lock untouched. Acquisition approval and derived-output approval are distinct; neither substitutes for mandatory gates. No circular demand that an unacquired artifact already passed execution acceptance.

The existing hosted workflow still needs reviewed controller-stage wiring, retention and zero-cash runner entitlement before any later dispatch. No such implementation was added here.

## Changes and focused validation

Changed only:

- `ci/controller-acquisition.json`: corrected Redis blocker and pinned reconciliation-evidence reference; remains blocked.
- `deploy/readiness/controller-metadata-evidence.json`: added reconciliation reference; retained prior raw advisory fields.
- `deploy/readiness/redis-security-reconciliation.json`: exact verified metadata, fix distinctions, provenance/license and dependency results.
- `docs/BATCH_11_8_REDIS_SECURITY_RECONCILIATION.md`: this report.
- A short superseding Redis notice in `docs/BATCH_11_8_CONTROLLER_ACQUISITION_LOCK.md`.

Focused validations verify vendor/OSV fixed events, source ancestry, descriptor/config/attestation hashes and subjects, official build mapping, license text, raw-data accounting and blocked-lock behavior. **25 focused tooling tests passed**; the result is recorded in `/tmp/redis-security-focused-tests.log`; raw metadata remains `/tmp/redis-security-metadata`, with response hashes in the evidence. `git diff --check` passed. No image pulls, runtime layers, bulk downloads, AWS calls, dispatch, provisioning, gate changes, waivers, commits or pushes. Credentials and all four capabilities are unchanged. Stop for review.
