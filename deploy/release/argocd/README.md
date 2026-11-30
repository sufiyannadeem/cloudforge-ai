> Historical Batch 11 controller experiment. Application release workflows no longer build or publish these images.

# Argo CD release inputs

`manifests.yaml` is the upstream-equivalence baseline. Render the deployable
workloads with both immutable images from the verified release contract.

```sh
python3 -I deploy/release/valkey-core/render_argocd.py --deploy-render \
  UPSTREAM_AUTH_DIR RELEASE_CONTRACT SIGSTORE_BUNDLE APPROVED_SHA256 REVISION
```

Use the existing reviewed tenant baseline inputs. Add `argocd_repo_url` with the
project's exact HTTPS Git repository to each enrolled project. Pass the full
approved set every time because the cluster registration contains one namespace
list. Apply tenant baselines, Argo CRDs and the verified workloads through the
existing operator review before applying the enrollment output. Use the
`cf-<project UUID>` AppProject in each Application.

```sh
python3 scripts/render-tenant-isolation.py --argocd-enrollment PROJECT_1.json PROJECT_2.json
```

The hosted release job restores the exact cached artifact ID, archive SHA-256
and byte count in the reviewed `image-inputs.lock.json` into `.argocd-inputs`.
The lock also binds the Alpine image identity, Argo commit and
publisher image index, source date epoch, canonical license inventory digest
and the byte count and SHA-256 of every staged file. The approved packet includes
`tools/kind` and `tools/kubectl` at the exact publisher pins. The runtime and builder APKs
use separate directories and are installed offline with Alpine signature
verification. `cached-inputs.lock.json` records the pinned repository solve and
verified cached package and base-source artifacts. Staging must authenticate
source, UI and vendor material before the packet is
locked. Retain the real release tags and commits in each staged Git worktree,
including the nested Kustomize module, so scans can identify the compiled
main modules. See `ci/controller-acquisition.json` for the missing
materials and `upstream-findings.json` for the reconciled baseline scan.

The hosted harness requires `kind-node.lock.json` with the patched Kubernetes
version, node digest, authenticated kind and Kubernetes commits, materials
digest and trusted builder revision. Release remains blocked until the packet,
the signed node and the hosted evidence are available.


## Hosted verification

The existing Reviewed Image Release workflow defaults to controller-only
verification. It uses standard public `ubuntu-24.04` runners and requires the
repository zero-cash flag and the SHA-256 of the reviewed
`hosted-execution.lock.json`. The lock binds the exact acquisition inventory,
image and kind locks, packet size, profile, runner-minute cap, and approved
transfer, disk and artifact storage limits. The source inventory remains marked
incomplete until all required objects and transfer limits are verified. The
approved packet also supplies `wheels/requirements.txt` and the exact hash-pinned
test wheelhouse for offline installation.

The controller profile is capped at 125 runner-minutes per attempt, including
preflight. Full verification is capped at 530 runner-minutes. Publication
adds at most 45 runner-minutes and requires a successful full verification and
the existing independent release environment. These are workflow caps. Actual
compute, peak disk and remaining artifact allocation still require evidence.
