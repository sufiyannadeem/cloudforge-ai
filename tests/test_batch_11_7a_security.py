"""Offline security contracts; none constitutes live Argo or KMS acceptance."""
import json
from pathlib import Path
import runpy
import pytest
ROOT=Path(__file__).resolve().parents[1]
plan=runpy.run_path(str(ROOT/'scripts/portfolio-plan.py'))

def test_budget_deducts_reserve_once_and_combines_cpu_stress_with_tax():
    c=json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_text());result=plan['evaluate'](c)
    assert result['total_credits_usd']=='194.68' and result['spend_envelope_usd']=='144.68'
    seven=next(s for s in result['scenarios'] if s['period']=='7-day')
    five=next(s for s in result['scenarios'] if s['period']=='5-day')
    assert seven['expected_preserves_reserve'] and not seven['combined_preserves_reserve']
    assert five['expected_preserves_reserve'] and five['combined_preserves_reserve']
    from decimal import Decimal as D
    assert D(seven['combined_stress_tax_envelope'])>D(seven['rds_surplus_stress_envelope'])
    assert D(seven['remaining_credits_expected'])>=D(50)
    assert result['status']=='NO-GO' and not result['billing_cap_enforced']
    for bad in ['144.68','NaN']:
        c['total_credits_usd']=bad
        with pytest.raises(ValueError):plan['evaluate'](c)

def test_complete_control_plane_and_only_serialized_rollouts_fit():
    c=plan['capacity']()
    assert len([x for x in c['system'] if x['name'].startswith('argocd-')])==7
    assert any(x['name']=='authenticated-egress-proxy' for x in c['system'])
    assert not c['phases']['UNSAFE-all-app-surge']['request_fit']
    assert not c['phases']['rolling-canary-bluegreen']['request_fit']
    assert c['proposed_phases']['rolling-canary-bluegreen']['request_fit']
    portfolio=runpy.run_path(str(ROOT/'tests/test_portfolio_profile.py'))
    docs=portfolio['base']['renderer'].render(portfolio['portfolio_config']())
    waves=[d['metadata']['annotations']['argocd.argoproj.io/sync-wave'] for d in docs if d['kind']=='Deployment']
    assert len(waves)==6 and len(set(waves))==6

def test_cmk_has_no_algorithm_or_wrong_key_fallback():
    folder=ROOT/'infrastructure/terraform/bootstrap'
    source=(folder/'s3.tf').read_text();policy=(folder/'state_cmk.tf').read_text()
    assert 'AES256' not in source and '#trivy:ignore:AVD-AWS-0132' not in source
    for guard in ['DenyKMSWithoutExactKey','DenyWrongExplicitKey','DenyWrongExplicitAlgorithm','DenyInsecureTransport']:assert guard in source
    assert 'bypass_policy_lockout_safety_check = false' in policy
    assert 'kms:ScheduleKeyDeletion' not in policy and 'kms:DisableKey' not in policy
    assert 'state_backend_writer_arns' in policy and 'kms:ViaService' in policy

def test_argo_cannot_reuse_app_routes_or_install_unreviewed_chart():
    import yaml
    f=ROOT/'infrastructure/terraform/environments/dev'
    assert not (f/'argocd_edge.tf').exists()
    edge=(f/'argocd_edge.tf.review-only').read_text();frontend=(f/'api_gateway.tf').read_text()
    assert 'enable_argocd_edge' not in frontend
    assert 'aws_lb_listener.internal_http.arn' in edge and 'aws_apigatewayv2_vpc_link.main.id' in edge
    assert '"integration.request.header.X-CloudForge-Edge-Service"' in edge and "'argocd'" in edge
    assert 'overwrite:header.x-cloudforge-edge-service' in frontend
    assert 'response_transfer_mode  = "STREAM"' in edge and 'type                    = "HTTP_PROXY"' in edge
    assert 'resource "aws_api_gateway_rest_api" "argocd"' in edge and 'resource "aws_apigatewayv2_api" "argocd"' not in edge
    assert 'resource "aws_lb"' not in edge and 'resource "aws_apigatewayv2_vpc_link"' not in edge
    assert 'aws_vpc_security_group_egress_rule' not in edge # no mixed inline/standalone SG ownership
    values=yaml.safe_load((ROOT/'deploy/portfolio/argocd-values.REVIEW-ONLY.yaml').read_text())
    assert values['configs']['cm']['admin.enabled']=='false'
    assert values['configs']['cm']['users.anonymous.enabled']=='false'
    assert values['configs']['rbac']['policy.default']=='role:no-access'
    assert values['configs']['cm']['oidc.config'] is None # blocked, not invented SSO
    assert not values['server']['ingress']['enabled'] and not values['createClusterRoles']
    service=yaml.safe_load((ROOT/'deploy/portfolio/argocd-edge-service.yaml').read_text())
    assert service['spec']['externalTrafficPolicy']=='Local'
    assert service['spec']['ports'][0]['port']==service['spec']['ports'][0]['targetPort']==service['spec']['ports'][0]['nodePort']==30444
