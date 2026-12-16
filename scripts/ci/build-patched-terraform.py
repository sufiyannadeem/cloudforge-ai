#!/usr/bin/env python3
"""Build patched Terraform from pinned upstream commit and committed go.mod/go.sum."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = ROOT / "services/infrastructure-service/Dockerfile"
PATCH_DIR = ROOT / "services/infrastructure-service/terraform-patch"
ALLOWED_HOST = "codeload.github.com"
MAX_SRC_BYTES = 16 * 1024 * 1024


def read_dockerfile_pins():
    """Read pinned Terraform version, commit, and source SHA-256 from Dockerfile."""
    text = DOCKERFILE.read_text(encoding="utf-8")
    go_ver = re.search(
        r"^FROM golang:(\d+\.\d+\.\d+)-alpine@sha256:[0-9a-f]{64} AS terraform$",
        text,
        re.M,
    )
    tf_ver = re.search(r"^ARG TERRAFORM_VERSION=(\d+\.\d+\.\d+)$", text, re.M)
    commit = re.search(r"^ARG TERRAFORM_COMMIT=([0-9a-f]{40})$", text, re.M)
    src_sha = re.search(r"^ARG TERRAFORM_SRC_SHA256=([0-9a-f]{64})$", text, re.M)
    if not (go_ver and tf_ver and commit and src_sha):
        raise ValueError("Missing Terraform or Go builder pins in infrastructure-service Dockerfile")
    return {
        "go_version": go_ver.group(1),
        "terraform_version": tf_ver.group(1),
        "commit": commit.group(1),
        "src_sha256": src_sha.group(1),
    }


def fetch_verified_tarball(commit, expected_sha, dest_file):
    """Download the exact commit tarball from codeload.github.com and verify SHA-256."""
    url = urllib.parse.urlunsplit(
        ("https", ALLOWED_HOST, f"/hashicorp/terraform/tar.gz/{commit}", "", "")
    )
    digest = hashlib.sha256()
    total = 0
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(url, timeout=60) as resp, dest_file.open("xb") as out:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_SRC_BYTES:
                raise ValueError("Terraform source tarball exceeds size budget")
            out.write(chunk)
            digest.update(chunk)
    if digest.hexdigest() != expected_sha:
        raise ValueError(
            f"Terraform source tarball SHA-256 mismatch: {digest.hexdigest()} != {expected_sha}"
        )


def safe_extract_source(archive_path, dest_dir):
    """Extract regular files and directories safely without following or creating links."""
    dest_resolved = dest_dir.resolve()
    with tarfile.open(archive_path, "r:gz") as stream:
        for member in stream:
            rel = Path(member.name)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"Unsafe tar member path: {member.name}")
            if member.issym() or member.islnk():
                # Skip upstream test/proto symlinks; Go build uses committed sources only.
                continue
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"Unsupported special tar member: {member.name}")
            target = dest_dir / rel
            if not target.resolve().is_relative_to(dest_resolved):
                raise ValueError(f"Tar extraction escaped destination: {member.name}")
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                with stream.extractfile(member) as src, target.open("xb") as dst:
                    shutil.copyfileobj(src, dst)


def verify_built_binary(bin_path, go_bin, env, expected_go, expected_tf_ver):
    """Verify embedded Go toolchain, x/net >= v0.64.0, zero openpgp, and CLI identity."""
    meta = subprocess.check_output([str(go_bin), "version", "-m", str(bin_path)], text=True, env=env)
    first_line = meta.splitlines()[0] if meta else ""
    if f"go{expected_go}" not in first_line:
        raise ValueError(f"Unexpected Go toolchain in built terraform: {first_line}")
    if "\tdep\tgolang.org/x/net\tv0.64.0\t" not in meta:
        raise ValueError("Built terraform is missing pinned golang.org/x/net v0.64.0")
    if "golang.org/x/crypto/openpgp" in meta:
        raise ValueError("Built terraform unexpectedly references openpgp")
    ver_raw = subprocess.check_output(
        [str(bin_path), "version", "-json"],
        text=True,
        env={**env, "CHECKPOINT_DISABLE": "1"},
        timeout=20,
    )
    ver = json.loads(ver_raw)
    if ver.get("terraform_version") != f"{expected_tf_ver}-dev":
        raise ValueError(f"Unexpected terraform_version: {ver.get('terraform_version')}")


def build_patched_terraform(out_dir, *, src_archive=None, go_bin=None, goroot=None):
    """Build patched Terraform binary and copy BUSL-1.1 LICENSE into out_dir."""
    pins = read_dockerfile_pins()
    go_exe = Path(go_bin) if go_bin else Path(shutil.which("go") or "")
    if not go_exe.is_file():
        raise ValueError("Go toolchain binary is required")

    env = dict(
        os.environ,
        CGO_ENABLED="0",
        GOOS="linux",
        GOARCH="amd64",
        GOTOOLCHAIN="local",
        GOPROXY="https://proxy.golang.org",
        GOSUMDB="sum.golang.org",
        CHECKPOINT_DISABLE="1",
    )
    if goroot:
        env["GOROOT"] = str(goroot)

    go_ver_out = subprocess.check_output([str(go_exe), "version"], text=True, env=env).strip()
    if f"go{pins['go_version']}" not in go_ver_out.split():
        raise ValueError(f"Expected Go {pins['go_version']}, found: {go_ver_out}")

    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_bin = out_dir / "terraform"
    out_lic = out_dir / "LICENSE"

    with tempfile.TemporaryDirectory(prefix="cloudforge-tf-build-") as tmp:
        tmp_path = Path(tmp)
        tar_path = Path(src_archive) if src_archive else tmp_path / "terraform-src.tar.gz"
        if src_archive:
            actual = hashlib.sha256(tar_path.read_bytes()).hexdigest()
            if actual != pins["src_sha256"]:
                raise ValueError(f"Terraform archive SHA-256 mismatch: {actual} != {pins['src_sha256']}")
        else:
            fetch_verified_tarball(pins["commit"], pins["src_sha256"], tar_path)

        src_parent = tmp_path / "src"
        src_parent.mkdir()
        safe_extract_source(tar_path, src_parent)
        src_dir = src_parent / f"terraform-{pins['commit']}"
        if not src_dir.is_dir():
            raise ValueError("Extracted Terraform source root missing")

        shutil.copy2(PATCH_DIR / "go.mod", src_dir / "go.mod")
        shutil.copy2(PATCH_DIR / "go.sum", src_dir / "go.sum")

        subprocess.run(
            [str(go_exe), "build", "-mod=readonly", "-trimpath", "-ldflags=-s -w", "-o", str(out_bin), "."],
            cwd=src_dir,
            env=env,
            check=True,
            timeout=600,
        )
        out_bin.chmod(0o755)
        shutil.copy2(src_dir / "LICENSE", out_lic)

    verify_built_binary(out_bin, go_exe, env, pins["go_version"], pins["terraform_version"])
    return out_bin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--src-archive", type=Path)
    parser.add_argument("--go-bin", type=Path)
    parser.add_argument("--goroot", type=Path)
    args = parser.parse_args()
    out_bin = build_patched_terraform(
        args.out_dir,
        src_archive=args.src_archive,
        go_bin=args.go_bin,
        goroot=args.goroot,
    )
    print(f"Built verified patched Terraform at {out_bin}")


if __name__ == "__main__":
    main()
