#!/usr/bin/env python3
"""Verify pinned AZL3 expat RPMs (SHA256, isolated Microsoft GPG trust, payload) and build overlay."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

PATCH_DIR = Path("/opt/os-patches")
MANIFEST_DIR = Path("/opt/rpmmanifest")
OVERLAY_DIR = Path("/opt/expat-overlay")
MICROSOFT_RPM_CERT_PATH = Path("/etc/pki/rpm-gpg/MICROSOFT-RPM-GPG-KEY")

MICROSOFT_RPM_CERT_DIGEST = "1092f37ec429e58bf9c7f898df17c3c32eb2ce3c4c037afb8ffe2d2b42e16e89"
MICROSOFT_RPM_SIGNING_KEY_ID = "3135ce90"
MICROSOFT_RPM_PUBKEY_NVRA = "gpg-pubkey-3135ce90-5e6fda74"

EXPECTED_RPMS: dict[str, dict[str, str]] = {
    "expat-2.10.0-2.azl3.x86_64.rpm": {
        "sha256": "0aa0e2e0b8d7b4add341c31e22a08a88bf5b44d9f7896ee059f7bb7487ecf459",
        "name": "expat",
        "epoch": "0",
        "version": "2.10.0",
        "release": "2.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "expat-2.10.0-2.azl3.src.rpm",
    },
    "expat-libs-2.10.0-2.azl3.x86_64.rpm": {
        "sha256": "9792f8a37e78088f8a5141ee1ca1c38f88e7616a4944bb75349db6bc19b291ac",
        "name": "expat-libs",
        "epoch": "0",
        "version": "2.10.0",
        "release": "2.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "expat-2.10.0-2.azl3.src.rpm",
    },
}

EXPECTED_PAYLOAD_SHA256 = {
    "usr/bin/xmlwf": "307edaaf064817189fb25369763816ac9a392d788b4f6505d37fb7a87ae5524c",
    "usr/lib/libexpat.so.1.13.1": "f740501d7dcb5729986444b410f027ac756de7a95741b3305a829368e6d323b0",
}

EXPECTED_SYMLINKS = {
    "usr/lib/libexpat.so.1": "libexpat.so.1.13.1",
}

REQUIRED_DIRS = {
    ".",
    "./usr",
    "./usr/bin",
    "./usr/lib",
    "./usr/share",
    "./usr/share/licenses",
    "./usr/share/licenses/expat-libs",
}

REQUIRED_FILES = {
    "usr/bin/xmlwf",
    "usr/lib/libexpat.so.1.13.1",
    "usr/share/licenses/expat-libs/COPYING",
}

ALLOWED_DOC_PREFIXES = ("./usr/share/doc", "./usr/share/doc/expat")


def ensure_protected_dir(directory: Path) -> None:
    """Require a non-symlink directory owned by the active user and not group/world-writable."""
    if directory.is_symlink() or not directory.is_dir():
        raise RuntimeError(f"Protected directory missing or symlinked: {directory}")
    st = os.lstat(directory)
    if st.st_uid != os.geteuid():
        raise RuntimeError(f"Protected directory {directory} must be owned by uid {os.geteuid()}")
    if st.st_mode & 0o022:
        raise RuntimeError(f"Protected directory {directory} must not be group or world writable")


def verify_checksums(patch_dir: Path, *, require_protected: bool = False) -> list[Path]:
    """Validate SHA256SUMS completeness, uniqueness, file type, and exact hardcoded RPM pins."""
    if require_protected:
        ensure_protected_dir(patch_dir)
    elif patch_dir.is_symlink() or not patch_dir.is_dir():
        raise RuntimeError(f"Patch directory missing or symlinked: {patch_dir}")
    sums_path = patch_dir / "SHA256SUMS"
    if not sums_path.is_file() or sums_path.is_symlink():
        raise RuntimeError(f"Missing or invalid SHA256SUMS at {sums_path}")

    disk_rpms = {p.name for p in patch_dir.iterdir() if p.name.endswith(".rpm")}
    if disk_rpms != set(EXPECTED_RPMS):
        raise RuntimeError(f"Unexpected or missing RPM files on disk: {sorted(disk_rpms)}")

    seen: dict[str, Path] = {}
    for raw_line in sums_path.read_text().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            raise RuntimeError(f"Malformed SHA256SUMS line: {raw_line}")
        expected, name = parts
        filename = name.strip().lstrip("*")
        if filename in seen:
            raise RuntimeError(f"Duplicate SHA256SUMS entry for {filename}")
        if filename not in EXPECTED_RPMS:
            raise RuntimeError(f"Unexpected SHA256SUMS entry: {filename}")
        if expected != EXPECTED_RPMS[filename]["sha256"]:
            raise RuntimeError(f"SHA256SUMS pin mismatch for {filename}")
        target = patch_dir / filename
        if target.is_symlink() or not target.is_file():
            raise RuntimeError(f"RPM patch must be a regular non-symlink file: {filename}")
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != expected:
            raise RuntimeError(f"Checksum mismatch for {filename}: {actual} != {expected}")
        seen[filename] = target

    if set(seen) != set(EXPECTED_RPMS):
        raise RuntimeError(f"Missing expected RPMs in SHA256SUMS: {sorted(set(EXPECTED_RPMS) - set(seen))}")

    return [seen[name] for name in sorted(EXPECTED_RPMS)]


def init_isolated_rpm_trust(cert_path: Path, db_dir: Path) -> None:
    """Create a dedicated empty RPM DB containing strictly the pinned Microsoft signing certificate."""
    if cert_path.is_symlink() or not cert_path.is_file():
        raise RuntimeError(f"Invalid Microsoft RPM certificate file: {cert_path}")
    cert_digest = hashlib.sha256(cert_path.read_bytes()).hexdigest()
    if cert_digest != MICROSOFT_RPM_CERT_DIGEST:
        raise RuntimeError(f"Microsoft RPM certificate SHA256 mismatch: {cert_digest} != {MICROSOFT_RPM_CERT_DIGEST}")

    subprocess.run(["rpm", "--dbpath", str(db_dir), "--initdb"], check=True)
    subprocess.run(["rpm", "--dbpath", str(db_dir), "--import", str(cert_path)], check=True)
    installed = subprocess.check_output(
        ["rpm", "--dbpath", str(db_dir), "-q", "gpg-pubkey", "--qf", "%{NAME}-%{VERSION}-%{RELEASE}\n"],
        text=True,
    ).splitlines()
    if installed != [MICROSOFT_RPM_PUBKEY_NVRA]:
        raise RuntimeError(f"Isolated trust store must contain strictly {MICROSOFT_RPM_PUBKEY_NVRA}, got {installed}")


def verify_rpm_signature_and_headers(rpm_path: Path, expected: dict[str, str], db_dir: Path) -> None:
    """Enforce isolated Microsoft GPG verification and exact RPM package header identity."""
    sig_short = subprocess.check_output(["rpm", "--dbpath", str(db_dir), "-K", str(rpm_path)], text=True).strip()
    if not sig_short.endswith(": digests signatures OK"):
        raise RuntimeError(f"RPM digest/signature check failed for {rpm_path.name}: {sig_short}")

    sig_verbose = subprocess.check_output(["rpm", "--dbpath", str(db_dir), "-Kv", str(rpm_path)], text=True)
    required_checks = (
        f"Header V4 RSA/SHA256 Signature, key ID {MICROSOFT_RPM_SIGNING_KEY_ID}: OK",
        f"V4 RSA/SHA256 Signature, key ID {MICROSOFT_RPM_SIGNING_KEY_ID}: OK",
        "Header SHA256 digest: OK",
        "Payload SHA256 digest: OK",
    )
    for check in required_checks:
        if check not in sig_verbose:
            raise RuntimeError(f"Missing verified Microsoft RPM signature/digest line ({check}) for {rpm_path.name}")

    header = subprocess.check_output(
        [
            "rpm",
            "--dbpath",
            str(db_dir),
            "-qp",
            "--qf",
            "%{NAME}|%{EPOCHNUM}|%{VERSION}|%{RELEASE}|%{ARCH}|%{VENDOR}|%{SOURCERPM}",
            str(rpm_path),
        ],
        text=True,
    ).strip()
    actual_parts = header.split("|")
    if len(actual_parts) != 7:
        raise RuntimeError(f"Malformed RPM header query output for {rpm_path.name}")
    keys = ("name", "epoch", "version", "release", "arch", "vendor", "sourcerpm")
    actual = dict(zip(keys, actual_parts))
    for k in keys:
        if actual[k] != expected[k]:
            raise RuntimeError(f"RPM metadata mismatch for {rpm_path.name} ({k}): {actual[k]} != {expected[k]}")


def validate_archive_listing(tv_output: str, rpm_name: str) -> None:
    """Reject hardlinks, device nodes, FIFOs, traversal, and disallowed symlinks in RPM CPIO listing."""
    allowed_files = {f"./{p}" for p in REQUIRED_FILES}
    allowed_symlinks = {f"./{p}" for p in EXPECTED_SYMLINKS}
    for raw_line in tv_output.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # bsdtar -tvf format: <mode> <nlink> <user> <group> <size> <date...> <path>[ -> target | link to target]
        mode = line.split(None, 1)[0]
        if len(mode) < 10 or mode[0] not in ("d", "-", "l"):
            raise RuntimeError(f"Disallowed archive entry type ({mode}) in {rpm_name}: {line}")
        if mode[0] == "-" and any(bit in mode for bit in ("s", "S", "t", "T")):
            raise RuntimeError(f"Special permission bits forbidden in {rpm_name}: {line}")
        # Separate path from month/time columns (`ls -l` / `bsdtar -tvf` has 8 metadata columns before name).
        cols = line.split(None, 8)
        if len(cols) < 9:
            raise RuntimeError(f"Unparseable archive listing line in {rpm_name}: {line}")
        entry_part = cols[8]
        if mode[0] == "-":
            if " link to " in entry_part:
                raise RuntimeError(f"Hardlink entry forbidden in {rpm_name}: {line}")
            rel_path = entry_part
            clean = rel_path.rstrip("/")
            if ".." in Path(clean).parts or clean.startswith("/"):
                raise RuntimeError(f"Unsafe path in {rpm_name}: {clean}")
            if clean not in allowed_files and not any(clean.startswith(d + "/") for d in ALLOWED_DOC_PREFIXES):
                raise RuntimeError(f"Unexpected file in {rpm_name}: {clean}")
        elif mode[0] == "l":
            if " -> " not in entry_part:
                raise RuntimeError(f"Malformed symlink entry in {rpm_name}: {line}")
            link_path, target = entry_part.split(" -> ", 1)
            clean = link_path.rstrip("/")
            if ".." in Path(clean).parts or clean.startswith("/"):
                raise RuntimeError(f"Unsafe symlink path in {rpm_name}: {clean}")
            if clean not in allowed_symlinks:
                raise RuntimeError(f"Unexpected symlink in {rpm_name}: {clean}")
            rel_key = clean[2:]
            if target != EXPECTED_SYMLINKS[rel_key]:
                raise RuntimeError(f"Unexpected symlink target in {rpm_name}: {clean} -> {target}")
        else:
            clean = entry_part.rstrip("/")
            if ".." in Path(clean).parts or clean.startswith("/"):
                raise RuntimeError(f"Unsafe directory path in {rpm_name}: {clean}")
            if clean not in REQUIRED_DIRS and clean not in ALLOWED_DOC_PREFIXES:
                raise RuntimeError(f"Unexpected directory in {rpm_name}: {clean}")


def validate_extracted_stage(stage_dir: Path) -> None:
    """Validate containment, file types, link counts, symlinks, and exact payload binary hashes."""
    stage_resolved = stage_dir.resolve()
    found_files: set[str] = set()
    found_symlinks: set[str] = set()

    for root, dirs, files in os.walk(stage_dir, topdown=True, followlinks=False):
        root_path = Path(root)
        # Verify directory itself is real and strictly contained.
        if root_path.is_symlink() or not root_path.resolve().is_relative_to(stage_resolved):
            raise RuntimeError(f"Uncontained or symlinked directory in stage: {root_path}")
        for d in dirs:
            d_path = root_path / d
            if d_path.is_symlink():
                raise RuntimeError(f"Unexpected directory symlink in stage: {d_path}")
        for f in files:
            f_path = root_path / f
            rel = f_path.relative_to(stage_dir).as_posix()
            st = os.lstat(f_path)
            if stat.S_ISLNK(st.st_mode):
                if rel not in EXPECTED_SYMLINKS:
                    raise RuntimeError(f"Unexpected extracted symlink: {rel}")
                target = os.readlink(f_path)
                if target != EXPECTED_SYMLINKS[rel]:
                    raise RuntimeError(f"Extracted symlink target mismatch for {rel}: {target}")
                resolved_target = (f_path.parent / target).resolve()
                if not resolved_target.is_relative_to(stage_resolved) or not resolved_target.is_file():
                    raise RuntimeError(f"Symlink {rel} does not resolve to regular file inside stage")
                found_symlinks.add(rel)
            elif stat.S_ISREG(st.st_mode):
                if st.st_nlink != 1:
                    raise RuntimeError(f"Hardlinked regular file forbidden in stage ({st.st_nlink} links): {rel}")
                if st.st_mode & 0o6000:
                    raise RuntimeError(f"Setuid/setgid bit forbidden on {rel}")
                if rel in EXPECTED_PAYLOAD_SHA256:
                    actual_sha = hashlib.sha256(f_path.read_bytes()).hexdigest()
                    if actual_sha != EXPECTED_PAYLOAD_SHA256[rel]:
                        raise RuntimeError(f"Payload binary hash mismatch for {rel}: {actual_sha}")
                if rel not in REQUIRED_FILES:
                    raise RuntimeError(f"Unexpected extracted file in stage: {rel}")
                found_files.add(rel)
            else:
                raise RuntimeError(f"Forbidden special file type in stage: {rel}")

    if found_files != REQUIRED_FILES:
        raise RuntimeError(f"Missing required extracted payload files: {sorted(REQUIRED_FILES - found_files)}")
    if found_symlinks != set(EXPECTED_SYMLINKS):
        raise RuntimeError(f"Missing required extracted symlinks: {sorted(set(EXPECTED_SYMLINKS) - found_symlinks)}")


def extract_and_verify_payloads(rpms: list[Path], db_dir: Path, stage_dir: Path) -> None:
    """Verify archive listings and extract verified RPM payloads into isolated stage directory."""
    for rpm_path in rpms:
        verify_rpm_signature_and_headers(rpm_path, EXPECTED_RPMS[rpm_path.name], db_dir)
        with tempfile.TemporaryDirectory(prefix="rpm-cpio-") as td:
            cpio_path = Path(td) / "pkg.cpio"
            with cpio_path.open("wb") as out:
                subprocess.run(["rpm2cpio", str(rpm_path)], stdout=out, check=True)
            listing = subprocess.check_output(["bsdtar", "-tvf", str(cpio_path)], text=True)
            validate_archive_listing(listing, rpm_path.name)
            subprocess.run(["bsdtar", "-xpf", str(cpio_path), "-C", str(stage_dir)], check=True)

    doc_dir = stage_dir / "usr/share/doc"
    if doc_dir.exists():
        shutil.rmtree(doc_dir)
    validate_extracted_stage(stage_dir)


def update_manifests(rpms: list[Path], db_dir: Path, manifest_dir: Path, dest_dir: Path, *, require_protected: bool = False) -> None:
    """Update container-manifest-1 and container-manifest-2 strictly without duplicates or missing packages."""
    if require_protected:
        ensure_protected_dir(manifest_dir)
    manifest1 = (manifest_dir / "container-manifest-1").read_text().splitlines()
    manifest2 = (manifest_dir / "container-manifest-2").read_text().splitlines()
    nevras: dict[str, str] = {}
    rows2: dict[str, str] = {}
    for rpm_path in rpms:
        meta = EXPECTED_RPMS[rpm_path.name]
        name = meta["name"]
        if name in nevras:
            raise RuntimeError(f"Duplicate package identity in overlay inputs: {name}")
        nevras[name] = f"{name}.{meta['version']}-{meta['release']}.{meta['arch']}"
        matching_rows = [line for line in manifest2 if line.split("\t", 1)[0] == name]
        if len(matching_rows) != 1:
            raise RuntimeError(f"Expected exactly 1 base entry for {name} in container-manifest-2, found {len(matching_rows)}")
        old_install_ts = matching_rows[0].split("\t")[2]
        rows2[name] = subprocess.check_output(
            [
                "rpm",
                "--dbpath",
                str(db_dir),
                "-qp",
                "--qf",
                f"%{{NAME}}\t%{{VERSION}}-%{{RELEASE}}\t{old_install_ts}\t%{{BUILDTIME}}\t%{{VENDOR}}\t(none)\t%{{SIZE}}\t%{{ARCH}}\t0\t%{{SOURCERPM}}",
                str(rpm_path),
            ],
            text=True,
        ).strip()

    out1, seen1 = [], set()
    for line in manifest1:
        pkg = re.split(r"[.\t]", line, maxsplit=1)[0]
        if pkg in nevras:
            if pkg in seen1:
                raise RuntimeError(f"Duplicate entry for {pkg} in container-manifest-1")
            out1.append(nevras[pkg])
            seen1.add(pkg)
        else:
            out1.append(line)
    if seen1 != set(nevras):
        raise RuntimeError(f"Missing expected packages in container-manifest-1: {sorted(set(nevras) - seen1)}")

    out2, seen2 = [], set()
    for line in manifest2:
        pkg = line.split("\t", 1)[0]
        if pkg in rows2:
            if pkg in seen2:
                raise RuntimeError(f"Duplicate entry for {pkg} in container-manifest-2")
            out2.append(rows2[pkg])
            seen2.add(pkg)
        else:
            out2.append(line)
    if seen2 != set(rows2):
        raise RuntimeError(f"Missing expected packages in container-manifest-2: {sorted(set(rows2) - seen2)}")

    dest_dir.mkdir(parents=True, exist_ok=True)
    for fname, content in (("container-manifest-1", out1), ("container-manifest-2", out2)):
        out_file = dest_dir / fname
        out_file.write_text("\n".join(content) + "\n")
        out_file.chmod(0o644)


def verify_final_runtime(root: Path = Path("/")) -> None:
    """Verify final runtime container binaries, symlinks, and manifests match authenticated RPM payloads."""
    for rel, expected_sha in EXPECTED_PAYLOAD_SHA256.items():
        target = root / rel
        if os.path.islink(target) or not target.is_file():
            raise RuntimeError(f"Runtime payload missing or symlinked unexpectedly: {target}")
        actual_sha = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_sha != expected_sha:
            raise RuntimeError(f"Runtime binary hash mismatch for {rel}: {actual_sha} != {expected_sha}")

    so_link = root / "usr/lib/libexpat.so.1"
    so_target = root / "usr/lib/libexpat.so.1.13.1"
    if not os.path.islink(so_link) or os.readlink(so_link) != "libexpat.so.1.13.1":
        raise RuntimeError(f"Unexpected runtime symlink target for {so_link}")
    if so_link.resolve() != so_target.resolve():
        raise RuntimeError(f"Symlink {so_link} does not resolve to {so_target}")

    lib64 = root / "usr/lib64"
    lib64_so = lib64 / "libexpat.so.1"
    if not os.path.islink(lib64) or os.readlink(lib64) != "lib":
        raise RuntimeError(f"Expected {lib64} -> lib symlink")
    if lib64_so.resolve() != so_target.resolve():
        raise RuntimeError(f"{lib64_so} does not resolve to {so_target}")

    m1 = (root / "var/lib/rpmmanifest/container-manifest-1").read_text().splitlines()
    m1_expat = [l for l in m1 if re.split(r"[.\t]", l, maxsplit=1)[0] in {"expat", "expat-libs"}]
    if sorted(m1_expat) != ["expat-libs.2.10.0-2.azl3.x86_64", "expat.2.10.0-2.azl3.x86_64"]:
        raise RuntimeError(f"Invalid or duplicate container-manifest-1 expat entries: {m1_expat}")

    m2 = (root / "var/lib/rpmmanifest/container-manifest-2").read_text().splitlines()
    m2_expat = [l for l in m2 if l.split("\t", 1)[0] in {"expat", "expat-libs"}]
    if len(m2_expat) != 2 or not all("\t2.10.0-2.azl3\t" in l for l in m2_expat):
        raise RuntimeError(f"Invalid or duplicate container-manifest-2 expat entries: {m2_expat}")


def main() -> None:
    rpms = verify_checksums(PATCH_DIR, require_protected=True)
    ensure_protected_dir(MANIFEST_DIR)
    with tempfile.TemporaryDirectory(prefix="rpm-trust-") as trust_dir:
        db_dir = Path(trust_dir)
        init_isolated_rpm_trust(MICROSOFT_RPM_CERT_PATH, db_dir)
        OVERLAY_DIR.mkdir(mode=0o755, parents=True, exist_ok=True)
        ensure_protected_dir(OVERLAY_DIR)
        extract_and_verify_payloads(rpms, db_dir, OVERLAY_DIR)
        update_manifests(rpms, db_dir, MANIFEST_DIR, OVERLAY_DIR / "var/lib/rpmmanifest", require_protected=True)


if __name__ == "__main__":
    main()
