#!/usr/bin/env python3
"""Offline Workload CA and Leaf Certificate Generator for CloudForge AI.

Generates encrypted offline root CA and distinct per-workload mTLS leaf certificates.
Enforces dual mTLS Extended Key Usage (serverAuth + clientAuth), exact SANs,
strict file permissions (0o700 dir, 0o400 keys, 0o444 certs), and prevents
storing unencrypted private keys or secret material inside git repository trees.
"""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import argparse
import base64
import ipaddress
import os
import re
import subprocess
import sys

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path, read_operator_bytes


ROOT = Path(__file__).resolve().parents[1]

WORKLOAD_PORTS = {
    'project-service': 8080,
    'infrastructure-service': 8081,
    'deployment-service': 8082,
    'aiops-service': 8090,
    'finops-service': 8091,
    'frontend': 3000,
}


def is_inside_repo_and_tracked(target_dir: Path) -> bool:
    """Check if target directory is within git repository and not ignored."""
    try:
        resolved_target = target_dir.resolve()
        resolved_root = ROOT.resolve()
        # If target is inside repository root
        if resolved_root in resolved_target.parents or resolved_target == resolved_root:
            # Check if git ignores it
            res = subprocess.run(
                ['git', 'check-ignore', '-q', str(resolved_target)],
                cwd=str(resolved_root),
                capture_output=True,
            )
            # Exit code 0 means git ignores it. Exit code 1 means git does not ignore it.
            return res.returncode != 0
        return False
    except Exception:
        return False



def write_new_material(path, data, mode):
    """Create certificate material exclusively with restrictive permissions."""
    path = operator_path(path)
    flags = (
        os.O_WRONLY | os.O_CREAT | os.O_EXCL
        | os.O_NOFOLLOW | os.O_NONBLOCK
    )
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
        os.fchmod(stream.fileno(), mode)


def generate_offline_ca(
    output_dir: Path,
    passphrase: str,
    *,
    days: int = 30,
    app_namespace: str = 'cloudforge',
    monitoring_namespace: str = 'monitoring',
    allow_repo_write: bool = False,
):
    """Generate an encrypted Root CA and signed leaf mTLS certificates for all workloads."""
    if not passphrase or len(passphrase) < 16:
        raise ValueError('Root CA passphrase must be at least 16 characters')
    if days <= 0 or days > 365:
        raise ValueError('Validity duration must be between 1 and 365 days')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', app_namespace):
        raise ValueError('Invalid app namespace')
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]*', monitoring_namespace):
        raise ValueError('Invalid monitoring namespace')

    output_dir = operator_path(output_dir)
    if not allow_repo_write and is_inside_repo_and_tracked(output_dir):
        raise ValueError(
            'Refusing to write certificate key material inside tracked repository path. '
            'Specify an external directory or a path matched by .gitignore.'
        )

    # Ensure secure directory permissions
    output_dir.mkdir(mode=0o700, exist_ok=False)

    now = datetime.now(timezone.utc)
    ca_expiry = now + timedelta(days=days)

    # 1. Generate 4096-bit RSA Root CA key
    ca_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=4096,
    )

    ca_subject = x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, 'CloudForge Offline Root CA'),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'CloudForge AI'),
        x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Security Governance'),
    ])

    ca_cert = (
        x509.CertificateBuilder()
        .subject_name(ca_subject)
        .issuer_name(ca_subject)
        .public_key(ca_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(ca_expiry)
        .add_extension(
            x509.BasicConstraints(ca=True, path_length=1),
            critical=True,
        )
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                key_cert_sign=True,
                crl_sign=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )

    # Serialize root CA
    ca_key_bytes = ca_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.BestAvailableEncryption(passphrase.encode('utf-8')),
    )
    ca_cert_bytes = ca_cert.public_bytes(serialization.Encoding.PEM)

    ca_dir = output_dir / 'ca'
    ca_dir.mkdir(mode=0o700, exist_ok=False)

    ca_key_path = ca_dir / 'ca.key'
    ca_cert_path = ca_dir / 'ca.crt'

    write_new_material(ca_key_path, ca_key_bytes, 0o400)

    write_new_material(ca_cert_path, ca_cert_bytes, 0o444)

    # Workload list: 6 platform services + prometheus monitoring
    workloads = []
    for svc in sorted(WORKLOAD_PORTS):
        workloads.append({
            'name': svc,
            'namespace': app_namespace,
            'fqdn': f'{svc}.{app_namespace}.svc.cluster.local',
            'sans': [
                f'{svc}.{app_namespace}.svc.cluster.local',
                f'{svc}.{app_namespace}.svc',
                f'{svc}.{app_namespace}',
                svc,
                'localhost',
            ],
            'ip_sans': ['127.0.0.1'],
        })

    workloads.append({
        'name': 'prometheus',
        'namespace': monitoring_namespace,
        'fqdn': f'prometheus.{monitoring_namespace}.svc.cluster.local',
        'sans': [
            f'prometheus.{monitoring_namespace}.svc.cluster.local',
            f'prometheus.{monitoring_namespace}.svc',
            f'prometheus.{monitoring_namespace}',
            'prometheus',
            'localhost',
        ],
        'ip_sans': ['127.0.0.1'],
    })

    generated_manifests = []
    generated_workloads = {}

    for wl in workloads:
        wl_name = wl['name']
        wl_ns = wl['namespace']
        wl_dir = output_dir / wl_name
        wl_dir.mkdir(mode=0o700, exist_ok=False)

        # 2048-bit RSA key for leaf mTLS
        leaf_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )

        leaf_subject = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, wl['fqdn']),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, 'CloudForge AI'),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, 'Workload mTLS'),
        ])

        san_list = [x509.DNSName(dns) for dns in wl['sans']] + [
            x509.IPAddress(ipaddress.ip_address(ip)) for ip in wl['ip_sans']
        ]

        leaf_cert = (
            x509.CertificateBuilder()
            .subject_name(leaf_subject)
            .issuer_name(ca_subject)
            .public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(ca_expiry)
            .add_extension(
                x509.BasicConstraints(ca=False, path_length=None),
                critical=True,
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True,
                    key_encipherment=True,
                    content_commitment=False,
                    data_encipherment=False,
                    key_agreement=False,
                    key_cert_sign=False,
                    crl_sign=False,
                    encipher_only=False,
                    decipher_only=False,
                ),
                critical=True,
            )
            .add_extension(
                x509.ExtendedKeyUsage([
                    ExtendedKeyUsageOID.SERVER_AUTH,
                    ExtendedKeyUsageOID.CLIENT_AUTH,
                ]),
                critical=False,
            )
            .add_extension(
                x509.SubjectAlternativeName(san_list),
                critical=False,
            )
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(leaf_key.public_key()),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )

        leaf_key_bytes = leaf_key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
        leaf_cert_bytes = leaf_cert.public_bytes(serialization.Encoding.PEM)

        leaf_key_path = wl_dir / 'tls.key'
        leaf_cert_path = wl_dir / 'tls.crt'
        leaf_ca_path = wl_dir / 'ca.crt'

        write_new_material(leaf_key_path, leaf_key_bytes, 0o400)

        write_new_material(leaf_cert_path, leaf_cert_bytes, 0o444)

        write_new_material(leaf_ca_path, ca_cert_bytes, 0o444)

        secret_name = f'{wl_name}-tls-credentials'
        secret_manifest = {
            'apiVersion': 'v1',
            'kind': 'Secret',
            'metadata': {
                'name': secret_name,
                'namespace': wl_ns,
                'labels': {
                    'app.kubernetes.io/managed-by': 'cloudforge-offline-ca',
                    'app.kubernetes.io/part-of': 'cloudforge-ai',
                },
            },
            'type': 'kubernetes.io/tls',
            'data': {
                'tls.key': base64.b64encode(leaf_key_bytes).decode('ascii'),
                'tls.crt': base64.b64encode(leaf_cert_bytes).decode('ascii'),
                'ca.crt': base64.b64encode(ca_cert_bytes).decode('ascii'),
            },
        }
        generated_manifests.append(secret_manifest)
        generated_workloads[wl_name] = {
            'dir': str(wl_dir),
            'secret_name': secret_name,
            'namespace': wl_ns,
            'fqdn': wl['fqdn'],
        }

    # ConfigMap for monitoring trust anchor
    monitoring_ca_cm = {
        'apiVersion': 'v1',
        'kind': 'ConfigMap',
        'metadata': {
            'name': 'cloudforge-monitoring-ca',
            'namespace': monitoring_namespace,
            'labels': {
                'app.kubernetes.io/managed-by': 'cloudforge-offline-ca',
                'app.kubernetes.io/part-of': 'cloudforge-ai',
            },
        },
        'data': {
            'ca.crt': ca_cert_bytes.decode('utf-8'),
        },
    }
    generated_manifests.append(monitoring_ca_cm)

    return {
        'status': 'SUCCESS',
        'output_dir': str(output_dir),
        'ca_dir': str(ca_dir),
        'ca_cert_path': str(ca_cert_path),
        'ca_expiry_iso': ca_expiry.isoformat(),
        'workloads': generated_workloads,
        'manifests': generated_manifests,
    }


def main():
    parser = argparse.ArgumentParser(description='Offline Workload CA and Leaf Certificate Generator')
    parser.add_argument('--output-dir', type=operator_path, required=True, help='Directory to store generated keys and certs')
    parser.add_argument('--passphrase-file', type=operator_path, help='Path to file containing root CA passphrase')
    parser.add_argument('--days', type=int, default=30, help='Validity period in days (default: 30)')
    parser.add_argument('--app-namespace', default='cloudforge', help='Application namespace (default: cloudforge)')
    parser.add_argument('--monitoring-namespace', default='monitoring', help='Monitoring namespace (default: monitoring)')
    parser.add_argument('--allow-repo-write', action='store_true', help='Allow writing inside repo for testing only')
    args = parser.parse_args()

    if args.passphrase_file:
        passphrase = read_operator_bytes(args.passphrase_file).decode('utf-8').strip()
    else:
        passphrase = os.environ.get('CLOUDFORGE_CA_PASSPHRASE', '')
        if not passphrase:
            import getpass
            passphrase = getpass.getpass('Enter Root CA passphrase (min 16 chars): ')

    try:
        result = generate_offline_ca(
            output_dir=args.output_dir,
            passphrase=passphrase,
            days=args.days,
            app_namespace=args.app_namespace,
            monitoring_namespace=args.monitoring_namespace,
            allow_repo_write=args.allow_repo_write,
        )
        print(f"Generated offline CA and {len(result['workloads'])} leaf credentials in {result['output_dir']}")
    except Exception as exc:
        print(f"Error generating offline CA: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == '__main__':
    main()
