#!/usr/bin/env python3
"""Verify pinned AZL3 RPMs (SHA256, full Microsoft GPG fingerprint, headers/deps, payload) and build overlay."""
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
MICROSOFT_RPM_CERT_FINGERPRINT = "2BC94FFF7015A5F28F1537AD0CD9FED33135CE90"
MICROSOFT_RPM_PUBKEY_NVRA = "gpg-pubkey-3135ce90-5e6fda74"

EXPECTED_RPMS: dict[str, dict[str, str]] = {
    "expat-2.10.0-3.azl3.x86_64.rpm": {
        "sha256": "f8099df7f180c0c075ab5f29246e29809083b5b1f1f583ab14c14434ad8c268b",
        "name": "expat",
        "epoch": "0",
        "version": "2.10.0",
        "release": "3.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "expat-2.10.0-3.azl3.src.rpm",
    },
    "expat-libs-2.10.0-3.azl3.x86_64.rpm": {
        "sha256": "e9d1e19ddcfc9866ab306fa59f54ca99f70919c8e2ceed4ae855b593a005ca94",
        "name": "expat-libs",
        "epoch": "0",
        "version": "2.10.0",
        "release": "3.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "expat-2.10.0-3.azl3.src.rpm",
    },
    "libgcc-13.2.0-8.azl3.x86_64.rpm": {
        "sha256": "bdc9db5969e25c81a40c83751da638724f3be124c2cb1171b5b89c833b8289fb",
        "name": "libgcc",
        "epoch": "0",
        "version": "13.2.0",
        "release": "8.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "gcc-13.2.0-8.azl3.src.rpm",
    },
    "libpcre2-16-0-10.49-1.azl3.x86_64.rpm": {
        "sha256": "8f013f53a20ca0846b6b15bcb08f6dc85de32d874b3b4bcd2e05d1302eaae796",
        "name": "libpcre2-16-0",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
    "libpcre2-32-0-10.49-1.azl3.x86_64.rpm": {
        "sha256": "89a2d54a373174f18b0adfb371e65e7c5241c2e25e83f00fbffec4537b576a87",
        "name": "libpcre2-32-0",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
    "libpcre2-8-0-10.49-1.azl3.x86_64.rpm": {
        "sha256": "b5d915dfdbbda481836313f5a7e2b6eb27605b1f76c6f004209db4cdcf71f94f",
        "name": "libpcre2-8-0",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
    "libpcre2-posix2-10.49-1.azl3.x86_64.rpm": {
        "sha256": "8d1da4edc40f89851b31efdcc28758423cab87e95494bdb306a7dce7829b15c5",
        "name": "libpcre2-posix2",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
    "libstdc++-13.2.0-8.azl3.x86_64.rpm": {
        "sha256": "0da89ba505fccf527bb7c9e5b25ec11e9c73a9812d5c1b29e08c89e532121040",
        "name": "libstdc++",
        "epoch": "0",
        "version": "13.2.0",
        "release": "8.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "gcc-13.2.0-8.azl3.src.rpm",
    },
    "pcre2-10.49-1.azl3.x86_64.rpm": {
        "sha256": "338933bfb114f8c61e0ae315a2588b678041e804a1edaaa33227cc75f85b73dc",
        "name": "pcre2",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
    "pcre2-tools-10.49-1.azl3.x86_64.rpm": {
        "sha256": "af352678f563229d5f5739e7c216ab9e30e717bec016196af1e8b11957633215",
        "name": "pcre2-tools",
        "epoch": "0",
        "version": "10.49",
        "release": "1.azl3",
        "arch": "x86_64",
        "vendor": "Microsoft Corporation",
        "sourcerpm": "pcre2-10.49-1.azl3.src.rpm",
    },
}

EXPECTED_RPM_REQUIRES: dict[str, set[str]] = {
    "expat-2.10.0-3.azl3.x86_64.rpm": {
        "expat-libs = 2.10.0-3.azl3",
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.34)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libexpat.so.1()(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "expat-libs-2.10.0-3.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.25)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.36)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libgcc-13.2.0-8.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.3.2)(64bit)",
        "libc.so.6(GLIBC_2.34)(64bit)",
        "libc.so.6(GLIBC_2.35)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libpcre2-16-0-10.49-1.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.17)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.27)(64bit)",
        "libc.so.6(GLIBC_2.3)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libc.so.6(GLIBC_2.7)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libpcre2-32-0-10.49-1.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.17)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.27)(64bit)",
        "libc.so.6(GLIBC_2.3)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libc.so.6(GLIBC_2.7)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libpcre2-8-0-10.49-1.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.17)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.27)(64bit)",
        "libc.so.6(GLIBC_2.3)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libc.so.6(GLIBC_2.7)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libpcre2-posix2-10.49-1.azl3.x86_64.rpm": {
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libpcre2-8.so.0()(64bit)",
        "libpcre2-8.so.0(PCRE2_10.47)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "libstdc++-13.2.0-8.azl3.x86_64.rpm": {
        "ld-linux-x86-64.so.2()(64bit)",
        "ld-linux-x86-64.so.2(GLIBC_2.3)(64bit)",
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.17)(64bit)",
        "libc.so.6(GLIBC_2.18)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.25)(64bit)",
        "libc.so.6(GLIBC_2.26)(64bit)",
        "libc.so.6(GLIBC_2.3)(64bit)",
        "libc.so.6(GLIBC_2.3.2)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.32)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.34)(64bit)",
        "libc.so.6(GLIBC_2.36)(64bit)",
        "libc.so.6(GLIBC_2.38)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libc.so.6(GLIBC_2.6)(64bit)",
        "libc.so.6(GLIBC_2.7)(64bit)",
        "libgcc = 13.2.0-8.azl3",
        "libgcc_s.so.1()(64bit)",
        "libgcc_s.so.1(GCC_3.0)(64bit)",
        "libgcc_s.so.1(GCC_3.3)(64bit)",
        "libgcc_s.so.1(GCC_3.4)(64bit)",
        "libgcc_s.so.1(GCC_4.2.0)(64bit)",
        "libgcc_s.so.1(GCC_4.3.0)(64bit)",
        "libm.so.6()(64bit)",
        "libm.so.6(GLIBC_2.2.5)(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "pcre2-10.49-1.azl3.x86_64.rpm": {
        "libpcre2-8-0 = 10.49-1.azl3",
        "libpcre2-posix2 = 10.49-1.azl3",
        "pcre2-tools = 10.49-1.azl3",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
    "pcre2-tools-10.49-1.azl3.x86_64.rpm": {
        "libbz2.so.1.0()(64bit)",
        "libc.so.6()(64bit)",
        "libc.so.6(GLIBC_2.14)(64bit)",
        "libc.so.6(GLIBC_2.2.5)(64bit)",
        "libc.so.6(GLIBC_2.3)(64bit)",
        "libc.so.6(GLIBC_2.3.4)(64bit)",
        "libc.so.6(GLIBC_2.33)(64bit)",
        "libc.so.6(GLIBC_2.34)(64bit)",
        "libc.so.6(GLIBC_2.38)(64bit)",
        "libc.so.6(GLIBC_2.4)(64bit)",
        "libpcre2-16.so.0()(64bit)",
        "libpcre2-16.so.0(PCRE2_10.47)(64bit)",
        "libpcre2-32.so.0()(64bit)",
        "libpcre2-32.so.0(PCRE2_10.47)(64bit)",
        "libpcre2-8.so.0()(64bit)",
        "libpcre2-8.so.0(PCRE2_10.47)(64bit)",
        "libpcre2-posix.so.3()(64bit)",
        "libpcre2-posix.so.3(PCRE2_10.47)(64bit)",
        "libreadline.so.8()(64bit)",
        "libz.so.1()(64bit)",
        "rpmlib(CompressedFileNames) <= 3.0.4-1",
        "rpmlib(FileDigests) <= 4.6.0-1",
        "rpmlib(PayloadFilesHavePrefix) <= 4.0-1",
        "rpmlib(PayloadIsZstd) <= 5.4.18-1",
    },
}

EXPECTED_PAYLOAD_SHA256 = {
    "usr/bin/pcre2grep": "73170a651951f42d71f54b7fa610bdb0193f6ddd3a117bdb04b869e3465e9aab",
    "usr/bin/pcre2test": "5c78fc93b65379710fbed705a016c812bbde10b15b82c004f7d4762e1d21c3e7",
    "usr/bin/xmlwf": "c1df07f457653de68734f3ad45a7d23c647987908138743e19c5df71b914e9db",
    "usr/lib/libexpat.so.1.13.1": "06ea11813a786b3d68b8f34d641f95a1b2c72fc0bc3f89917d8122d479869228",
    "usr/lib/libgcc_s.so.1": "d957f41a32c4bfd56d9bc50e7a82698fd44c07406ee07dc5613a989fd879e3a0",
    "usr/lib/libpcre2-16.so.0.16.1": "52f528f578df8c48a3372a2f41cbf841214f4a05073299308e813d4a54ec2b23",
    "usr/lib/libpcre2-32.so.0.16.1": "be9e175676778f57dc799a402d040a4305d22ef7870f5dfa8d1c69de1551b5c4",
    "usr/lib/libpcre2-8.so.0.16.1": "a9970a7ba2f0e0a1fb9c6d1692f7980472d4a7edef86599465ad2e883cfbe337",
    "usr/lib/libpcre2-posix.so.3.0.9": "254428eaab600b373053bb50dfd9e7c6ce690495b27891860b93117e3af73e95",
    "usr/lib/libstdc++.so.6.0.32": "b741060d2799c85059ff3a442432c9f04b62bdf473c560de3c8be86726c80390",
    "usr/share/gcc-13.2.0/python/libstdcxx/__init__.py": "01ba4719c80b6fe911b091a7c05124b64eeece964e09c058ef8f9805daca546b",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/__init__.py": "05d705377a91373bf7699eaa24483ca841be698576fe43d65d149a36a557513f",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/printers.py": "2138bea3af00b8d722930ff9f325a7bcadd932c46f4dd736686d8cee8f984b57",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/xmethods.py": "ae4601abd9cc6477f5879aa65af9335c5593d54487bd6caea3111d09bded4a16",
}

EXPECTED_SYMLINKS = {
    "usr/lib/libexpat.so.1": "libexpat.so.1.13.1",
    "usr/lib/libpcre2-16.so.0": "libpcre2-16.so.0.16.1",
    "usr/lib/libpcre2-32.so.0": "libpcre2-32.so.0.16.1",
    "usr/lib/libpcre2-8.so.0": "libpcre2-8.so.0.16.1",
    "usr/lib/libpcre2-posix.so.3": "libpcre2-posix.so.3.0.9",
    "usr/lib/libstdc++.so.6": "libstdc++.so.6.0.32",
}

ARCHIVE_ALLOWED_FILES = {
    "usr/bin/pcre2grep",
    "usr/bin/pcre2test",
    "usr/bin/xmlwf",
    "usr/lib/libexpat.so.1.13.1",
    "usr/lib/libpcre2-16.so.0.16.1",
    "usr/lib/libpcre2-32.so.0.16.1",
    "usr/lib/libpcre2-8.so.0.16.1",
    "usr/lib/libpcre2-posix.so.3.0.9",
    "usr/lib64/libgcc_s.so.1",
    "usr/lib64/libstdc++.so.6.0.32",
    "usr/share/licenses/expat-libs/COPYING",
    "usr/share/licenses/libpcre2-16-0/LICENCE.md",
    "usr/share/licenses/libpcre2-32-0/LICENCE.md",
    "usr/share/licenses/libpcre2-8-0/COPYING",
    "usr/share/licenses/libpcre2-8-0/LICENCE.md",
    "usr/share/licenses/libpcre2-posix2/LICENCE.md",
    "usr/share/licenses/pcre2-tools/LICENCE.md",
    "usr/share/gcc-13.2.0/python/libstdcxx/__init__.py",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/__init__.py",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/printers.py",
    "usr/share/gcc-13.2.0/python/libstdcxx/v6/xmethods.py",
}

ARCHIVE_ALLOWED_SYMLINKS = {
    "usr/lib/libexpat.so.1": "libexpat.so.1.13.1",
    "usr/lib/libpcre2-16.so.0": "libpcre2-16.so.0.16.1",
    "usr/lib/libpcre2-32.so.0": "libpcre2-32.so.0.16.1",
    "usr/lib/libpcre2-8.so.0": "libpcre2-8.so.0.16.1",
    "usr/lib/libpcre2-posix.so.3": "libpcre2-posix.so.3.0.9",
    "usr/lib64/libstdc++.so.6": "libstdc++.so.6.0.32",
}

REQUIRED_DIRS = {
    ".",
    "./usr",
    "./usr/bin",
    "./usr/lib",
    "./usr/lib64",
    "./usr/share",
    "./usr/share/licenses",
    "./usr/share/licenses/expat-libs",
    "./usr/share/licenses/libpcre2-16-0",
    "./usr/share/licenses/libpcre2-32-0",
    "./usr/share/licenses/libpcre2-8-0",
    "./usr/share/licenses/libpcre2-posix2",
    "./usr/share/licenses/pcre2-tools",
    "./usr/share/gcc-13.2.0",
    "./usr/share/gcc-13.2.0/python",
    "./usr/share/gcc-13.2.0/python/libstdcxx",
    "./usr/share/gcc-13.2.0/python/libstdcxx/v6",
}

REQUIRED_FILES = set(ARCHIVE_ALLOWED_FILES - {"usr/lib64/libgcc_s.so.1", "usr/lib64/libstdc++.so.6.0.32"}) | {
    "usr/lib/libgcc_s.so.1",
    "usr/lib/libstdc++.so.6.0.32",
}

ALLOWED_DOC_PREFIXES = ("./usr/share/doc", "./usr/share/doc/expat", "./usr/share/doc/libpcre2-8-0", "./usr/share/man", "./usr/share/man/man1")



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

    with tempfile.TemporaryDirectory(prefix="gpg-check-") as gpg_home:
        gpg_out = subprocess.check_output(
            ["gpg", "--homedir", gpg_home, "--batch", "--show-keys", "--with-colons", str(cert_path)],
            text=True,
        )
    fingerprints = [
        line.split(":")[9]
        for line in gpg_out.splitlines()
        if line.startswith("fpr:") and len(line.split(":")) > 9
    ]
    if fingerprints != [MICROSOFT_RPM_CERT_FINGERPRINT]:
        raise RuntimeError(
            f"Microsoft RPM certificate fingerprint mismatch: {fingerprints} != {[MICROSOFT_RPM_CERT_FINGERPRINT]}"
        )

    subprocess.run(["rpm", "--dbpath", str(db_dir), "--initdb"], check=True)
    subprocess.run(["rpm", "--dbpath", str(db_dir), "--import", str(cert_path)], check=True)
    installed = subprocess.check_output(
        ["rpm", "--dbpath", str(db_dir), "-q", "gpg-pubkey", "--qf", "%{NAME}-%{VERSION}-%{RELEASE}\n"],
        text=True,
    ).splitlines()
    if installed != [MICROSOFT_RPM_PUBKEY_NVRA]:
        raise RuntimeError(f"Isolated trust store must contain strictly {MICROSOFT_RPM_PUBKEY_NVRA}, got {installed}")


def verify_rpm_signature_and_headers(rpm_path: Path, expected: dict[str, str], db_dir: Path) -> None:
    """Enforce isolated Microsoft GPG verification, exact RPM headers, and exact dependency closure."""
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

    requires_out = subprocess.check_output(
        ["rpm", "--dbpath", str(db_dir), "-qp", "--requires", str(rpm_path)],
        text=True,
    )
    actual_requires = {line.strip() for line in requires_out.splitlines() if line.strip()}
    expected_requires = EXPECTED_RPM_REQUIRES[rpm_path.name]
    if actual_requires != expected_requires:
        raise RuntimeError(
            f"RPM dependency mismatch for {rpm_path.name}: missing={sorted(expected_requires - actual_requires)}, extra={sorted(actual_requires - expected_requires)}"
        )


def validate_archive_listing(tv_output: str, rpm_name: str) -> None:
    """Reject hardlinks, device nodes, FIFOs, traversal, and disallowed symlinks in RPM CPIO listing."""
    allowed_files = {f"./{p}" for p in ARCHIVE_ALLOWED_FILES}
    allowed_symlinks = {f"./{p}" for p in ARCHIVE_ALLOWED_SYMLINKS}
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
            if target != ARCHIVE_ALLOWED_SYMLINKS[rel_key]:
                raise RuntimeError(f"Unexpected symlink target in {rpm_name}: {clean} -> {target}")
        else:
            clean = entry_part.rstrip("/")
            if ".." in Path(clean).parts or clean.startswith("/"):
                raise RuntimeError(f"Unsafe directory path in {rpm_name}: {clean}")
            if clean not in REQUIRED_DIRS and clean not in ALLOWED_DOC_PREFIXES:
                raise RuntimeError(f"Unexpected directory in {rpm_name}: {clean}")


def normalize_lib64_layout(stage_dir: Path) -> None:
    """Move extracted usr/lib64 files/symlinks into usr/lib so runtime /usr/lib64 -> lib symlink stays intact."""
    lib64_dir = stage_dir / "usr/lib64"
    if not lib64_dir.exists() and not lib64_dir.is_symlink():
        return
    if lib64_dir.is_symlink() or not lib64_dir.is_dir():
        raise RuntimeError(f"Invalid staged lib64 path: {lib64_dir}")
    lib_dir = stage_dir / "usr/lib"
    if lib_dir.is_symlink():
        raise RuntimeError(f"Staged usr/lib must not be a symlink: {lib_dir}")
    lib_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
    for item in sorted(lib64_dir.iterdir()):
        dest = lib_dir / item.name
        if dest.exists() or dest.is_symlink():
            raise RuntimeError(f"Collision normalizing usr/lib64/{item.name} into usr/lib")
        shutil.move(str(item), str(dest))
    lib64_dir.rmdir()


def validate_extracted_stage(stage_dir: Path) -> None:
    """Validate containment, file types, permissions, link counts, symlinks, and exact payload hashes."""
    stage_resolved = stage_dir.resolve()
    found_files: set[str] = set()
    found_symlinks: set[str] = set()

    for root, dirs, files in os.walk(stage_dir, topdown=True, followlinks=False):
        root_path = Path(root)
        # Verify directory itself is real and strictly contained.
        if root_path.is_symlink() or not root_path.resolve().is_relative_to(stage_resolved):
            raise RuntimeError(f"Uncontained or symlinked directory in stage: {root_path}")
        if (stage_dir / "usr/lib64").exists() or (stage_dir / "usr/lib64").is_symlink():
            raise RuntimeError("Unnormalized usr/lib64 path remaining in overlay stage")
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
                if st.st_mode & 0o022:
                    raise RuntimeError(f"Group/world writable bit forbidden on {rel}")
                if (st.st_mode & 0o444) != 0o444:
                    raise RuntimeError(f"Stage file must remain readable by non-root user 10001: {rel}")
                if (rel.startswith("usr/bin/") or ".so" in f_path.name) and (st.st_mode & 0o111) != 0o111:
                    raise RuntimeError(f"Executable/shared library missing execute permissions: {rel}")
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

    for strip_rel in ("usr/share/doc", "usr/share/man"):
        strip_dir = stage_dir / strip_rel
        if strip_dir.exists():
            shutil.rmtree(strip_dir)
    normalize_lib64_layout(stage_dir)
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

    for link_rel, target_name in EXPECTED_SYMLINKS.items():
        so_link = root / link_rel
        so_target = so_link.parent / target_name
        if not os.path.islink(so_link) or os.readlink(so_link) != target_name:
            raise RuntimeError(f"Unexpected runtime symlink target for {so_link}")
        if so_link.resolve() != so_target.resolve():
            raise RuntimeError(f"Symlink {so_link} does not resolve to {so_target}")

    lib64 = root / "usr/lib64"
    if not os.path.islink(lib64) or os.readlink(lib64) != "lib":
        raise RuntimeError(f"Expected {lib64} -> lib symlink")
    for lib64_rel, expected_target_rel in (
        ("usr/lib64/libexpat.so.1", "usr/lib/libexpat.so.1.13.1"),
        ("usr/lib64/libgcc_s.so.1", "usr/lib/libgcc_s.so.1"),
        ("usr/lib64/libpcre2-16.so.0", "usr/lib/libpcre2-16.so.0.16.1"),
        ("usr/lib64/libpcre2-32.so.0", "usr/lib/libpcre2-32.so.0.16.1"),
        ("usr/lib64/libpcre2-8.so.0", "usr/lib/libpcre2-8.so.0.16.1"),
        ("usr/lib64/libpcre2-posix.so.3", "usr/lib/libpcre2-posix.so.3.0.9"),
        ("usr/lib64/libstdc++.so.6", "usr/lib/libstdc++.so.6.0.32"),
    ):
        lib64_entry = root / lib64_rel
        expected_target = root / expected_target_rel
        if lib64_entry.resolve() != expected_target.resolve():
            raise RuntimeError(f"{lib64_entry} does not resolve to {expected_target}")

    patched_names = {meta["name"] for meta in EXPECTED_RPMS.values()}
    m1 = (root / "var/lib/rpmmanifest/container-manifest-1").read_text().splitlines()
    expected_m1 = sorted(
        f"{meta['name']}.{meta['version']}-{meta['release']}.{meta['arch']}"
        for meta in EXPECTED_RPMS.values()
    )
    m1_patched = [l for l in m1 if re.split(r"[.\t]", l, maxsplit=1)[0] in patched_names]
    if sorted(m1_patched) != expected_m1:
        raise RuntimeError(f"Invalid or duplicate container-manifest-1 patched entries: {m1_patched}")

    m2 = (root / "var/lib/rpmmanifest/container-manifest-2").read_text().splitlines()
    for group_pkgs, expected_vr, label in (
        ({"expat", "expat-libs"}, "2.10.0-3.azl3", "expat"),
        ({"libgcc", "libstdc++"}, "13.2.0-8.azl3", "gcc"),
        ({"pcre2", "pcre2-tools", "libpcre2-8-0", "libpcre2-16-0", "libpcre2-32-0", "libpcre2-posix2"}, "10.49-1.azl3", "pcre2"),
    ):
        rows = [l for l in m2 if l.split("\t", 1)[0] in group_pkgs]
        if len(rows) != len(group_pkgs) or not all(f"\t{expected_vr}\t" in l for l in rows):
            raise RuntimeError(f"Invalid or duplicate container-manifest-2 {label} entries: {rows}")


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
