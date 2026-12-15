"""Tests for Solo Portfolio Governance: Release Authorization, Offline CA, and Bounded Teardown.
"""
from decimal import Decimal
from pathlib import Path
import os
import stat
import tempfile
import pytest

from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.x509.oid import ExtendedKeyUsageOID

import runpy

ROOT = Path(__file__).resolve().parents[1]
release_auth = runpy.run_path(str(ROOT / 'scripts/release-authorization.py'))
offline_ca = runpy.run_path(str(ROOT / 'scripts/generate-offline-ca.py'))
teardown = runpy.run_path(str(ROOT / 'scripts/bounded-teardown.py'))

validate_contract = release_auth['validate_contract']
authorize_execution = release_auth['authorize_execution']
DurableApprovalController = release_auth['DurableApprovalController']
generate_offline_ca = offline_ca['generate_offline_ca']
preauthorize_teardown_scope = teardown['preauthorize_teardown_scope']
verify_destroy_plan = teardown['verify_destroy_plan']
execute_teardown = teardown['execute_teardown']


def test_solo_portfolio_release_authorization():
    now = 1700000000
    receipt = {
        'id': 'rec-solo-portfolio-001',
        'purpose': 'solo-portfolio-demo',
        'source': 'a' * 40,
        'artifact_sha256': 'b' * 64,
        'scope_sha256': 'c' * 64,
        'run_id': 101,
        'run_attempt': 1,
        'requester': 42,
        'approver': 42,  # Permitted for solo-portfolio-demo when enrolled
        'issued_at': now,
        'expires_at': now + 345600,  # 96 hours max
    }
    expected = {
        'purpose': 'solo-portfolio-demo',
        'source': 'a' * 40,
        'artifact_sha256': 'b' * 64,
        'scope_sha256': 'c' * 64,
        'run_id': 101,
        'run_attempt': 1,
        'requester': 42,
    }

    # Should succeed for solo portfolio demo with enrolled approver
    validate_contract(
        receipt,
        expected,
        now=now + 100,
        independent_reviewers={42, 99},
        used_ids=set(),
        revoked_ids=set(),
    )

    # Production STILL rejects self-approval
    prod_receipt = dict(receipt, purpose='production', expires_at=now + 3600)
    prod_expected = dict(expected, purpose='production')
    with pytest.raises(ValueError, match='Independent approval required'):
        validate_contract(
            prod_receipt,
            prod_expected,
            now=now + 100,
            independent_reviewers={42, 99},
            used_ids=set(),
            revoked_ids=set(),
        )

    # Solo portfolio demo rejects window > 96 hours (345600 s)
    long_receipt = dict(receipt, expires_at=now + 345601)
    with pytest.raises(ValueError, match='Fresh bounded approval required'):
        validate_contract(
            long_receipt,
            expected,
            now=now + 100,
            independent_reviewers={42, 99},
            used_ids=set(),
            revoked_ids=set(),
        )

    # Execution remains disabled
    with pytest.raises(ValueError, match='execution disabled'):
        authorize_execution()


def test_offline_ca_and_leaf_certificates():
    with tempfile.TemporaryDirectory() as tmp_dir:
        out_dir = Path(tmp_dir) / 'certs'
        passphrase = 'secure-portfolio-ca-passphrase-2026'

        res = generate_offline_ca(
            output_dir=out_dir,
            passphrase=passphrase,
            days=30,
            app_namespace='cloudforge',
            monitoring_namespace='monitoring',
            allow_repo_write=True,
        )

        assert res['status'] == 'SUCCESS'
        assert (out_dir / 'ca' / 'ca.key').exists()
        assert (out_dir / 'ca' / 'ca.crt').exists()

        # Check permissions: directory 0o700, key 0o400, cert 0o444
        assert stat.S_IMODE((out_dir / 'ca' / 'ca.key').stat().st_mode) == 0o400
        assert stat.S_IMODE((out_dir / 'ca' / 'ca.crt').stat().st_mode) == 0o444

        # Verify Root CA key is encrypted
        ca_key_data = (out_dir / 'ca' / 'ca.key').read_bytes()
        with pytest.raises(TypeError):
            # Loading without password must fail for encrypted key
            serialization.load_pem_private_key(ca_key_data, password=None)

        # Loading with correct password succeeds
        ca_key = serialization.load_pem_private_key(ca_key_data, password=passphrase.encode())
        assert ca_key.key_size == 4096

        # Verify Root CA Cert
        ca_cert = x509.load_pem_x509_certificate((out_dir / 'ca' / 'ca.crt').read_bytes())
        assert ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is True
        assert ca_cert.extensions.get_extension_for_class(x509.KeyUsage).value.key_cert_sign is True

        # Check all 6 platform workloads + prometheus
        expected_workloads = {
            'project-service',
            'infrastructure-service',
            'deployment-service',
            'aiops-service',
            'finops-service',
            'frontend',
            'prometheus',
        }
        assert set(res['workloads']) == expected_workloads

        for wl_name in expected_workloads:
            wl_path = out_dir / wl_name
            assert (wl_path / 'tls.key').exists()
            assert (wl_path / 'tls.crt').exists()
            assert (wl_path / 'ca.crt').exists()

            assert stat.S_IMODE((wl_path / 'tls.key').stat().st_mode) == 0o400
            assert stat.S_IMODE((wl_path / 'tls.crt').stat().st_mode) == 0o444

            cert = x509.load_pem_x509_certificate((wl_path / 'tls.crt').read_bytes())
            # Basic constraints: CA=False
            assert cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False

            # Extended Key Usage: dual mTLS (serverAuth + clientAuth)
            eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
            assert ExtendedKeyUsageOID.SERVER_AUTH in eku
            assert ExtendedKeyUsageOID.CLIENT_AUTH in eku

            # SANs contain FQDN and loopback
            san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
            dns_names = san.get_values_for_type(x509.DNSName)
            ip_addrs = san.get_values_for_type(x509.IPAddress)
            assert 'localhost' in dns_names
            assert any(str(ip) == '127.0.0.1' for ip in ip_addrs)
            if wl_name != 'prometheus':
                assert f'{wl_name}.cloudforge.svc.cluster.local' in dns_names
            else:
                assert 'prometheus.monitoring.svc.cluster.local' in dns_names


def test_offline_ca_rejects_weak_passphrase_and_tracked_repo():
    with tempfile.TemporaryDirectory() as tmp_dir:
        # Weak passphrase
        with pytest.raises(ValueError, match='Root CA passphrase must be at least 16 characters'):
            generate_offline_ca(Path(tmp_dir), 'short')

    # Inside repo without allow_repo_write must fail
    repo_target = Path(__file__).resolve().parents[1] / 'scripts' / 'test-keys'
    with pytest.raises(ValueError, match='Refusing to write certificate key material'):
        generate_offline_ca(repo_target, 'passphrase-that-is-long-enough-12345', allow_repo_write=False)


def test_bounded_teardown_scope_and_verification():
    scope = preauthorize_teardown_scope(
        project_id='cf-portfolio-dev',
        max_duration_seconds=345600,
    )
    assert scope['project_id'] == 'cf-portfolio-dev'
    assert 'scope_sha256' in scope

    # Valid destroy plan matching prefixes and namespaces
    valid_plan = {
        'project_id': 'cf-portfolio-dev',
        'resources': [
            {'type': 'k8s_deployment', 'name': 'cloudforge-portfolio-project-service', 'namespace': 'cloudforge'},
            {'type': 'k8s_deployment', 'name': 'cloudforge-portfolio-finops-service', 'namespace': 'cloudforge'},
            {'type': 'aws_instance', 'name': 'cf-portfolio-dev-worker', 'tags': {'cloudforge.ai/portfolio-demo': 'active'}},
        ],
    }

    # Sufficient credits: $144.53 current credits, $6.00 cleanup, $50 reserve
    credit_evidence = {
        'current_credits_usd': '144.53',
        'cleanup_cost_usd': '6.00',
        'required_reserve_usd': '50.00',
    }

    receipt = verify_destroy_plan(valid_plan, scope, credit_evidence, now=1700000000)
    assert receipt['status'] == 'AUTHORIZED'
    assert receipt['project_id'] == 'cf-portfolio-dev'
    assert receipt['scope_sha256'] == scope['scope_sha256']
    assert receipt['resource_count'] == 3
    assert Decimal(receipt['projected_reserve_usd']) == Decimal('138.53')

    # Execution remains disabled
    with pytest.raises(ValueError, match='Teardown execution disabled'):
        execute_teardown(receipt, valid_plan)


def test_bounded_teardown_rejects_scope_violations_and_reserve_breach():
    scope = preauthorize_teardown_scope(project_id='cf-portfolio-dev')

    # 1. Rejects plan attempting to destroy protected resource
    protected_plan = {
        'project_id': 'cf-portfolio-dev',
        'resources': [
            {'type': 'aws_vpc', 'name': 'default-vpc-eu-west-1'},
        ],
    }
    credits_ok = {'current_credits_usd': '100.00', 'cleanup_cost_usd': '6.00', 'required_reserve_usd': '50.00'}
    with pytest.raises(ValueError, match='Protected resource cannot be targeted'):
        verify_destroy_plan(protected_plan, scope, credits_ok)

    # 2. Rejects resource outside preauthorized prefixes/tags/namespaces
    alien_plan = {
        'project_id': 'cf-portfolio-dev',
        'resources': [
            {'type': 'aws_s3_bucket', 'name': 'company-external-static-assets'},
        ],
    }
    with pytest.raises(ValueError, match='Resource outside preauthorized teardown boundary'):
        verify_destroy_plan(alien_plan, scope, credits_ok)

    # 3. Rejects plan when current credits already below reserve
    low_credits = {'current_credits_usd': '45.00', 'cleanup_cost_usd': '6.00', 'required_reserve_usd': '50.00'}
    valid_plan = {
        'project_id': 'cf-portfolio-dev',
        'resources': [{'name': 'cf-portfolio-dev-worker', 'namespace': 'cloudforge'}],
    }
    with pytest.raises(ValueError, match='already below protected reserve'):
        verify_destroy_plan(valid_plan, scope, low_credits)

    # 4. Rejects plan when cleanup cost causes reserve breach ($52 credits - $6 cleanup = $46 < $50)
    breaching_credits = {'current_credits_usd': '52.00', 'cleanup_cost_usd': '6.00', 'required_reserve_usd': '50.00'}
    with pytest.raises(ValueError, match='violates protected \\$50.00 reserve'):
        verify_destroy_plan(valid_plan, scope, breaching_credits)


def test_phase2c_108h_window_and_projected_cost_fail_closed():
    validate_window = teardown['validate_phase2c_window_and_cost']
    res = validate_window(setup_hours=6, healthy_hours=96, teardown_hours=6)
    assert res['planned_hours'] == '108' and res['reserve_preserved']
    scope_108 = preauthorize_teardown_scope(project_id='cf-portfolio-dev', max_duration_seconds=388800, allow_planned_108h=True)
    assert scope_108['max_duration_seconds'] == 388800
    with pytest.raises(ValueError, match='exceeds 6h allocation|exceeded 6h cutoff'):
        validate_window(elapsed_setup_hours=6.5)
    with pytest.raises(ValueError, match='below minimum 96h'):
        validate_window(healthy_hours=95)
    with pytest.raises(ValueError, match='exceeds 108h'):
        validate_window(setup_hours=6, healthy_hours=97, teardown_hours=6)
    with pytest.raises(ValueError, match='breaches'):
        validate_window(spent_aws_credits_usd='25.00')


def test_phase2c_iam_policies_and_role_distinction():
    import json
    iam_dir = ROOT / 'deploy/portfolio/phase2c/iam'
    files = sorted(iam_dir.glob('*.json'))
    assert len(files) == 6
    for p in files:
        raw = p.read_text()
        json.loads(raw)
        assert '"efs:' not in raw
        assert len(''.join(raw.split())) <= 6144
    boundary = json.loads((iam_dir / '01-deploy-permissions-boundary.json').read_text())
    effects = {s['Effect'] for s in boundary['Statement']}
    assert effects == {'Allow', 'Deny'}
    b_str = json.dumps(boundary)
    for sid in (
        'DenyMissingDeploymentRunSessionTag',
        'DenyProtectedOwnershipTagRemoval',
        'DenyMismatchedDeploymentRunTagWrite',
    ):
        assert sid in b_str
    assert '${aws:PrincipalTag/DeploymentRun}' in b_str
    for role in ('cloudforge-human-audit', 'cloudforge-human-change', 'cloudforge-deploy-keyless'):
        assert f'role/{role}' in b_str
    for cli_only in ('role/cloudforge-audit-keyless', 'role/cloudforge-change-keyless'):
        assert cli_only not in b_str
    trust = json.loads((iam_dir / '02-deploy-role-trust-keyless.json').read_text())
    t_stmt = trust['assume_role_policy_template']['Statement'][0]
    assert t_stmt['Principal']['AWS'].endswith(':role/cloudforge-human-change')
    assert 'sts:TagSession' in t_stmt['Action']
    assert t_stmt['Condition']['Bool']['aws:MultiFactorAuthPresent'] == 'true'
    assert t_stmt['Condition']['ForAllValues:StringEquals']['aws:TagKeys'] == ['DeploymentRun']
    p03 = json.dumps(json.loads((iam_dir / '03-deploy-state-iam-and-t3micro.json').read_text()))
    p04 = json.dumps(json.loads((iam_dir / '04-deploy-network-eks-compute.json').read_text()))
    p05 = json.dumps(json.loads((iam_dir / '05-deploy-data-edge-fixed.json').read_text()))
    for policy_str in (p03, p04, p05):
        assert 'cf-p2c-*' not in policy_str
        assert '${aws:PrincipalTag/DeploymentRun}' in policy_str
    assert 'aws:RequestTag/DeploymentRun' in p03 and 'aws:ResourceTag/DeploymentRun' in p03
    assert 't3.micro' in p03 and 'cf-portfolio-dev-db-*' in p03
    assert 'aws:ResourceTag/DeploymentRun' in p04 and 'cluster/cf-portfolio-dev-eks' in p04
    assert 'aws:ResourceTag/DeploymentRun' in p05 and 'db:cf-portfolio-dev-*' in p05


def test_phase2c_mocked_deploy_recovery_abort_and_teardown(tmp_path):
    import json, subprocess
    log = tmp_path / 'calls.log'
    mock_aws = tmp_path / 'mock_aws'
    mock_tf = tmp_path / 'mock_tf'
    mock_aws.write_text(f"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
open({repr(str(log))}, 'a').write('AWS ' + ' '.join(args) + '\\n')
cmd = ' '.join(args[:2])
if cmd == 'iam get-role':
    r = args[args.index('--role-name')+1]
    if r == os.environ.get('FAIL_DEPLOY_ROLE') and not os.path.exists({repr(str(tmp_path / 'role_created'))}):
        sys.exit(254)
    if '--query' in args and 'AssumeRolePolicyDocument' in args[args.index('--query')+1]:
        print(json.dumps({{'Version':'2012-10-17','Statement':[{{'Effect':'Allow','Principal':{{'AWS':'arn:aws:iam::933018172228:role/cloudforge-human-change'}},'Action':'sts:AssumeRole'}}]}}))
    else:
        print(r)
elif cmd == 'iam get-policy':
    sys.exit(254)
elif cmd == 'iam create-role':
    open({repr(str(tmp_path / 'role_created'))}, 'w').write('1')
elif cmd == 's3api head-bucket':
    sys.exit(254)
elif cmd == 'acm request-certificate':
    print('arn:aws:acm:eu-west-1:933018172228:certificate/11111111-1111-1111-1111-111111111111')
elif cmd == 'ssm get-parameter':
    print('ami-0123456789abcdef0')
elif cmd == 'ec2 create-security-group':
    print('sg-0123456789abcdef0')
elif cmd == 'ec2 run-instances':
    print('i-0op' if 'operator' in ' '.join(args) else 'i-0ten')
elif cmd == 'ec2 describe-instances':
    print('i-0op i-0ten')
""")
    mock_tf.write_text(f"""#!/usr/bin/env python3
import sys
args = sys.argv[1:]
open({repr(str(log))}, 'a').write('TF ' + ' '.join(args) + '\\n')
if 'output' in args and 'vpc_id' in args: print('vpc-0123')
elif 'output' in args and 'private_subnets' in args: print('["subnet-0123"]')
elif 'state' in args and 'list' in args: pass
""")
    os.chmod(mock_aws, 0o755)
    os.chmod(mock_tf, 0o755)
    tf_var_dir = tmp_path / 'vars'
    tf_var_dir.mkdir()
    (tf_var_dir / 'backend.hcl').write_text('bucket="x"\n')
    (tf_var_dir / 'portfolio.tfvars').write_text('project_name="cf-portfolio"\n')
    clock = tmp_path / 'clock.env'
    deploy_sh = str(ROOT / 'deploy/portfolio/phase2c/scripts/owner-phase2c-deploy.sh')
    teardown_sh = str(ROOT / 'deploy/portfolio/phase2c/scripts/owner-phase2c-teardown.sh')
    base_env = dict(os.environ, AWS_BIN=str(mock_aws), TF_BIN=str(mock_tf), TF_VAR_DIR=str(tf_var_dir),
                    CLOCK_FILE=str(clock), RUN_ID='test1', DEPLOYMENT_RUN_ID='cf-p2c-test1',
                    FAIL_DEPLOY_ROLE='cloudforge-deploy-keyless')

    # 1. Unapproved Gate 1 fails closed
    r0 = subprocess.run(['bash', deploy_sh], env=base_env, capture_output=True, text=True)
    assert r0.returncode == 2 and 'GATE_1_IAM_BOOTSTRAP' in r0.stdout

    # 2. Run through Gate 2 (starts T0 clock), interrupt before Gate 3
    env_g2 = dict(base_env, APPROVE_GATE_1_IAM_BOOTSTRAP='YES', APPROVE_OWNER_MFA_TRUST='YES',
                  APPROVE_GATE_2_START_T0_BOOTSTRAP_STORAGE_KMS='YES')
    r2 = subprocess.run(['bash', deploy_sh], env=env_g2, capture_output=True, text=True)
    assert r2.returncode == 2 and 'GATE_3_ACM_CERT' in r2.stdout
    t0_first = [l for l in clock.read_text().splitlines() if l.startswith('T0_EPOCH=')][0]

    # 3. Setup > 6h aborts fail-closed BEFORE Gate 3 ACM/apply
    t0_val = int(t0_first.split('=')[1])
    env_late = dict(env_g2, APPROVE_GATE_3_ACM_CERT='YES', NOW_EPOCH_OVERRIDE=str(t0_val + 7 * 3600))
    r_late = subprocess.run(['bash', deploy_sh], env=env_late, capture_output=True, text=True)
    assert r_late.returncode == 4 and 'ABORT GUARDRAIL' in r_late.stdout

    # 4. Resume within 6h through Gate 6; verify T0_EPOCH preserved (interruption recovery)
    env_all = dict(env_g2, APPROVE_GATE_3_ACM_CERT='YES', APPROVE_GATE_4_VPC_AND_T3MICRO_EC2='YES',
                   APPROVE_GATE_5_FULL_DEV_APPLY='YES', APPROVE_GATE_6_ACCEPTANCE='YES',
                   NOW_EPOCH_OVERRIDE=str(t0_val + 2 * 3600))
    r_all = subprocess.run(['bash', deploy_sh], env=env_all, capture_output=True, text=True)
    assert r_all.returncode == 0
    assert t0_first in clock.read_text() and 'GATE_6_DONE=1' in clock.read_text()

    # 5. Teardown enforces K8s confirmation gate, then destroys cluster/data before terminating standalone EC2s, then final VPC destroy
    r_td0 = subprocess.run(['bash', teardown_sh], env=base_env, capture_output=True, text=True)
    assert r_td0.returncode == 2 and 'CONFIRM_K8S_CLEANED' in r_td0.stdout
    log_before = log.read_text().splitlines()
    r_td = subprocess.run(['bash', teardown_sh], env=dict(base_env, CONFIRM_K8S_CLEANED='YES', CONFIRM_STAGE1_DESTROY='YES'),
                          capture_output=True, text=True)
    assert r_td.returncode == 0
    td_calls = log.read_text().splitlines()[len(log_before):]
    idx_stage1 = next(i for i, l in enumerate(td_calls) if 'TF ' in l and 'destroy' in l and '-target=aws_eks_cluster.main' in l)
    idx_term = next(i for i, l in enumerate(td_calls) if 'AWS ec2 terminate-instances' in l)
    idx_final = next(i for i, l in enumerate(td_calls) if 'TF ' in l and 'plan -destroy' in l)
    assert idx_stage1 < idx_term < idx_final
