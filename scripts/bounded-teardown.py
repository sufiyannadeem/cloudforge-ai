#!/usr/bin/env python3
"""Bounded Teardown Authorization for CloudForge AI Solo Portfolio Mode.

Pre-authorizes exact teardown scope, inspects actual destroy plans after
provisioning, verifies canonical resource hashes against the scope, and strictly
enforces preservation of the $50 protected credit reserve inclusive of cleanup costs.

Execution remains disabled pending verified release authorization.
"""
from decimal import Decimal, ROUND_CEILING
from pathlib import Path
import argparse
import hashlib
import json
import re
import time
import uuid

import sys as _boundary_sys
from pathlib import Path as _BoundaryPath
_boundary_sys.path.insert(0, str(_BoundaryPath(__file__).resolve().parents[1] / "scripts"))
from secure_paths import operator_path, read_operator_bytes, write_operator_bytes


D = Decimal


def canonical_json(data: dict) -> str:
    """Format canonical JSON with sorted keys and no whitespace variation."""
    return json.dumps(data, sort_keys=True, separators=(',', ':'))


def validate_phase2c_window_and_cost(
    *,
    setup_hours: float = 6.0,
    healthy_hours: float = 96.0,
    teardown_hours: float = 6.0,
    elapsed_setup_hours: float = 0.0,
    spent_aws_credits_usd: str = '0.00',
    aws_hourly_usd: str = '0.74016',
    external_hourly_usd: str = '0.08641',
    credits_usd: str = '194.529533',
    required_reserve_usd: str = '50.00',
) -> dict:
    """Fail-closed Phase 2C check separating 96h healthy operation from 108h planned lifetime."""
    s_h, h_h, t_h, el_h = D(str(setup_hours)), D(str(healthy_hours)), D(str(teardown_hours)), D(str(elapsed_setup_hours))
    total_h = s_h + h_h + t_h
    if s_h < 0 or s_h > D('6'):
        raise ValueError(f'Setup reserve ({s_h}h) exceeds maximum 6h allocation')
    if el_h < 0 or el_h > D('6'):
        raise ValueError(f'Setup elapsed ({el_h}h) exceeded 6h cutoff; trigger abort teardown')
    if h_h < D('96'):
        raise ValueError(f'Healthy window ({h_h}h) below minimum 96h continuous SLA')
    if t_h < D('6'):
        raise ValueError(f'Teardown reserve ({t_h}h) below minimum 6h window')
    if total_h > D('108'):
        raise ValueError(f'Planned lifetime ({total_h}h) exceeds 108h maximum ceiling')

    spent = D(str(spent_aws_credits_usd))
    aws_h = D(str(aws_hourly_usd))
    ext_h = D(str(external_hourly_usd))
    credits = D(str(credits_usd))
    reserve = D(str(required_reserve_usd))
    cap = credits - reserve
    remaining_h = max(D('0'), total_h - el_h)

    proj_aws_stress_tax = (spent + aws_h * remaining_h + D('10') + D('6') + D('0.15') * remaining_h) * D('1.18')
    proj_ext_tax = (ext_h * total_h) * D('1.18')
    if proj_aws_stress_tax > cap:
        raise ValueError(f'Projected AWS credit burn + stress + 18% tax (${proj_aws_stress_tax.quantize(D(".01"), rounding=ROUND_CEILING)}) breaches ${cap} cap')
    if proj_aws_stress_tax + proj_ext_tax > cap:
        raise ValueError(f'Projected combined AWS + external cash + stress + 18% tax (${(proj_aws_stress_tax + proj_ext_tax).quantize(D(".01"), rounding=ROUND_CEILING)}) breaches ${cap} cap')

    return {
        'planned_hours': str(total_h),
        'setup_hours': str(s_h),
        'healthy_hours': str(h_h),
        'teardown_hours': str(t_h),
        'projected_aws_stress_tax_usd': str(proj_aws_stress_tax.quantize(D('.01'), rounding=ROUND_CEILING)),
        'projected_external_cash_tax_usd': str(proj_ext_tax.quantize(D('.01'), rounding=ROUND_CEILING)),
        'projected_combined_stress_tax_usd': str((proj_aws_stress_tax + proj_ext_tax).quantize(D('.01'), rounding=ROUND_CEILING)),
        'reserve_preserved': True,
    }


def preauthorize_teardown_scope(
    project_id: str,
    *,
    allowed_prefixes=None,
    allowed_namespaces=None,
    allowed_tags=None,
    protected_patterns=None,
    max_duration_seconds: int = 345600,
    allow_planned_108h: bool = False,
) -> dict:
    """Define the bounded scope of resources eligible for portfolio teardown."""
    if not re.fullmatch(r'[a-z0-9][a-z0-9-]{3,62}[a-z0-9]', project_id):
        raise ValueError('Invalid project_id format for portfolio scope')

    prefixes = sorted(allowed_prefixes or ['cloudforge-portfolio-', 'cf-portfolio-', f'{project_id}-', 'cf-'])
    namespaces = sorted(allowed_namespaces or ['cloudforge', 'monitoring', project_id])
    tags = allowed_tags or {'cloudforge.ai/portfolio-demo': 'active'}
    protected = sorted(protected_patterns or ['default-vpc', 'master-key', 'admin', 'prod', 'production', 'root'])

    max_allowed = 388800 if allow_planned_108h else 345600
    if max_duration_seconds <= 0 or max_duration_seconds > max_allowed:
        label = '108 hours (388800 seconds)' if allow_planned_108h else '96 hours (345600 seconds)'
        raise ValueError(f'Teardown authorization window cannot exceed {label}')

    scope_data = {
        'purpose': 'solo-portfolio-teardown-scope',
        'project_id': project_id,
        'allowed_prefixes': prefixes,
        'allowed_namespaces': namespaces,
        'allowed_tags': tags,
        'protected_patterns': protected,
        'max_duration_seconds': max_duration_seconds,
    }

    scope_sha256 = hashlib.sha256(canonical_json(scope_data).encode('utf-8')).hexdigest()
    scope_data['scope_sha256'] = scope_sha256
    return scope_data


def verify_destroy_plan(
    destroy_plan: dict,
    preauthorized_scope: dict,
    credit_evidence: dict,
    *,
    now: int = None,
) -> dict:
    """Verify an actual destroy plan against preauthorized scope and credit reserve."""
    if now is None:
        now = int(time.time())

    # 1. Verify Scope Integrity
    expected_scope_data = {k: v for k, v in preauthorized_scope.items() if k != 'scope_sha256'}
    expected_hash = hashlib.sha256(canonical_json(expected_scope_data).encode('utf-8')).hexdigest()
    if expected_hash != preauthorized_scope.get('scope_sha256'):
        raise ValueError('Preauthorized teardown scope integrity failure')

    # 2. Verify Project Binding
    if destroy_plan.get('project_id') != preauthorized_scope['project_id']:
        raise ValueError('Destroy plan project_id mismatch with preauthorized scope')

    resources = destroy_plan.get('resources')
    if not isinstance(resources, list) or len(resources) == 0:
        raise ValueError('Destroy plan contains no resources to teardown')

    prefixes = tuple(preauthorized_scope['allowed_prefixes'])
    namespaces = set(preauthorized_scope['allowed_namespaces'])
    allowed_tags = preauthorized_scope['allowed_tags']
    protected = preauthorized_scope['protected_patterns']

    # 3. Verify Every Resource in Destroy Plan
    for res in resources:
        name = res.get('name') or res.get('id') or ''
        res_ns = res.get('namespace', '')
        res_tags = res.get('tags', {})

        if not name:
            raise ValueError(f'Resource missing name and id: {res}')

        # Fail closed on protected patterns
        name_lower = name.lower()
        if any(p in name_lower for p in protected):
            raise ValueError(f'Protected resource cannot be targeted by portfolio teardown: {name}')

        # Must match allowed prefix, allowed namespace, or portfolio tags
        prefix_matched = any(name.startswith(p) for p in prefixes)
        ns_matched = res_ns in namespaces
        tag_matched = any(res_tags.get(k) == v for k, v in allowed_tags.items())

        if not (prefix_matched or ns_matched or tag_matched):
            raise ValueError(f'Resource outside preauthorized teardown boundary: {name}')

    # 4. Verify Credit Reserve Preservation ($50 Reserve + Cleanup Cost)
    try:
        current_credits = D(str(credit_evidence['current_credits_usd']))
        cleanup_cost = D(str(credit_evidence.get('cleanup_cost_usd', '6.00')))
        reserve = D(str(credit_evidence.get('required_reserve_usd', '50.00')))
    except (KeyError, ValueError, TypeError) as err:
        raise ValueError(f'Invalid credit evidence: {err}')

    if current_credits < reserve:
        raise ValueError(f'Current credits (${current_credits}) already below protected reserve (${reserve})')

    remaining_after_cleanup = current_credits - cleanup_cost
    if remaining_after_cleanup < reserve:
        raise ValueError(
            f'Teardown violates protected ${reserve} reserve: '
            f'remaining credits (${remaining_after_cleanup}) after cleanup (${cleanup_cost}) '
            f'would breach reserve'
        )

    # 5. Compute Plan Hash & Issue Receipt
    plan_data = {
        'project_id': destroy_plan['project_id'],
        'resources': sorted(
            [
                {
                    'type': r.get('type', 'generic'),
                    'name': r.get('name') or r.get('id'),
                    'namespace': r.get('namespace', ''),
                }
                for r in resources
            ],
            key=lambda x: (x['type'], x['namespace'], x['name']),
        ),
    }
    destroy_plan_sha256 = hashlib.sha256(canonical_json(plan_data).encode('utf-8')).hexdigest()

    duration = preauthorized_scope['max_duration_seconds']
    expires_at = now + duration

    receipt = {
        'receipt_id': str(uuid.uuid4()),
        'purpose': 'solo-portfolio-teardown',
        'project_id': preauthorized_scope['project_id'],
        'scope_sha256': preauthorized_scope['scope_sha256'],
        'destroy_plan_sha256': destroy_plan_sha256,
        'resource_count': len(resources),
        'current_credits_usd': str(current_credits),
        'cleanup_cost_usd': str(cleanup_cost),
        'projected_reserve_usd': str(remaining_after_cleanup),
        'reserve_guaranteed_usd': str(reserve),
        'status': 'AUTHORIZED',
        'issued_at': now,
        'expires_at': expires_at,
        'single_use': True,
    }
    return receipt


def execute_teardown(receipt: dict, destroy_plan: dict):
    """Execute destroy plan. Explicitly disabled pending verified release authorization."""
    raise ValueError(
        'Teardown execution disabled pending verified release approval and live deployment authorization'
    )


def main():
    parser = argparse.ArgumentParser(description='Bounded Teardown Scope & Destroy Plan Authorizer')
    subparsers = parser.add_subparsers(dest='command', required=True)

    p_scope = subparsers.add_parser('scope', help='Preauthorize teardown scope')
    p_scope.add_argument('--project-id', required=True, help='Portfolio project identifier')
    p_scope.add_argument('--max-hours', type=int, default=96, help='Max authorization window in hours (default: 96)')
    p_scope.add_argument('--output', type=operator_path, help='Output path for preauthorized scope JSON')

    p_verify = subparsers.add_parser('verify', help='Verify actual destroy plan against preauthorized scope')
    p_verify.add_argument('--scope', type=operator_path, required=True, help='Path to preauthorized scope JSON')
    p_verify.add_argument('--plan', type=operator_path, required=True, help='Path to destroy plan JSON')
    p_verify.add_argument('--credits', type=operator_path, required=True, help='Path to credit evidence JSON')
    p_verify.add_argument('--output', type=operator_path, help='Output path for teardown receipt JSON')

    args = parser.parse_args()

    if args.command == 'scope':
        scope = preauthorize_teardown_scope(
            project_id=args.project_id,
            max_duration_seconds=args.max_hours * 3600,
        )
        output_json = json.dumps(scope, indent=2)
        if args.output:
            write_operator_bytes(args.output, output_json.encode('utf-8'))
            print(f'Wrote preauthorized scope to {args.output}')
        else:
            print(output_json)

    elif args.command == 'verify':
        scope = json.loads(read_operator_bytes(args.scope).decode('utf-8'))
        plan = json.loads(read_operator_bytes(args.plan).decode('utf-8'))
        credits = json.loads(read_operator_bytes(args.credits).decode('utf-8'))
        receipt = verify_destroy_plan(plan, scope, credits)
        output_json = json.dumps(receipt, indent=2)
        if args.output:
            write_operator_bytes(args.output, output_json.encode('utf-8'))
            print(f'Wrote teardown authorization receipt to {args.output}')
        else:
            print(output_json)


if __name__ == '__main__':
    main()
