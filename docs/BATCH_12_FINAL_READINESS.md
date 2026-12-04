> **Recovered historical implementation record — not current authorization.**
> This record describes its original batch and source, not the current release.
> Past pass/fail observations, account facts, costs, approvals and run IDs have not
> been revalidated by this reconciliation. Private identifiers are redacted.
> Follow the current protected workflows and [functional reconciliation](FUNCTIONAL_RECONCILIATION.md)
> before any operation. No previous approval transfers to a new source/run.

# Batch 12 final deployment readiness

**NO-GO.** Preserve the nine signed images from run 46238320999, source `763c55cf00e611ce05a3b8b23aee148aebc9adfb`, contract SHA256 `c62203ae8e9ca42aff7eb5c1656f7c06e7f6804bee186abf5cb9fc17291f92d7`. This report is local to avoid changing the PR merge revision.

## PR #66 and credential closure

GitHub still advertises synthetic merge SHA `31949615bd313f88ec6fff56c71a605bbcc3617d`. The hosted Security attempt's redacted history report contains six catalogued findings with no missing catalog entries. Raw report SHA256 `6c1c971cc22698bba7d091a4f2ef0ddf88e2bae8d1a2dd2a2309c9d7f497f7b6`. Canonical records SHA256 `dab4d6af9e2bd89f3ecbe741b6e4219381a98c1104d1acdfae2080c884d1dc01`. A fresh detached local scan at that same SHA also matched GL-1 through GL-6 with no missing entries. Local raw SHA256 is `a04c9cdb1f7950405ad8af13d416a3e19a70d0ce37342ca7019a674ee19454fb` and canonical records SHA256 is `af74ad4c0b0b042bcf257f4e7fd778a6a7b5b7b6edcd4d7de0d1989c4be5db5a`. The local records differ from the hosted byte-level evidence. Use the hosted artifact when binding a hosted receipt. GL-1 through GL-4 require the owner-signed attestation. The owner-only attestation requires the enrolled signer, prior canonical statement and rotation evidence. Both workflows resolve the same repository-wide policy and secret, each bound to one source SHA. Installing a PR closure in those slots would displace the main closure. A separately scoped delivery path that leaves main intact is required before rerunning failed checks. A PR workflow edit changes the target synthetic SHA. No signer was impersonated, and no workflow, closure setting or failed check was changed. PR SonarCloud passed previously. The main release security rating was C against A required.

## Capacity

| Scenario | CPU requests | Guaranteed Flex CPU after modeled 70m/node reservation |
| --- | ---: | ---: |
| Three workers, steady | 4,910m | 2,190m |
| Three workers, serialized rollout | 5,160m | 2,190m |
| Three workers, migration overlap | 5,110m | 2,190m |
| Two surviving workers, steady rescheduled | 4,620m | 1,460m |

The degraded case also exceeds the two-node nominal 3,860m before testing placement. Three workers have 81 modeled pod IP slots and 87 total pod slots. Steady and rollout need 45 and 46 pods respectively. Per-node/AZ placement, warm ENI reservations and storage attachment still require validation. Workers plus one 2-vCPU tenant use the entire 8-vCPU quota.

A sequential demonstration can avoid overlapping rollout and migration and may defer the 200m drift job, 100m dashboard and 125m Argo standby budget if owners accept the resulting service constraints. Even removing all 425m leaves 4,485m. The modeled fixed system/controller subtotal alone is 2,710m with three nodes. Preserve project/identity, infrastructure inventory, deployment/rollouts, FinOps, and AIOps along with their data, telemetry and security dependencies. No request reduction or scale-to-zero configuration has earned approval. The smallest viable configuration is unproven.

A standard public GitHub-hosted Ubuntu AMD64 runner pulled the exact RAG digest `sha256:64fd23e65715091de3bd6aace8fcb587aa04bddfd8443eceb7d4a3185e57dd43` and matched its image config ID to the hash-verified release contract. The offline fixture used 0.8 CPU and 1 GiB per container. Configuration initialization took 16–17 ms. This timing excludes HTTP readiness and model warmup.

| Phase | CPU seconds | Throttled periods / seconds | cgroup peak | Retrieval p95 | Result |
| --- | ---: | ---: | ---: | ---: | --- |
| One process, 25 queries | 2.85 | 36 / 1.15 | 298 MiB | 97.6 ms | Pass |
| Overlap, old process | 2.86 | 36 / 1.08 | 297 MiB | 99.0 ms | Pass |
| Overlap, new process | 2.90 | 36 / 1.16 | 298 MiB | 100.8 ms | Pass |

The overlap launched two containers one second apart. It models process overlap without testing deployment APIs or Kubernetes rollout behavior. The initial two-initializer test returned ValueError in one worker. In the corrected two-worker test with one warmed index, **49 of 50 queries were rejected by the encoder capacity guard** and the single success took 88.6 ms. It used 0.772 CPU seconds, had 10 throttled periods (0.671 seconds), and peaked at 294 MiB cgroup memory. The runner job succeeded in recording results. CPU throttling and encoder admission rejections are separate observations. [Concurrent fixture run](https://github.com/sufiyannadeem/cloudforge-ai/actions/runs/46257777818) · [Hosted fixture run](https://github.com/sufiyannadeem/cloudforge-ai/actions/runs/46257598756)

The other eight images and the end-to-end four-capability workload were not benchmarked in this turn. The required complete benchmark should use the signed AMD64 images, exact controller locks and synthetic local database, GitOps and tenant fixtures. Record cold readiness, operation latency/errors for inventory, deployment and rollback, FinOps and AIOps, and overlapping operations with the same limits and startup ordering as the reviewed render. Collect cgroup CPU usage, throttled periods/time, memory peak, exits and OOM for each service. Runner benchmarks cannot establish Flex sustained behavior, EKS networking, placement or drain recovery.

## Baseline and release impact

The clean PR commit `f273beac21e4e7632cd1043611afae13e7b87e73` changes only the deployment-service image build context. The Swagger CSS/JS integrity changes are embedded by `services/deployment-service/docs/docs.go`, so shipping them requires a newly signed **deployment-service** image. The docs and sizing example are deployment inputs only. No digest was rewritten.

The original checkout's local overlay stays review-only. Its HTTPS NodePort render invokes `/app/tls-relay.mjs`, which requires the local frontend build change. Its RDS IAM bindings and database startup changes touch project, infrastructure, deployment, FinOps and AIOps runtime sources, including the shared Go identity context. Adopting those code changes requires new signed frontend, project-service, infrastructure-service, deployment-service, finops-service and AIOps image outputs. Both AIOps server build contexts consume that application tree, so review both `aiops-service` and `aiops-rag` if both are published from the overlay. The local inference Dockerfile differs too, but inference is disabled in the portfolio profile. Keep its existing digest unless shipping that new build. Keep the signed Postgres digest and exclude the local libxml2 downgrade. The overlay's auxiliary security-runtime and controller images require independent pinned evidence before use. Freeze the exact reviewed manifest and infrastructure commits before rendering an exact candidate. No source was merged or release republished.

## Deployment and billing gates

Use the saved-plan procedure in [the deployment decision](reconciliation/artifact-catalog.json) (historical input `BATCH_12_DEPLOYMENT_DECISION.md`; instance retained privately). Owner must supply the private operator role and reachable SG/DNS route, the same-region protected ALB log bucket, validated ACM hostname/SNI and external DNS, scoped ESO/IRSA and RDS verified-CA bindings, and pinned GitOps/controller manifests. Keep secret values outside Git, plans and reports. The absolute deadline is first billable resource plus the approved window, with teardown starting six hours before it.

The last verified Free Plan balance was $194.53, yielding $144.53 before other commitments after the $50 reserve. Expected 24/48/96h costs including teardown are $32.89/$49.78/$83.55. RDS stress plus illustrative 18% tax is $43.06/$67.23/$115.58. Confirm FREE/ACTIVE, actual unbilled usage, expiry and applicability of each credit to exact features, and zero payable including tax and external obligations. No account change, provisioning, Terraform apply or paid API is authorized.
