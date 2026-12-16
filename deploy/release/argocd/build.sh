#!/bin/sh
set -eu

tar --no-same-owner -xzf /locked/go1.27.5.linux-amd64.tar.gz -C /usr/local
test "$(go env GOVERSION)" = go1.27.5
mkdir /out /src
crypto=v0.60.0
for binary in argocd helm kustomize git-lfs; do
    mkdir "/src/$binary"
    tar --no-same-owner -xf "/locked/$binary.tar" -C "/src/$binary"
    cd "/src/$binary"
    flags=-buildid=
    # All staged Git objects are bound to the reviewed packet and exact release commits.
    expected_commit=$(awk -v component="$binary" '$1 == component { print $2 }' /locked/source-commits.txt)
    test "$(git rev-parse --verify HEAD)" = "$expected_commit"
    case "$binary" in
        argocd)
            target=./cmd
            module=github.com/argoproj/argo-cd/v3
            version=v3.6.3
            flags="$flags -X github.com/argoproj/argo-cd/v3/common.version=v3.6.3 -X github.com/argoproj/argo-cd/v3/common.gitCommit=b4accc482028fd529b3e4508ef9f28977b552b50"
            test -s ui/dist/app/index.html
            cp entrypoint.sh hack/gpg-wrapper.sh hack/git-verify-wrapper.sh /out/
            ;;
        helm)
            target=./cmd/helm
            module=helm.sh/helm/v4
            version=v4.3.2
            flags="$flags -X helm.sh/helm/v4/internal/version.version=v4.3.2 -X helm.sh/helm/v4/internal/version.metadata="
            ;;
        kustomize)
            cd kustomize
            target=.
            module=sigs.k8s.io/kustomize/kustomize/v5
            version=v5.8.3
            flags="$flags -X sigs.k8s.io/kustomize/api/provenance.version=v5.8.3"
            ;;
        git-lfs)
            target=.
            module=github.com/git-lfs/git-lfs/v3
            version=v3.8.1
            ;;
    esac
    tag=$version
    if [ "$binary" = kustomize ]; then
        tag=kustomize/$version
    fi
    test "$(git rev-parse --verify "refs/tags/$tag^{commit}")" = "$expected_commit"
    go list -deps -f '{{.ImportPath}}' "$target" > /tmp/deps
    if grep -Eq '^golang.org/x/crypto/openpgp(/|$)' /tmp/deps; then
        echo "Unmaintained OpenPGP package linked by $binary" >&2
        exit 1
    fi
    go build -ldflags="$flags" -o "/out/$binary" "$target"
    go version -m "/out/$binary" > /tmp/buildinfo
    # Retain the tagged main module in scanner metadata, including workspace VCS
    # verification for go.work multi-module trees like kubernetes-sigs/kustomize.
    if [ "$binary" = kustomize ]; then
        git diff --quiet HEAD
        awk -v module="$module" -v v="$version" -v rev="$expected_commit" '
            $1 == "mod" && $2 == module && ($3 == v || $3 == v "+dirty" || $3 == "(devel)") { mod_ok = 1; mode = $3 }
            $1 == "build" && $2 == ("vcs.revision=" rev) { vcs_rev_ok = 1 }
            END { exit !(mod_ok && (mode != "(devel)" || vcs_rev_ok)) }
        ' /tmp/buildinfo
        test "$("/out/$binary" version)" = "$version"
    else
        awk -v module="$module" -v v="$version" '
            $1 == "mod" && $2 == module && ($3 == v || $3 == v "+dirty") { found = 1 }
            END { exit !found }
        ' /tmp/buildinfo
    fi
    # Check what the executable linked. Reject replacements for required modules.
    require_linked_module() {
        awk -v name="$1" -v version="$2" '
            $1 == "=>" && found { replaced = 1 }
            $1 == "dep" { if (found) exit; found = $2 == name && $3 == version }
            END { exit !(found && !replaced) }
        ' /tmp/buildinfo
    }
    case "$binary" in
        argocd|helm|git-lfs)
            require_linked_module golang.org/x/crypto "$crypto"
            require_linked_module golang.org/x/net v0.64.0
            ;;
    esac
    if [ "$binary" = argocd ]; then
        require_linked_module go.opentelemetry.io/otel/sdk v1.47.0
        require_linked_module go.opentelemetry.io/otel/trace v1.47.0
    fi
    if [ "$binary" = git-lfs ]; then
        require_linked_module github.com/klauspost/compress v1.20.2
        require_linked_module golang.org/x/net v0.64.0
        require_linked_module golang.org/x/text v0.44.0
    fi
done
