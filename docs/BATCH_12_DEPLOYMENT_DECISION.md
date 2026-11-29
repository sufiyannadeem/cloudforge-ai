# Batch 12 deployment decision

**NO-GO.** The published signed deployment baseline remains the nine image digests in the immutable release contract for `main` `763c55cf00e611ce05a3b8b23aee148aebc9adfb` (run `46238320999`, contract SHA-256 `c62203ae8e9ca42aff7eb5c1656f7c06e7f6804bee186abf5cb9fc17291f92d7`). Batch 12 source fixes do not retroactively alter those previously signed image bytes or cover the new source revision.

## Verified Batch 12 fixes

- **Bounded RAG concurrency (`services/aiops-service/app/sentence_embeddings.py`, `services/aiops-service/app/test_production_rag.py`)**: Replaced non-blocking encoder lock acquisition (`acquire(blocking=False)`) with bounded lock waiting (`_LOCK_WAIT_SECONDS = 5.0`), preserving Uvicorn `limit_concurrency=16` admission control, `--read-only`, non-root `10001:10001`, `--network none`, `--memory 1g`, `--cpus 1`, and zero `retrieval_status='unavailable'` failures across admitted sequential, 16-parallel, and 50-burst tests (peak RSS `375.15 MiB`).
- **Swagger UI SRI pin (`services/deployment-service/docs/index.html`)**: Pinned `swagger-ui-dist@5.36.0` CSS and bundle assets with `integrity="sha384-..."` and `crossorigin="anonymous"`.
- **PR-scoped Gitleaks closure separation (`scripts/ci/evaluate-gitleaks-gate.py`, `.github/workflows/ci.yml`, `.github/workflows/security.yml`, `.github/workflows/pr-gitleaks-verifier.yml`)**: Separated SHA-bound PR closures (`vars.GITLEAKS_PR_SOLO_CLOSURES_JSON`, zero secrets exposed on `pull_request`, `< 24h` TTL) from `main`'s closure (`vars.GITLEAKS_SOLO_POLICY_JSON` / `secrets.GITLEAKS_SOLO_CLOSURE_JSON`), with trusted `main`-side `workflow_run` verification.

## Final release rebuild requirements

Under the existing single-SHA immutable release policy (`scripts/release-images.py` / `.github/workflows/release-images.yml`):

1. **Images with modified source inputs (3 of 9)**:
   - `deployment-service`: `services/deployment-service/docs/docs.go` embeds `index.html` via `//go:embed openapi.yaml index.html`, modifying the compiled Go binary.
   - `aiops-service` and `aiops-rag`: `services/aiops-service/Dockerfile` and `Dockerfile.rag` copy `app/` including `sentence_embeddings.py`.
2. **Images with unchanged source inputs (6 of 9)**:
   - `frontend`, `finops-service`, `infrastructure-service`, `prometheus-exporter`, `aiops-inference` (`Dockerfile.inference` copies an explicit file list excluding `sentence_embeddings.py`), and `postgresql` have zero Batch 12 source delta.
3. **Contract constraint**: `scripts/release-images.py` (`verify_manifest`) binds all nine image digests and signed provenance statements (`source_sha`, `run_id`, `run_attempt`) to one exact `main` commit SHA. Never relabel prior `763c55cf` image digests as covering Batch 12 source; a full single-SHA release build/attestation run (or an explicit owner-approved policy update for digest pinning) is required after merge before deployment.

## Capacity and evidence

A local Docker cache comparison found zero exact matches for the nine signed image content IDs. Three read-only samples of the existing development stack were mostly idle and used different image builds. Peak CPU and memory across the samples were frontend 0.00%/95.95 MiB, FinOps 0.33%/74.64 MiB, Prometheus 0.10%/116.10 MiB, AIOps 0.31%/66.10 MiB, infrastructure 0.05%/10.45 MiB, deployment 0.24%/13.58 MiB and PostgreSQL 0.23%/55.76 MiB. Historical ONNX RSS was 317.70 MiB, and patched RAG container parallel test peak RSS was 375.15 MiB. These observations cannot justify arbitrary request downsizing.

The 8-vCPU Ireland standard quota fits three 2-vCPU workers and one tenant. Three `m7i-flex.large` workers provide only a 2,400m aggregate CPU baseline before node reservations versus 4,910m steady and 5,160m serialized rollout requests. `c7i-flex.large` has the same 2,400m CPU floor and half the memory; Free Tier non-Flex T instances are burstable with 1–2 GiB RAM; AMD64 contracts exclude Graviton without multi-arch proof; fixed-performance `m6a`/`m7i` candidates are outside the documented eligible list; and raising quota from 8 to 10 vCPU (4 workers) still yields only a 3,200m Flex CPU floor versus 5,200m steady demand. Status remains **NO-GO**.

## Cost and account owner confirmations

The three-worker model remains a pricing sensitivity for a blocked candidate. It includes $10 contingency and $6 teardown allowance in each window, plus RDS CPU surplus in stress. All values are USD. The last column assumes full offset, including the tax sensitivity, solely to show reserve arithmetic.

| Billable window | Expected incl. teardown | RDS stress before tax | Stress with 18% tax | Credits left |
| --- | ---: | ---: | ---: | ---: |
| 24h | 32.89 | 36.49 | 43.06 | 151.47 |
| 48h | 49.78 | 56.98 | 67.23 | 127.30 |
| 96h | 83.55 | 97.95 | 115.58 | 78.95 |

The recorded $194.53 balance leaves $144.53 before other commitments after protecting $50. Confirm FREE/ACTIVE plan, credit expiry beyond teardown, exact line-item coverage, tax treatment / **$0 payable**, Ireland Service Quota `L-1216C47A` if inquired, and external DNS/registry **$0** cost before any deployment approval.

## Reproducible saved plan

1. Approve and merge clean Batch 12 source, then complete the immutable single-SHA release workflow to obtain signed nine-image digests for the new `main` SHA.
2. Bind only real owner-approved IAM role, existing VPC-connected operator SG, dedicated Ireland S3 ALB access-log bucket, regional non-exportable ACM certificate, and external AWS Secrets Manager ARNs (never checked into Git).
3. Run offline `terraform init -lockfile=readonly`, `terraform validate`, and `terraform plan` against reviewed inputs and obtain explicit owner authorization before any AWS execution.

[AWS EC2 Free Tier](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/ec2-free-tier-usage.html) · [AWS Flex CPU](https://docs.aws.amazon.com/ec2/latest/instancetypes/) · [AWS quota requests](https://docs.aws.amazon.com/ec2/latest/UserGuide/ec2-resource-limits.html) · [AWS Free Plan](https://aws.amazon.com/free/) · [AWS promotional credit terms](https://aws.amazon.com/awscredits/)
