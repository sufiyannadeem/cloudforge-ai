"""Offline portfolio bounds; never proof of account eligibility or live capacity."""
import copy
import json
import runpy
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
plan=runpy.run_path(str(ROOT/'scripts/portfolio-plan.py'))
base=runpy.run_path(str(ROOT/'tests/test_deployment_foundation.py'))

def portfolio_config():
    c=base['config'].__wrapped__()
    c['state_kms_key_arn']='arn:aws:kms:eu-west-1:123456789012:key/00000000-0000-0000-0000-000000000001'
    c.update(deployment_profile='portfolio',database_auth='iam',public_origin='https://cloudforge.nadeemsufiyan.in',alb_subnet_cidrs=['10.40.10.0/24'],frontend_transport={'tls_secret':'fixture-frontend-tls'})
    c['roles'].update({name:'arn:aws:iam::123456789012:role/fixture-'+name for name in ['project-service','deployment-service','aiops-service','migrator','drift']})
    c['drift']['enabled']=True
    c['secrets']['cloudforge-drift-db']=dict(arn='arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-drift-Abcdef',properties={'DATABASE_URL':'DATABASE_URL'})
    c['reliability'].update(min_replicas=1,max_replicas=1)
    c['rollouts'].update(enabled=True,analysis_template='fixture-analysis')
    c['portfolio_egress']=dict(proxy_secrets={n:'fixture-proxy-'+n for n in ['infrastructure-service','finops-service','drift']},ca_configmap='fixture-proxy-ca',api_server_host='fixture.eks.amazonaws.com')
    return c

def test_cost_has_no_inferred_authority_or_credit_guarantee():
    data=json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_text());result=plan['evaluate'](data)
    assert result['status']=='NO-GO' and result['billing_cap_enforced'] is False
    planned=next(s for s in result['scenarios'] if s['period']=='108h-planned')
    five=next(s for s in result['scenarios'] if s['period']=='5-day')
    ten=next(s for s in result['scenarios'] if s['period']=='10-day')
    assert planned['expected_preserves_reserve'] and planned['stress_preserves_reserve']
    assert planned['combined_preserves_reserve'] and planned['aws_credit_preserves_reserve']
    assert five['expected_preserves_reserve'] and five['stress_preserves_reserve']
    assert not five['combined_preserves_reserve']  # 4w + tenant + operator exceeds $144.53 at 120h under combined stress + 18% tax
    assert result['spend_envelope_usd']=='144.53'
    assert not ten['expected_preserves_reserve'] and not ten['combined_preserves_reserve']
    ok=plan['evaluate_timing_and_cost_guardrail'](data,setup_hours=6,healthy_hours=96,teardown_hours=6)
    assert ok['preserves_50_reserve'] and ok['verdict']=='PASS_GUARDRAIL_NOT_DEPLOYMENT_AUTH'
    bad_setup=plan['evaluate_timing_and_cost_guardrail'](data,setup_hours=7,healthy_hours=96,teardown_hours=6)
    assert not bad_setup['preserves_50_reserve'] and bad_setup['verdict']=='ABORT_NO_GO'
    bad_healthy=plan['evaluate_timing_and_cost_guardrail'](data,setup_hours=6,healthy_hours=90,teardown_hours=6)
    assert not bad_healthy['preserves_50_reserve'] and bad_healthy['verdict']=='ABORT_NO_GO'
    for bad in ['NaN','-1','Infinity']:
        c=copy.deepcopy(data);c['rates'][0]['usd']=bad
        with pytest.raises(ValueError):plan['evaluate'](c)
    data['reserve_usd']='49'
    with pytest.raises(ValueError):plan['evaluate'](data)

def test_capacity_uses_all_six_apps_and_explicit_rollout_headroom():
    c=plan['capacity']()
    assert len(c['applications'])==6 and c['rag_request_mi']>c['onnx_observed_rss_mib']
    assert c['phases']['steady-with-tenant-and-drift']['request_fit']
    assert not c['phases']['rolling-canary-bluegreen']['request_fit']
    assert not c['phases']['migration-with-old-release']['request_fit']
    assert all(x['request_fit'] for x in c['proposed_phases'].values())
    assert not c['phases']['UNSAFE-all-app-surge']['request_fit']
    assert c['phases']['rolling-canary-bluegreen']['demand']['cpu_m']==4160
    assert 'MODEL_ONLY' in c['status']

def test_full_capabilities_and_egress_binding():
    docs=base['renderer'].render(portfolio_config())
    deps={x['metadata']['name']:x for x in docs if x['kind']=='Deployment'}
    assert len(deps)==6 and any(x['kind']=='CronJob' for x in docs)
    for name in ['infrastructure-service','finops-service']:
        pod=deps[name]['spec']['template']['spec'];container=pod['containers'][0]
        env={e['name']:e for e in container['env']}
        assert env['DATABASE_MAX_CONNS']['value']=='2'
        assert env['HTTPS_PROXY']['valueFrom']['secretKeyRef']['key']=='HTTPS_PROXY'
        assert env['CLOUDFORGE_PROXY_PRINCIPAL']['value']==name
        assert pod['securityContext']['runAsNonRoot']
    c=deps['aiops-service']['spec']['template']['spec']['containers'][0]
    assert c['resources']['requests']['memory']=='512Mi'
    assert all(x['spec'].get('replicas',1)==1 for x in deps.values())
    assert not any(x['metadata']['name']=='cloudforge-egress' for x in docs) # dependency deliberately unimplemented

@pytest.mark.parametrize('failure',['free','password','drift','rollouts','replicas','proxy','same-principal','inference'])
def test_incomplete_or_weakened_portfolio_rejected(failure):
    c=portfolio_config()
    if failure=='free':c['free_plan']=True
    if failure=='password':c['database_auth']='password'
    if failure=='drift':c['drift']['enabled']=False
    if failure=='rollouts':c['rollouts']['enabled']=False
    if failure=='replicas':c['reliability']['max_replicas']=2
    if failure=='proxy':del c['portfolio_egress']
    if failure=='same-principal':c['portfolio_egress']['proxy_secrets']['drift']=c['portfolio_egress']['proxy_secrets']['finops-service']
    if failure=='inference':c['inference']={'enabled':True}
    with pytest.raises((ValueError,KeyError)):base['renderer'].render(c)


def test_portfolio_quota_preserves_security_and_four_pod_rollouts():
    import yaml
    renderer=runpy.run_path(str(ROOT/'scripts/render-tenant-isolation.py'))
    c=json.loads((ROOT/'tests/fixtures/tenant-isolation-inputs.json').read_text())
    enterprise=renderer['render'](c);c['capacity_profile']='portfolio';portfolio=renderer['render'](c)
    eq={d['kind']+d['metadata']['name']:d for d in enterprise}
    pq={d['kind']+d['metadata']['name']:d for d in portfolio}
    for key in eq:
        if key.startswith('ResourceQuota'):continue
        assert eq[key]==pq[key]
    quota=next(d['spec']['hard'] for d in portfolio if d['kind']=='ResourceQuota')
    assert quota['pods']=='4' and quota['services.nodeports']=='0' and quota['services.loadbalancers']=='0'
    assert quota['requests.cpu']=='400m' and quota['requests.memory']=='512Mi'
