import runpy
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
PKI = runpy.run_path(
    str(ROOT / "deploy/release/valkey-core/pki.py")
)

validate = PKI["validated_endpoint"]
cli_base = PKI["cli_base"]


def options(**overrides):
    values = {
        "host": "argocd-redis",
        "port": 6380,
        "server_ca_path": "/app/config/redis-tls/ca.crt",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.mark.parametrize("host", [
    "--help",
    "-h",
    "redis;echo",
    "redis\nhost",
    "redis/host",
    "",
    "a..b",
    "a" * 64,
])
def test_invalid_hostname(host):
    with pytest.raises(ValueError):
        validate(options(host=host))


@pytest.mark.parametrize("port", [
    0, -1, 65536, "6380", True
])
def test_invalid_port(port):
    with pytest.raises(ValueError):
        validate(options(port=port))


@pytest.mark.parametrize("path", [
    "/etc/passwd",
    "../ca.crt",
    "--help",
])
def test_unapproved_ca_path(path):
    with pytest.raises(ValueError):
        validate(options(server_ca_path=path))


@pytest.mark.parametrize("host", [
    "127.0.0.1",
    "::1",
    "argocd-redis",
    "argocd-redis.argocd.svc",
])
def test_valid_endpoint(host):
    assert validate(options(host=host)) == (host, "6380")


def test_relative_executable_denied():
    with pytest.raises(ValueError):
        cli_base(options(), None, None, None, test_cli="./fakecli")


def test_writable_executable_denied(tmp_path):
    executable = tmp_path / "fakecli"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o775)

    with pytest.raises(ValueError, match="Writable executable"):
        cli_base(
            options(),
            None, None, None, test_cli=str(executable)
        )


def test_valid_absolute_arguments():
    import tempfile
    with tempfile.TemporaryDirectory(prefix='.pki-unit-',dir=ROOT) as directory:
        tmp_path=Path(directory)
        executable = tmp_path / "fakecli"
        executable.write_text("#!/bin/sh\nexit 0\n")
        executable.chmod(0o755)

        paths = []
        for name in ("ca.crt", "tls.crt", "tls.key"):
            p = tmp_path / name
            p.write_text("synthetic fixture")
            p.chmod(0o600)
            paths.append(p)

        result = cli_base(options(), *paths, test_cli=str(executable))

        assert result == [
            str(executable), "--tls",
            "--cacert", str(paths[0]),
            "--cert", str(paths[1]),
            "--key", str(paths[2]),
            "-h", "argocd-redis", "-p", "6380"
        ]


def test_symlinked_cli_denied(tmp_path):
    executable = tmp_path / "cli"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o700)

    link = tmp_path / "linked-cli"
    link.symlink_to(executable)

    with pytest.raises(ValueError):
        cli_base(options(), None, None, None, test_cli=str(link))


def test_writable_cli_ancestor_denied(tmp_path):
    directory = tmp_path / "unsafe"
    directory.mkdir()
    directory.chmod(0o777)

    executable = directory / "cli"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o700)

    with pytest.raises(ValueError):
        cli_base(
            options(),
            None, None, None, test_cli=str(executable)
        )


@pytest.mark.parametrize("kind", [
    "symlink", "hardlink", "writable"
])
def test_unsafe_tls_input_denied(tmp_path, kind):
    import os

    executable = tmp_path / "cli"
    executable.write_text("#!/bin/sh\nexit 0\n")
    executable.chmod(0o700)

    original = tmp_path / "original.crt"
    original.write_text("synthetic fixture")
    original.chmod(0o600)

    target = tmp_path / "ca.crt"

    if kind == "symlink":
        target.symlink_to(original)
    elif kind == "hardlink":
        os.link(original, target)
    else:
        target.write_text("synthetic fixture")
        target.chmod(0o666)

    with pytest.raises(ValueError):
        cli_base(
            options(),
            target, original, original, test_cli=str(executable)
        )


def test_production_cli_override_denied(tmp_path):
    import subprocess
    import sys

    marker = tmp_path / "executed"
    executable = tmp_path / "fakecli"
    executable.write_text(
        "#!/bin/sh\ntouch " + str(marker) + "\n"
    )
    executable.chmod(0o700)

    result = subprocess.run(
        [
            sys.executable, "-I",
            str(ROOT / "deploy/release/valkey-core/pki.py"),
            str(tmp_path / "state"), "finalize",
            "--cli", str(executable),
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )

    assert result.returncode == 2
    assert "unrecognized arguments" in result.stderr
    assert not marker.exists()
    assert not (tmp_path / "state").exists()
