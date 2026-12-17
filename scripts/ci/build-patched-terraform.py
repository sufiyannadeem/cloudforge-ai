#!/usr/bin/env python3
"""Build patched Terraform from pinned upstream commit and committed go.mod/go.sum."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from secure_paths import confined_file, confined_path, operator_path, relative_parts

DOCKERFILE = ROOT / "services/infrastructure-service/Dockerfile"
PATCH_DIR = ROOT / "services/infrastructure-service/terraform-patch"
ALLOWED_HOST = "codeload.github.com"
ALLOWED_SRC_HOSTS = frozenset({ALLOWED_HOST})
ALLOWED_GO_HOSTS = frozenset({"go.dev", "dl.google.com"})
MAX_SRC_BYTES = 16 * 1024 * 1024
MAX_GO_MEMBER_BYTES = 32 * 1024 * 1024
SAFE_GO_ENV_PASSTHROUGH = ("PATH", "HOME", "GOPATH", "GOCACHE", "GOMODCACHE", "SSL_CERT_FILE", "SSL_CERT_DIR")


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


def read_go_acquisition_pin(expected_go_version):
    """Read and validate pinned Go archive metadata from ci/integration-acquisition.json."""
    lock_path = confined_file(ROOT, "ci/integration-acquisition.json")
    lock = json.loads(lock_path.read_text(encoding="utf-8"))
    item = (lock.get("artifacts") or {}).get("go") or {}
    if item.get("version") != expected_go_version or item.get("format") != "tar.gz":
        raise ValueError("Acquisition lock Go pin does not match Dockerfile toolchain version")
    sha = item.get("sha256")
    if not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha) or sha == "0" * 64:
        raise ValueError("Valid Go archive SHA-256 required in acquisition lock")
    limit_mib = int(item.get("limit_mib") or 0)
    if not 0 < limit_mib <= 300:
        raise ValueError("Go archive size budget out of bounds")
    raw_url = item.get("url") or ""
    if any(ord(c) < 33 or c == "\\" for c in raw_url):
        raise ValueError("Invalid Go archive URL characters")
    parsed = urllib.parse.urlsplit(raw_url)
    expected_path = rf"/dl/go{re.escape(expected_go_version)}\.linux-amd64\.tar\.gz"
    if (
        parsed.scheme != "https"
        or parsed.hostname not in ALLOWED_GO_HOSTS
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or not re.fullmatch(expected_path, parsed.path)
    ):
        raise ValueError("Go archive URL not allowlisted")
    host = next(h for h in ALLOWED_GO_HOSTS if h == parsed.hostname)
    return {
        "version": expected_go_version,
        "url": urllib.parse.urlunsplit(("https", host, parsed.path, "", "")),
        "sha256": sha,
        "max_bytes": limit_mib * 1024 * 1024,
    }


def _check_ancestor_dirs(start_dir):
    """Require trusted ownership and non-writable permissions on all ancestor directories."""
    uid = os.getuid()
    gid = os.getgid()
    for parent in (start_dir, *start_dir.parents):
        pinfo = parent.stat()
        if pinfo.st_uid not in (0, uid):
            raise ValueError("Untrusted ancestor directory owner")
        if (pinfo.st_mode & 0o1000) and pinfo.st_uid == 0:
            continue
        if pinfo.st_mode & 0o002:
            raise ValueError("World-writable ancestor directory denied")
        if (pinfo.st_mode & 0o020) and pinfo.st_gid != gid:
            raise ValueError("Group-writable ancestor directory denied")


def _check_trusted_ancestors(resolved_path, raw_path=None):
    """Require trusted ownership and safe permissions on executable and ancestors."""
    uid = os.getuid()
    info = resolved_path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid not in (0, uid) or (info.st_mode & 0o022):
        raise ValueError("Untrusted executable ownership or permissions")
    if raw_path is not None:
        _check_ancestor_dirs(raw_path.absolute().parent)
    _check_ancestor_dirs(resolved_path.parent)


def _trusted_go_roots(*, include_private_temp=False):
    """Return statically approved base directories where a verified Go toolchain may reside."""
    roots = [
        ROOT.resolve(),
        Path("/usr/local/go").resolve() if Path("/usr/local/go").exists() else Path("/usr/local/go"),
        Path("/usr"),
    ]
    if include_private_temp:
        temp_root = Path(tempfile.gettempdir()).resolve()
        for candidate in temp_root.iterdir():
            try:
                cinfo = candidate.lstat()
            except OSError:
                continue
            if stat.S_ISDIR(cinfo.st_mode) and cinfo.st_uid == os.getuid() and not (cinfo.st_mode & 0o077):
                roots.append(candidate)
    return roots


def resolve_trusted_go(go_bin=None, goroot=None):
    """Resolve and validate the Go compiler binary without forwarding untrusted CLI strings."""
    if goroot is not None:
        safe_goroot = operator_path(goroot, must_exist=True)
        resolved_goroot = safe_goroot.resolve(strict=True)
        go_from_goroot = confined_file(resolved_goroot, "bin/go").resolve(strict=True)
    else:
        resolved_goroot = None
        go_from_goroot = None

    raw_path = None
    if go_bin is not None:
        raw = os.fspath(go_bin)
        if not isinstance(raw, str) or not raw or raw.startswith("-") or "\\" in raw or any(ord(c) < 32 for c in raw):
            raise ValueError("Invalid Go binary path")
        if ".." in Path(raw).parts or Path(raw).name != "go":
            raise ValueError("Go binary path must end cleanly with 'go'")
        raw_path = Path(raw)
        _check_ancestor_dirs(raw_path.absolute().parent)
        candidate = raw_path.resolve(strict=True)
    elif go_from_goroot is not None:
        raw_path = go_from_goroot
        candidate = go_from_goroot
    else:
        found = shutil.which("go")
        if not found:
            raise ValueError("Go toolchain binary not found on PATH")
        raw_path = Path(found)
        _check_ancestor_dirs(raw_path.absolute().parent)
        candidate = raw_path.resolve(strict=True)

    if candidate.name != "go" or not os.access(candidate, os.X_OK):
        raise ValueError("Resolved Go path is not an executable named 'go'")
    if go_from_goroot is not None and candidate != go_from_goroot:
        raise ValueError("Go binary does not match pinned GOROOT")

    roots = _trusted_go_roots(include_private_temp=(go_bin is not None or goroot is not None))
    if resolved_goroot is not None:
        roots.append(resolved_goroot)
    if not any(candidate.is_relative_to(r) for r in roots):
        raise ValueError("Go binary resides outside trusted toolchain directories")
    _check_trusted_ancestors(candidate, raw_path=raw_path)

    # Re-select directory entry cleanly from verified parent directory so no raw CLI arg reaches subprocess.
    bin_dir = candidate.parent
    trusted_entry = next((p for p in bin_dir.iterdir() if p.name == "go" and p.resolve(strict=True) == candidate), None)
    if trusted_entry is None:
        raise ValueError("Failed to verify Go binary directory entry")
    return os.fspath(trusted_entry), os.fspath(resolved_goroot) if resolved_goroot else None


def build_clean_env(trusted_goroot=None):
    """Construct a minimal deterministic Go environment without inheriting arbitrary secrets/options."""
    env = {}
    for key in SAFE_GO_ENV_PASSTHROUGH:
        val = os.environ.get(key)
        if val is not None:
            if "\x00" in val or "\n" in val or "\r" in val:
                raise ValueError(f"Unsafe environment value for {key}")
            env[key] = val
    env.update(
        {
            "CGO_ENABLED": "0",
            "GOOS": "linux",
            "GOARCH": "amd64",
            "GOTOOLCHAIN": "local",
            "GOPROXY": "https://proxy.golang.org",
            "GOSUMDB": "sum.golang.org",
            "CHECKPOINT_DISABLE": "1",
        }
    )
    if trusted_goroot is not None:
        env["GOROOT"] = trusted_goroot
        goroot_bin = os.fspath(Path(trusted_goroot) / "bin")
        env["PATH"] = f"{goroot_bin}:{env['PATH']}" if env.get("PATH") else goroot_bin
    return env


class _VerifiedRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Restrict HTTP redirects strictly to HTTPS on an immutable host allowlist."""

    def __init__(self, allowed_hosts):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if any(ord(c) < 33 or c == "\\" for c in newurl):
            raise ValueError("Invalid redirect URL characters")
        parsed = urllib.parse.urlsplit(newurl)
        if (
            parsed.scheme != "https"
            or parsed.hostname not in self.allowed_hosts
            or parsed.username
            or parsed.password
            or parsed.port not in (None, 443)
        ):
            raise ValueError("Redirect URL not allowlisted")
        host = next(h for h in self.allowed_hosts if h == parsed.hostname)
        clean = urllib.parse.urlunsplit(("https", host, parsed.path, parsed.query, ""))
        return super().redirect_request(req, fp, code, msg, headers, clean)


def stage_verified_source_tarball(src_archive, expected_sha, dest_file, *, max_bytes=MAX_SRC_BYTES):
    """Read, hash-verify, and copy a local archive strictly via validated non-link descriptor."""
    safe_src = operator_path(src_archive, must_exist=True)
    fd = os.open(safe_src, os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0))
    digest = hashlib.sha256()
    total = 0
    out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    with os.fdopen(fd, "rb") as src_stream:
        info = os.fstat(src_stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError("Regular single-link source archive required")
        if info.st_size <= 0 or info.st_size > max_bytes:
            raise ValueError("Source archive size out of bounds")
        out_fd = os.open(dest_file, out_flags, 0o600)
        with os.fdopen(out_fd, "wb") as dst_stream:
            while True:
                chunk = src_stream.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Source archive exceeds size budget")
                dst_stream.write(chunk)
                digest.update(chunk)
    if digest.hexdigest() != expected_sha:
        raise ValueError(f"Archive SHA-256 mismatch: {digest.hexdigest()} != {expected_sha}")


def fetch_verified_archive(url, expected_sha, dest_file, *, max_bytes, allowed_hosts):
    """Download an archive from an allowlisted HTTPS origin and verify SHA-256."""
    digest = hashlib.sha256()
    total = 0
    opener = urllib.request.build_opener(
        urllib.request.ProxyHandler({}),
        _VerifiedRedirectHandler(allowed_hosts),
    )
    out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    with opener.open(url, timeout=60) as resp:
        out_fd = os.open(dest_file, out_flags, 0o600)
        with os.fdopen(out_fd, "wb") as out:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Downloaded archive exceeds size budget")
                out.write(chunk)
                digest.update(chunk)
    if digest.hexdigest() != expected_sha:
        raise ValueError(
            f"Downloaded archive SHA-256 mismatch: {digest.hexdigest()} != {expected_sha}"
        )


def fetch_verified_tarball(commit, expected_sha, dest_file):
    """Download the exact commit tarball from codeload.github.com and verify SHA-256."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("Exact 40-hex commit required")
    url = urllib.parse.urlunsplit(
        ("https", ALLOWED_HOST, f"/hashicorp/terraform/tar.gz/{commit}", "", "")
    )
    fetch_verified_archive(
        url,
        expected_sha,
        dest_file,
        max_bytes=MAX_SRC_BYTES,
        allowed_hosts=ALLOWED_SRC_HOSTS,
    )


def safe_extract_source(archive_path, dest_dir, *, max_member_bytes=MAX_SRC_BYTES, preserve_exec=False):
    """Extract regular files and directories safely without following or creating links."""
    with tarfile.open(archive_path, "r:gz") as stream:
        for member in stream:
            parts = relative_parts(member.name)
            if member.issym() or member.islnk():
                # Skip upstream test/proto symlinks; Go build uses committed sources only.
                continue
            if not (member.isfile() or member.isdir()):
                raise ValueError(f"Unsupported special tar member: {member.name}")
            if member.size < 0 or member.size > max_member_bytes:
                raise ValueError(f"Tar member exceeds size budget: {member.name}")
            # Create and symlink-check each ancestor directory component sequentially.
            dir_limit = len(parts) if member.isdir() else len(parts) - 1
            for idx in range(dir_limit):
                parent_rel = "/".join(parts[: idx + 1])
                parent_dir = confined_path(dest_dir, parent_rel, must_exist=False)
                if parent_dir.is_symlink():
                    raise ValueError(f"Symlinked directory denied: {parent_rel}")
                parent_dir.mkdir(exist_ok=True)
            if member.isfile():
                target = confined_path(dest_dir, "/".join(parts), must_exist=False)
                file_mode = 0o755 if (preserve_exec and (member.mode & 0o111)) else 0o644
                out_flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
                out_fd = os.open(target, out_flags, file_mode)
                os.fchmod(out_fd, file_mode)
                with stream.extractfile(member) as src, os.fdopen(out_fd, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def stage_pinned_go(tmp_path, expected_go_version, go_archive=None):
    """Acquire and SHA-256-verify pinned Go into a private 0700 staging directory."""
    go_pin = read_go_acquisition_pin(expected_go_version)
    go_tar_path = tmp_path / "go-toolchain.tar.gz"
    if go_archive is not None:
        stage_verified_source_tarball(go_archive, go_pin["sha256"], go_tar_path, max_bytes=go_pin["max_bytes"])
    else:
        fetch_verified_archive(
            go_pin["url"],
            go_pin["sha256"],
            go_tar_path,
            max_bytes=go_pin["max_bytes"],
            allowed_hosts=ALLOWED_GO_HOSTS,
        )
    go_stage = tmp_path / "go-stage"
    go_stage.mkdir(mode=0o700)
    safe_extract_source(go_tar_path, go_stage, max_member_bytes=MAX_GO_MEMBER_BYTES, preserve_exec=True)
    staged_goroot = confined_path(go_stage, "go", must_exist=True)
    staged_go = confined_file(staged_goroot, "bin/go")
    return resolve_trusted_go(go_bin=staged_go, goroot=staged_goroot)


def verify_built_binary(built_name, src_dir, trusted_go, env, expected_go, expected_tf_ver):
    """Verify embedded Go toolchain, x/net v0.64.0, zero openpgp, and CLI identity."""
    meta = subprocess.check_output(
        [trusted_go, "version", "-m", "--", built_name],
        cwd=src_dir,
        text=True,
        env=env,
        timeout=30,
    )
    first_line = meta.splitlines()[0] if meta else ""
    if f"go{expected_go}" not in first_line:
        raise ValueError(f"Unexpected Go toolchain in built terraform: {first_line}")
    if "\tdep\tgolang.org/x/net\tv0.64.0\t" not in meta:
        raise ValueError("Built terraform is missing pinned golang.org/x/net v0.64.0")
    if "golang.org/x/crypto/openpgp" in meta:
        raise ValueError("Built terraform unexpectedly references openpgp")
    built_exe = confined_file(src_dir, built_name)
    ver_raw = subprocess.check_output(
        [os.fspath(built_exe), "version", "-json"],
        cwd=src_dir,
        text=True,
        env=env,
        timeout=20,
    )
    ver = json.loads(ver_raw)
    if ver.get("terraform_version") != f"{expected_tf_ver}-dev":
        raise ValueError(f"Unexpected terraform_version: {ver.get('terraform_version')}")


def _write_output_file(src_file, dst_file, mode):
    """Write validated file cleanly into confined destination without following symlinks."""
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW | getattr(os, "O_CLOEXEC", 0)
    with src_file.open("rb") as src_stream:
        out_fd = os.open(dst_file, flags, mode)
        with os.fdopen(out_fd, "wb") as dst_stream:
            shutil.copyfileobj(src_stream, dst_stream)
    os.chmod(dst_file, mode)


def build_patched_terraform(out_dir, *, src_archive=None, go_bin=None, goroot=None, go_archive=None):
    """Build patched Terraform binary and copy BUSL-1.1 LICENSE into out_dir."""
    pins = read_dockerfile_pins()
    safe_out_dir = operator_path(out_dir, must_exist=False)
    if safe_out_dir.is_symlink():
        raise ValueError("Symlinked output directory denied")
    safe_out_dir.mkdir(exist_ok=True)
    if not safe_out_dir.is_dir() or safe_out_dir.resolve(strict=True) != safe_out_dir.absolute():
        raise ValueError("Output directory must be a non-symlinked directory")
    out_bin = confined_path(safe_out_dir, "terraform", must_exist=False)
    out_lic = confined_path(safe_out_dir, "LICENSE", must_exist=False)

    with tempfile.TemporaryDirectory(prefix="cloudforge-tf-build-") as tmp:
        tmp_path = Path(tmp)
        if go_archive is not None:
            if go_bin is not None or goroot is not None:
                raise ValueError("Cannot combine --go-archive with --go-bin or --goroot")
            trusted_go, trusted_goroot = stage_pinned_go(tmp_path, pins["go_version"], go_archive=go_archive)
            env = build_clean_env(trusted_goroot)
        elif go_bin is not None or goroot is not None:
            trusted_go, trusted_goroot = resolve_trusted_go(go_bin=go_bin, goroot=goroot)
            env = build_clean_env(trusted_goroot)
        else:
            trusted_pair = None
            try:
                cand_go, cand_goroot = resolve_trusted_go()
                cand_env = build_clean_env(cand_goroot)
                cand_ver = subprocess.check_output([cand_go, "version"], text=True, env=cand_env, timeout=20).strip()
                if f"go{pins['go_version']}" in cand_ver.split():
                    trusted_pair = (cand_go, cand_goroot, cand_env)
            except (ValueError, FileNotFoundError, OSError, subprocess.SubprocessError):
                trusted_pair = None
            if trusted_pair is not None:
                trusted_go, trusted_goroot, env = trusted_pair
            else:
                trusted_go, trusted_goroot = stage_pinned_go(tmp_path, pins["go_version"])
                env = build_clean_env(trusted_goroot)

        go_ver_out = subprocess.check_output([trusted_go, "version"], text=True, env=env, timeout=20).strip()
        if f"go{pins['go_version']}" not in go_ver_out.split():
            raise ValueError(f"Expected Go {pins['go_version']}, found: {go_ver_out}")

        tar_path = tmp_path / "terraform-src.tar.gz"
        if src_archive is not None:
            stage_verified_source_tarball(src_archive, pins["src_sha256"], tar_path)
        else:
            fetch_verified_tarball(pins["commit"], pins["src_sha256"], tar_path)

        src_parent = tmp_path / "src"
        src_parent.mkdir(mode=0o700)
        safe_extract_source(tar_path, src_parent)
        src_dir = confined_path(src_parent, f"terraform-{pins['commit']}", must_exist=True)
        if not src_dir.is_dir():
            raise ValueError("Extracted Terraform source root missing")

        shutil.copy2(PATCH_DIR / "go.mod", src_dir / "go.mod")
        shutil.copy2(PATCH_DIR / "go.sum", src_dir / "go.sum")

        built_name = "terraform.built"
        subprocess.run(
            [trusted_go, "build", "-mod=readonly", "-trimpath", "-ldflags=-s -w", "-o", built_name, "."],
            cwd=src_dir,
            env=env,
            check=True,
            timeout=600,
        )
        tmp_bin = confined_file(src_dir, built_name)
        tmp_bin.chmod(0o755)
        verify_built_binary(built_name, src_dir, trusted_go, env, pins["go_version"], pins["terraform_version"])

        _write_output_file(tmp_bin, out_bin, 0o755)
        _write_output_file(confined_file(src_dir, "LICENSE"), out_lic, 0o644)

    return out_bin


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--src-archive", type=Path)
    parser.add_argument("--go-bin", type=Path)
    parser.add_argument("--goroot", type=Path)
    parser.add_argument("--go-archive", type=Path)
    args = parser.parse_args()
    out_bin = build_patched_terraform(
        args.out_dir,
        src_archive=args.src_archive,
        go_bin=args.go_bin,
        goroot=args.goroot,
        go_archive=args.go_archive,
    )
    print(f"Built verified patched Terraform at {out_bin}")


if __name__ == "__main__":
    main()
