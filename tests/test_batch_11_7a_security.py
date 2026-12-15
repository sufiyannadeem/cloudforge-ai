"""Offline security contracts; none constitutes live Argo or KMS acceptance."""
import json
from pathlib import Path
import runpy
import pytest
ROOT=Path(__file__).resolve().parents[1]
plan=runpy.run_path(str(ROOT/'scripts/portfolio-plan.py'))

def test_budget_deducts_reserve_once_and_combines_cpu_stress_with_tax():
    c=json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_text());result=plan['evaluate'](c)
    assert result['total_credits_usd']=='194.53' and result['spend_envelope_usd']=='144.53'
    planned=next(s for s in result['scenarios'] if s['period']=='108h-planned')
    five=next(s for s in result['scenarios'] if s['period']=='5-day')
    assert five['expected_preserves_reserve'] and not five['combined_preserves_reserve']
    assert planned['expected_preserves_reserve'] and planned['combined_preserves_reserve']
    from decimal import Decimal as D
    assert D(five['combined_stress_tax_envelope'])>D(five['rds_surplus_stress_envelope'])
    assert D(five['remaining_credits_expected'])>=D(50)
    assert result['status']=='NO-GO' and not result['billing_cap_enforced']
    for bad in ['144.53','NaN']:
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


def test_review_only_argocd_edge_is_gated_by_default_and_isolated_when_enabled(tmp_path):
    import os
    import shutil
    import subprocess
    dev_dir = ROOT / 'infrastructure/terraform/environments/dev'
    if not shutil.which('terraform') or not (dev_dir / '.terraform/modules').is_dir() or not ((dev_dir / '.terraform/providers').is_dir() or os.getenv('TF_OFFLINE_PROVIDER_MIRROR')):
        pytest.skip('Terraform and cached dev/.terraform bundle required for review-only Argo edge plan test')
    work = tmp_path / 'dev_review_only'
    work.mkdir()
    for p in dev_dir.glob('*.tf'):
        shutil.copyfile(p, work / p.name)
    shutil.copyfile(dev_dir / '.terraform.lock.hcl', work / '.terraform.lock.hcl')
    shutil.copyfile(dev_dir / 'argocd_edge.tf.review-only', work / 'argocd_edge.tf')
    os.symlink(dev_dir / '.terraform', work / '.terraform')
    sec = (dev_dir / 'security.tftest.hcl').read_text()
    # Reuse the exact mock_provider/override/variables harness from security.tftest.hcl without duplicating fixtures.
    harness = sec[:sec.index('run "')]
    (work / 'argocd_review_only.tftest.hcl').write_text(harness + '''
run "review_only_argocd_edge_disabled_by_default" {
  command = plan
  assert {
    condition     = length(aws_lb_target_group.argocd) == 0 && length(aws_api_gateway_rest_api.argocd) == 0 && length(aws_api_gateway_integration.argocd) == 0 && length(aws_lb_listener_rule.argocd) == 0
    error_message = "Review-only Argo CD edge resources must stay disabled unless explicitly enabled."
  }
}

run "argocd_shared_edge_is_additive_and_routing_isolated" {
  command = plan
  override_resource {
    target          = aws_lb_listener.internal_http
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:listener/app/fixture/0000000000000001/0000000000000002" }
  }
  override_resource {
    target          = aws_lb.internal
    override_during = plan
    values          = { arn = "arn:aws:elasticloadbalancing:eu-west-1:123456789012:loadbalancer/app/fixture/0000000000000001" }
  }
  override_resource {
    target          = aws_apigatewayv2_vpc_link.main
    override_during = plan
    values          = { id = "vpclink-01234567" }
  }
  variables { enable_argocd_edge = true }
  assert {
    condition     = aws_lb_target_group.argocd[0].port == 30444 && aws_lb_target_group.argocd[0].protocol == "HTTPS" && aws_api_gateway_rest_api.argocd[0].disable_execute_api_endpoint
    error_message = "Argo requires isolated encrypted targets and custom domain only."
  }
  assert {
    condition     = aws_apigatewayv2_integration.frontend_proxy.request_parameters["overwrite:header.x-cloudforge-edge-service"] == "cloudforge" && alltrue([for integration in aws_api_gateway_integration.argocd : integration.request_parameters["integration.request.header.X-CloudForge-Edge-Service"] == "'argocd'" && integration.response_transfer_mode == "STREAM" && integration.timeout_milliseconds == 900000 && integration.type == "HTTP_PROXY" && integration.connection_id == aws_apigatewayv2_vpc_link.main.id && integration.integration_target == aws_lb.internal.arn])
    error_message = "Both APIs must overwrite caller routing headers; STREAM and shared private ALB/V2 link are mandatory."
  }
}
''')
    res = subprocess.run(['terraform', f'-chdir={work}', 'test', '-no-color'], capture_output=True, text=True, timeout=60)
    assert res.returncode == 0, f"{res.stdout}\n{res.stderr}"
