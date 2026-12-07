# Controller Acquisition & Reproducible Build Inputs — Codex Handoff (`717eb53d`)

Date: 2026-12-07
Base Commit: `717eb53d12afab4a69a0c2b278d073972e413f21` (`main`)
Branch / Worktree: `chore/controller-acquisition-prereqs` (`/home/nadeem-sufiyan/Projects/cloudforge-controller-prereqs`)

## 1. Resolved Files in This Worktree

1. `deploy/release/argocd/LOCK.json` (SHA-256 aligned to exact `main` `717eb53d` manifests + keyless Cosign verified Argo CD `v3.6.3` `install.yaml`):
   - `crds.yaml`: `274f9cf19bc17444630d994177e022e89053671b952589eb94fb3a3604deb498`
   - `least-privilege.yaml`: `b759d967d7189f6fef48dbe10c2ee3b2772463cc3e335c97e30507a8f4c1f762`
   - `manifests.yaml`: `74363b16a2b6a91dc504dba1143b903e1ec71f6f68f0e2baf13ebb233f9aaf86`
   - `valkey-replacement.yaml`: `f2fac4023de67147a0d0c204c244ec11ef4789537b2d1636bcac9e033103dfd5`
   - `upstream_install_yaml_sha256`: `22b404352546b3bd000cd8354de793e8ca748fc8f3b2798cefe397dc4cafef27` (`2,117,024` bytes, `b4accc482028fd529b3e4508ef9f28977b552b50`)
   - `trust`: `"UNTRUSTED_UNTIL_UPSTREAM_AUTHENTICATED_CONTENT_VERIFIED"`
2. `deploy/release/argocd/cached-inputs.lock.json`
   - Preserves strict schema compliance (`deploy/readiness/schemas/deploy--release--argocd--cached-inputs.lock.json.schema.json`).
   - All 61 unique Alpine `v3.24` APKs (`48` runtime + `29` builder = `77` staged files, `88,301,698` unique bytes) verified via `build_image.load_apk()` (RSA signature against `207e4696...`, `Q1`, `.PKGINFO` datahash, byte length, SHA-256).
3. `deploy/release/argocd/image-inputs.lock.json`
   - Passes `review_inputs.load_lock()`, `review_inputs.verify_apk_selection()`, and `review_inputs.verify_inputs(STAGE, lock)` across all `103` staged files (`945,583,893` unpacked bytes).
   - Binds deterministic zip packet: `434,815,559` bytes, SHA-256 `fffaafe4539cf78012a06dcbfd3b2840c5ad2385e5b8989cd1f14286e82751b1`.
   - Binds canonical Trivy license inventory SHA-256 `7d82a3ae7df95c091afe1dc072b6bdb98ddfb71ed099cef0b0af71188c1ae8d2` (`76` licenses, `0` unknown).
   - `hosted_packet.id` remains `null` (`review_inputs.artifact()` fails closed until uploaded as a GitHub Actions artifact).
4. `deploy/release/argocd/hosted-acquisition-inventory.json`
   - Records verified archive sizes, SHA-256/SHA-512 hashes, GPG key bindings, `sum.golang.org` lookup/zip hashes for all 5 Go patch pins, 455 vendored Go module zip totals (`434,827,362` bytes), frozen-lockfile UI bundle (`412` files, `36,343,962` bytes), 24 copyleft Alpine + `connect-proxy` sources (`corresponding-source.tar`), 14 CI Python wheels (`7,969,242` bytes), and exact staged transfer totals.
   - `status` remains `"BLOCKED_INCOMPLETE_ACQUISITION_METADATA"`.
5. `ci/controller-acquisition.json`
   - Refreshes `valkey_core_candidate.files` to exact `717eb53d` hashes (including new `LOCK.json`).
   - Records exact `argocd_hardened_candidate` staged evidence & observed build/CVE blockers while keeping `status: "BLOCKED_METADATA_OR_TRUST"` and `activation_enabled: false`.

## 2. Private Staged Build Packet Location (Not Committed)

- Private staging directory: `/home/nadeem-sufiyan/.cloudforge-rotation/controller-inputs-717eb53d/`
  - Extracted packet tree (`103` files): `stage/`
  - Deterministic zip packet (`434,815,559` bytes, SHA-256 `fffaafe4539cf78012a06dcbfd3b2840c5ad2385e5b8989cd1f14286e82751b1`): `argocd-controller-inputs-717eb53d.zip`
  - Offline Trivy `v0.77.0` (`vuln,license`) report (SHA-256 `9b4d60a228f0bea93985c8516936bdee476436d04a5a692c98e0e614def7346a`): `trivy-argocd-hardened-scan.json`
  - Ledgers & manifests: `ledger-stage2.json`, `go-patch-pins.json`, `go-vendor-manifests.json`, `go-vendor-cache-hashes.json`, `source-tars.json`, `ui-dist-meta.json`, `gpg-verify.json`, `packet-manifest.json`

### Observed Authentication Summary
- **Git / Source Signatures (GPG & Cosign)**:
  - `argocd` `v3.6.3` (`b4accc482028fd529b3e4508ef9f28977b552b50`): Keyless Cosign on `quay.io/argoproj/argocd@sha256:f2e45010...` (`Verified OK`) + GitHub web-flow GPG (`B5690EEEBB952194`, `Good signature`).
  - `helm` `v4.3.2` (`8346aaa55e7161f7c547212d0a87f01367976727`): Commit & tag GPG (`208DD36ED5BB3745A16743A4C7C6FBB5B91C1155`, Scott Rigby, `Good signature`).
  - `kustomize` `kustomize/v5.8.3` (`6e4452f7b136fb9a261afe60830867a875183a71`): Commit GPG (`B5690EEEBB952194`, `Good signature`).
  - `git-lfs` `v3.8.1` (`a662a6dbfedf706cfa9fc7a5b7bcc7ba2e2c8a65`): Commit & tag GPG (`86CD3297749375BCF8206715F54FE648088335A9`, Chris Darroch, `Good signature`).
  - `connect-proxy` `1.105-2build1`: `.dsc` GPG (`25E3FF2D7F469DBE7D0D4E50AFCFEC8E669CE1C2`, Graham Inggs, `Good signature`) + SHA-256/size match on `.orig.tar.gz` and `.debian.tar.xz`.
- **Go Patch Pins (`sum.golang.org` + `proxy.golang.org` + `go mod verify`, 0 `openpgp` imports)**:
  - `golang.org/x/crypto@v0.59.0` (`2,166,031`B, `sha256:b5cff645...`), `golang.org/x/net@v0.62.0` (`1,876,204`B, `sha256:50e86980...`), `golang.org/x/text@v0.44.0` (`7,338,565`B, `sha256:e51c60a7...`), `go.opentelemetry.io/otel/sdk@v1.47.0` (`185,089`B, `sha256:c01b323e...`), `go.opentelemetry.io/otel/trace@v1.47.0` (`77,902`B, `sha256:dfffa6cb...`).

## 3. Genuine Findings & Remaining Blockers for Codex / Owner

1. **Three Blocking Bugs Observed in `main` (`717eb53d`) Argo CD Image Build Scripts (`deploy/release/argocd/Dockerfile` & `build.sh`)**:
   - **Alpine `gid 999` collision (`Dockerfile:23`)**: `alpine:3.24.4` already defines group `ping:x:999:` in `/etc/group`, causing `addgroup -S -g 999 argocd` to exit `1`. Fix option: `addgroup -S argocd && adduser -S -D -u 999 -G argocd ...` (keeping `USER 999:999` or non-conflicting GID).
   - **`connect-proxy` musl/GCC 15 build failure (`Dockerfile:17-18`)**: compiling `connect.c` on Alpine musl + GCC 15 fails on missing `SOCKLEN_T` and glibc `__sighandler_t` plus `_FORTIFY_SOURCE` redefinition warning. Passing `-U_FORTIFY_SOURCE -D_FORTIFY_SOURCE=3 -DSOCKLEN_T=socklen_t '-D__sighandler_t=void(*)(int)'` compiles cleanly.
   - **`kustomize` Go `buildinfo` check (`build.sh:58-61`)**: upstream `kubernetes-sigs/kustomize` uses root `go.work` + `kustomize/go.mod` with no root `go.mod`. Go `1.27.4` (`cmd/go/internal/load/pkg.go:2634`) sets `mod ... (devel)` instead of `v5.8.3` when repo root has no `go.mod` (while still embedding `build vcs.revision=6e4452f7b136fb9a261afe60830867a875183a71`). `build.sh` needs to check `vcs.revision=$expected_commit` for `kustomize` or use an adjusted check.
2. **Seven Newly Disclosed HIGH Alpine 3.24.4 CVEs (Offline Trivy `v0.77.0`, DB `2026-12-06T13:05:18Z`)**:
   - **Zero Go binary CVEs** across all 4 built Go binaries (`argocd`, `helm`, `kustomize`, `git-lfs`).
   - However, the Nov-27 Alpine `3.24.4` APK closure now has fixes in `busybox` / `busybox-binsh` / `ssl_client` (`1.37.0-r31` -> `1.37.0-r32` for `CVE-2026-140044`, 3 `HIGH`) and `libcrypto3` / `libssl3` (`3.5.9-r1` -> `3.5.10-r0` for `CVE-2026-107494` & `CVE-2026-124709`, 4 `HIGH` + 4 `MEDIUM` + 6 `LOW`).
   - Action: Codex should refresh the Alpine `v3.24` signed index, update `cached-inputs.lock.json`, `image-inputs.lock.json`, and `deploy/release/valkey-core/apk-lock.json` (regenerating `corresponding-source.tar` if `busybox` updates from `1.37.0-r31` to `1.37.0-r32`), then re-run `trivy image` and update `license_inventory_sha256` & `hosted_packet`.
3. **Host BuildKit Plugin Absent Locally**: `DOCKER_BUILDKIT=1` on this host requires `docker-buildx`; the full two-stage build + `trivy image` scan was validated offline via `--network=none` container runs with the three fixes noted above.
4. **Hosted / Owner Governance Blockers Remaining**:
   - Upload the byte-identical packet zip (sha256 `7adc2562…a5d5`) as a GitHub **release asset** (Actions artifacts re-zip content and cannot match the pinned archive digest) and pin the integer release-asset ID as `hosted_packet.id` in `image-inputs.lock.json`; `hosted-k8s-acceptance.yml` verifies size and sha256 after download.
   - Execute `.github/workflows/kind-node.yml` on `main` (from the separate Kind workflow branch once merged) to publish & keyless-sign `ghcr.io/sufiyannadeem/cloudforge-ai/kind-node@sha256:...` (`>=1.35.11`) and lock `deploy/release/argocd/kind-node.lock.json`.
   - Resolve chart signer trust enrollment (`independently_trusted_public_key`) and update `ci/controller-acquisition.json` (`status: COMPLETE_FOR_QUARANTINE_REVIEW`), `deploy/release/argocd/hosted-acquisition-inventory.json` (`COMPLETE_REVIEWED`), and `deploy/release/argocd/hosted-execution.lock.json`.
   - Publish & keyless-sign `valkey-core` and hardened `argocd` controller images to GHCR, then set protected `release-verification` environment variables (`CI_CONTROLLER_ACQUISITION_LOCK_SHA256`, `CI_CONTROLLER_ACQUISITION_APPROVED=true`, `CI_CONTROLLER_ZERO_CASH_VERIFIED=true`, `HOSTED_EXECUTION_LOCK_SHA256`) and dispatch `.github/workflows/hosted-k8s-acceptance.yml`.
