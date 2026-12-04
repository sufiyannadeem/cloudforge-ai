> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Controller lock outcome — blocked, not an acquisition authorization

Redis correction: [the targeted reconciliation](BATCH_11_8_REDIS_SECURITY_RECONCILIATION.md) verifies8.6.3 fixed the original three CVEs.8.6.4 remains blocked for later security fixes and dependency matches; the earlier “no fixed version” reasoning and review-only lock hash below are historical.

2026-11-26. Completed targeted official release/advisory/registry metadata queries and the bounded hosted-tooling extension. **A complete safe acquisition lock cannot currently be issued.** `ci/controller-acquisition.json` is a55-object blocked candidate, not executable approval. `deploy/readiness/controller-metadata-evidence.json` preserves exact response hashes, source/manifest digests, advisory ranges and verification limitations; raw query responses remain in `/tmp/controller-metadata`. Existing acquisition lock remains byte-identical.

## Version/security decisions

- **Argo CD3.6.3/chart10.20.0:** official releases confirmed. The current minor is within upstream's last-three-minors support policy. Reviewed25 published Go-v3 advisory ranges:19 standard ranges and6 explicitly reviewed older-version prose ranges do not include3.6.3. This does not prove container dependencies or unpublished issues are clear; actual immutable-image scans remain mandatory. Official tested-version matrix includes Kubernetes1.35 for Argo CD3.6. The chart's release includes the unused-token-mount correction. Retain these as candidates, not production-ready images.
- **Rollouts1.10.2:** official release and source commit confirmed; release explicitly reports a security correction. Published repository advisory endpoint returned an empty list; no formal long-term-support guarantee or vulnerability-free claim follows. Existing upstream CI evidence includes1.35.1+k3s1; no actual controller/admission compatibility acceptance exists.
- **Redis8.6.4: blocked.** Official advisories GHSA-c8h9-259x-jff4 (RESTORE RCE, affected All/patched TBD), GHSA-93m2-935m-8rj3 (client-unblock RCE, >=7.2/patched TBD) and conditional replica/Lua GHSA-8ghh-qpmp-7826 remain unresolved. Release notes do not establish fixes for these records. Require authoritative exact fixed-version/commit evidence and scans before proposing a replacement; do not invent a safe upgrade, substitute ACL/TLS mitigations for closure or accept the risk. Redis license alternatives still require an actual compliance selection. The selected ECR mirror was not queried because AWS calls are prohibited; Docker Hub upstream metadata is an explicitly unselected alternative, not proven mirror equivalence.
- **Harness upgrade proposal, not activated:** kind0.33.0 includes critical dependency updates; do not retain0.31 solely because it defaults to1.35.0. Official kind0.33 metadata supplies node1.35.8; Kubernetes currently lists1.35.11. The queried kind1.35.11 tag returned404. The pinned1.35.8 node below supports size/compatibility planning only, not secure approval. A current-patch image/build source and matching schema/tool patch decisions require separate review. No minor-version switch or local cluster occurred.

Official sources: [Argo CD security/support](https://github.com/argoproj/argo-cd/security), [tested Kubernetes versions](https://argo-cd.readthedocs.io/en/stable/operator-manual/tested-kubernetes-versions/), [Rollouts1.10.2](https://github.com/argoproj/argo-rollouts/releases/tag/v1.10.2), [Redis RESTORE advisory](https://github.com/redis/redis/security/advisories/GHSA-c8h9-259x-jff4), [client-unblock advisory](https://github.com/redis/redis/security/advisories/GHSA-93m2-935m-8rj3), [kind0.33](https://github.com/kubernetes-sigs/kind/releases/tag/v0.33.0), [Kubernetes patch releases](https://kubernetes.io/releases/patch-releases/).

## Newly resolved exact pins and sizes

All hashes below are SHA256; OCI platform digests bind linux/amd64. Manifest hashes/descriptor sizes were checked; image layers were **not** fetched.

| Input | Digest | Bytes |
|---|---|---:|
| Argo CD amd64 manifest | `2d1a0b9389ad3a74283b2ac56bc5b3fb0803173512a2481970ca879844271ebd` | 3,436 |
| Argo CD compressed layers | Per-layer pins in candidate lock | 231,113,231 |
| Rollouts amd64 manifest | `68d033e796cbd685f70b0d2e4b638b0b987d451012ef921a6532c316f4321307` | 3,127 |
| Rollouts compressed layers | Per-layer pins in candidate lock | 53,487,664 |
| Rollouts released install.yaml | `b8280994791eaee7eb91c8b84450efcc6e0292fca5aafc18c1b0ebc5d18dbefe` | 3,048,424 |
| AnalysisRun CRD source | `bd5fc4bdabe5fb4e7655bdd5e670244bad5d1757aa52f729a193a5fa6e6a729a` | 658,940 |
| Argo Application CRD template | `7606c959ecac762240d3bee443d0479ceafb4587e5ce91b52f65a534f92acd34` | 416,809 |
| Argo AppProject CRD template | `d7481d9dcd2dac6834a00fd16f12d10c700336f5cbd8bf51daf72188520d54b1` | 19,761 |
| Proposed kind0.33 linux/amd64 binary | `aee6151561422756b764a4ae28e7f44cda5af5a9eead3cc9985112b1de8d8e0d` | 10,530,942 |
| Proposed kind node1.35.8 amd64 manifest | `0c58cebbb66d7fa5fd497235dfae1e4e722ff84104e24a6f736ce8cd607cbe7c` | 753 |
| Proposed node compressed layers | Per-layer pins in candidate lock | 378,232,252 |

The existing chart/archive/provenance and tool hashes remain unchanged. HEAD metadata resolved Helm archive17,455,024 bytes and kubectl58,597,560 bytes. The exact existing Kubernetes OpenAPI source is3,846,687 bytes; its locked SHA256 was verified against the bounded official source text. Extra bundled ClusterAnalysisTemplate/Experiment CRD source hashes/sizes were resolved for inspection, not runtime enablement. No additional Rollouts Helm chart is necessary for the chosen immutable install/source path.

**Important source/release distinction:** the commit-pinned Rollouts source install has SHA256 `be25242c55bab7650e0b845da11dbce811f7427deae367e224435e0d766ebe5a`,3,048,423 bytes, and contains `quay.io/argoproj/argo-rollouts:latest`. It is not the released install asset above. Never deploy that tag. Future quarantine must inspect the actual release asset, then bind the approved digest/render and full RBAC. No unreviewed text substitution or upstream default grants are authorized.

**Known deduplicated candidate subtotal:765,172,385 bytes (729.73MiB). Full total: UNKNOWN.** This subtotal includes the proposed harness, index/platform/config objects, controller layers, selected source inputs and existing Helm/kubectl/kubeconform archives; it is not just image-layer size. Missing selected Redis/runtime images, publisher material, final strict-schema extension and actual fixture graph prevent a complete acquisition size. The unselected upstream Redis image has34,478,673 compressed layer bytes; do not silently add it as the selected ECR image. No compression-to-runtime disk-size assumption is used.

## Publisher and schema verification status

Chart archive/provenance SHA256s and publisher fingerprint metadata are confirmed through official release metadata. A guessed public-key repository path returned404; no trusted key bytes or trust enrollment was invented. `helm verify` must use independently approved exact key material. The existing original fingerprint fields/values are untouched.

Argo documents keyless image verification and SLSA provenance. Registry referrers were empty for queried platform subjects; legacy standalone `.sig` queries returned404 for Argo, but index `.att` metadata exists. Rollouts index `.sig` and `.att` descriptors exist. The signature certificate metadata names the exact Rollouts release workflow; both attestation descriptors name the SLSA generator. Those certificates/metadata are **unverified**, not trusted identities. A generic SLSA-generator identity is insufficient: bind subject index, amd64 membership, source repository/commit/tag, builder parameters, issuer, trusted chain/transparency/provenance and expiry. Missing legacy tags do not prove all signatures absent. No private trust root, signer identity or successful verification was fabricated.

AnalysisRun and Argo CRD source inputs now have hashes, but **final rendered CRD/schema extension hashes remain pending**. Argo files are Helm templates with metadata conditionals; raw-template hashing is not full-chart rendering or a strict-schema proof. The existing314-schema bundle/hash stays unchanged. Future approved quarantine must derive a separate complete extension with the existing strict generator, pin its inventory and verify every enabled served version/subresource with kubeconform. No permissive schema/stub or skip-missing mode was introduced.

## Implemented bounded acquisition extension

`acquire-integration-inputs.py` adds `controllers-plan` and `controllers-quarantine` modes after the existing native lock/approval checks. `controller-acquisition.py` additionally requires:

- Exact checked-in controller lock hash and separate protected `CI_CONTROLLER_ACQUISITION_APPROVED` / `CI_CONTROLLER_ACQUISITION_LOCK_SHA256` controls; hosted CI only. Current blocked status, blockers and null verification-material hashes deny even if approval flags are supplied.
- Fixed HTTPS host/path allowlists; source URLs require commit IDs, registry objects require digest addresses; no floating tags, arbitrary ports, ambient proxy or registry credential store. Anonymous Docker Hub tokens are memory-only and scoped to exact approved public repositories; Authorization is stripped on redirects.
- At most256 records,300MiB/object,2GiB unique total, exact hash/byte equality, per-object/deployment-stage deadlines, exclusive private quarantine under RUNNER_TEMP and no symlinks/overwrite. Failure leaves no success receipt.
- **No extraction, asset execution, Docker daemon/image import, PATH/GITHUB_ENV export, publication or permission activation.** Output explicitly says `publisher_authenticated=false`/`execution_allowed=false`. Checksum quarantine is not upstream publisher authentication. Original publisher checks, scans, schemas and all mandatory release gates remain required; no JSON status flag promotes content.

The existing workflow is unchanged: adding executable controller steps/receipt retention and a full API-test job needs a reviewed integration after blockers close. No dispatch or alternate workflow was supplied. Redirects/auth/verification paths not yet proven for actual layers may fail closed; no live-acquisition success is claimed.

## Runner plan and owner sequence

Proposed test harness: one ephemeral hosted ubuntu24.04/linux-amd64 job, isolated disposable Docker daemon, exact approved kind/node images, no application/cloud credentials, synthetic test identities only, no reusable privileged self-hosted runner. Candidate stage estimate25–40runner-minutes,45minute cap including5minutes cleanup, **unmeasured**. This is for the proposed controller/API stage, not the full existing multi-job release workflow. Actual graph/throughput/retries and final images may change it. Zero out-of-pocket requires verified public/included runner entitlement; no billable overage is authorized. AWS credits/$50 reserve remain untouched. No hosted API cluster ran.

1. Resolve Redis advisory/fixed-version evidence and license; if no genuinely secure supported choice exists, remain NO-GO. Owner consent cannot waive the vulnerabilities.
2. Review a current-patch harness/node/schema/tool proposal separately; the older node cannot become approved by changing a flag.
3. Independently establish exact publisher trust/signature/provenance and runtime/source/build inputs; finish all missing pins/size accounting and rendered schema/controller graphs.
4. Review the tooling and future existing-workflow integration/retention/cleanup; verify zero-cash runner entitlement. Only after all blockers close, compute a **new complete** controller-lock hash and approve it plus the unchanged base lock through the protected environment. Do not approve the current blocked hash for execution.
5. Under later explicit dispatch authorization, acquire into quarantine, verify original publisher evidence, scan without suppression, render strict schemas, then run adversarial hosted API lifecycle tests. Successful quarantine alone cannot enable controller writes or remove shared application credentials. Enterprise independence and separate portfolio authorization remain unchanged.

## Focused validation and exact changes

**32 focused tests passed** (`tests/test_controller_acquisition.py` plus existing `tests/test_second_hosted_verification.py`). Coverage includes approval/hash/hosted gating, incomplete pins/materials, URL/redirect/token isolation, exact-size/hash rejection, private/no-overwrite quarantine, missing-success-receipt failures, duplicate JSON/object handling and aggregate byte budgets. Tests use synthetic in-memory streams; no live artifact acquisition was attempted. `git diff --check` passed.

Changed/added only in this turn:

- `scripts/ci/acquire-integration-inputs.py`
- `scripts/ci/controller-acquisition.py`
- `ci/controller-acquisition.json`
- `deploy/readiness/controller-metadata-evidence.json`
- `tests/test_controller_acquisition.py`
- `docs/BATCH_11_8_CONTROLLER_ACQUISITION_LOCK.md`
- A superseding pointer in `docs/BATCH_11_8_CONTROLLER_ACQUISITION_READINESS.md`.

No complete approved-lock hash is issued. The blocked candidate's review-only byte hash is `f191e5c71e83668493139d8a22216f5c1cedf5bb2a61cf90d167892f4e519aa7`; it is not an acquisition authorization. Original base lock remains `8f73972d01681d32e3c3e817fc176dc15b19bb93893da1bfab8578fa2846759e`. No archives, executable binaries or image layers were downloaded; only bounded official metadata/verification descriptors and selected source text. No AWS calls, local cluster, workflow dispatch, provisioning, credentials/permissions/gates/scanner waivers, commits or pushes. Stop for review.
