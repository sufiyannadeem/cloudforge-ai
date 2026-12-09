import copy,json,runpy,time,hashlib
from pathlib import Path
import pytest
ROOT=Path(__file__).resolve().parents[1]
pre=runpy.run_path(str(ROOT/'scripts/free-plan-eligibility.py'))


def fixture():
    now=1000
    change={'address':'aws_instance.fixture','type':'aws_instance','change':{'after':{'instance_type':'m7i-flex.large','ami':'ami-fixture'},'after_unknown':{}}}
    scope=hashlib.sha256(json.dumps({'type':change['type'],'after':change['change']['after']},sort_keys=True,separators=(',',':')).encode()).hexdigest()
    policy={'free_plan_required':True,'allow_plan_upgrade':False,'days':4,'account_id':'123456789012','resource_types':{'aws_instance':{'critical_fields':['instance_type','ami']}}}
    evidence={'accountPlanType':'FREE','accountPlanStatus':'ACTIVE','accountId':policy['account_id'],'observed_at':now,'accountPlanExpirationEpoch':now+6*86400,'accountPlanRemainingCredits':{'amount':'194.53','unit':'USD'},'combined_total_usd':'115.31','all_costs_covered_by_eligible_credits':True,'external_cash_usd':'0.00','automatic_upgrade_excluded':True,'independent_witness_verified':True,'capacity_verified':True,'quotas':{'ec2_standard_vcpu':{'required':8,'available':8,'verified':True}},'features':{'aws_instance':{'eligible':True,'credit_eligible':True,'account_verified':True}},'free_tier_instance_types':['m7i-flex.large'],'resource_attestations':{change['address']:{'scope_sha256':scope,'account_verified':True}}}
    return {'resource_changes':[change]},evidence,policy,now


def test_synthetic_eligibility_is_never_execution_authority():
    p,e,policy,now=fixture();result=pre['assess'](p,e,policy,now)
    assert result['status']=='ELIGIBLE_FOR_INDEPENDENT_REVIEW' and not result['execution_allowed']


@pytest.mark.parametrize('key,value',[('accountPlanType','PAID'),('accountPlanStatus','EXPIRED'),('observed_at',0),('accountPlanExpirationEpoch',1001),('external_cash_usd','0.01'),('automatic_upgrade_excluded',False),('independent_witness_verified',False),('capacity_verified',False),('accountPlanRemainingCredits',{'amount':'150','unit':'USD'}),('combined_total_usd','144.54')])
def test_missing_paid_stale_cash_quota_credit_or_identity_denies(key,value):
    p,e,policy,now=fixture();e[key]=value
    assert pre['assess'](p,e,policy,now)['status']=='NO-GO'


def test_unknown_type_shape_changed_scope_and_unresolved_values_deny():
    p,e,policy,now=fixture()
    for shape in ['m6a.xlarge','m6a.2xlarge','unknown']:
        changed=copy.deepcopy(p);changed['resource_changes'][0]['change']['after']['instance_type']=shape
        assert pre['assess'](changed,e,policy,now)['status']=='NO-GO'
    changed=copy.deepcopy(p);changed['resource_changes'][0]['type']='aws_unreviewed_feature'
    assert pre['assess'](changed,e,policy,now)['status']=='NO-GO'
    changed=copy.deepcopy(p);changed['resource_changes'][0]['change']['after_unknown']['ami']=True
    assert pre['assess'](changed,e,policy,now)['status']=='NO-GO'
    e['quotas']['ec2_standard_vcpu']['available']=7
    assert pre['assess'](p,e,policy,now)['status']=='NO-GO'


def test_consolidated_renderer_wires_exact_monitoring_once():
    base=runpy.run_path(str(ROOT/'tests/test_portfolio_profile.py'))
    config=base['portfolio_config']();names=['frontend','project-service','infrastructure-service','deployment-service','aiops-service','finops-service']
    monitor=dict(namespace=config['monitoring_namespace'],deployment_name='prometheus',client_identity='prometheus.'+config['monitoring_namespace']+'.svc.cluster.local',certificate_secret='fixture-monitor-leaf',bearer_token_secret='fixture-evidence-token')
    config['workload_tls']=dict(image='ghcr.io/sufiyannadeem/cloudforge-ai/security-runtime@sha256:'+'a'*64,certificate_secrets={n:'fixture-'+n+'-tls' for n in names},namespace='cloudforge',monitoring=monitor)
    docs=base['base']['renderer'].render(config)
    for d in docs:
        if d['kind']=='Deployment' and d['metadata']['name'] in names:
            assert len([c for c in d['spec']['template']['spec']['containers'] if c['name']=='workload-tls'])==1
    cm=next(d for d in docs if d['kind']=='ConfigMap' and d['metadata']['name']=='deployment-service-tls-runtime')
    assert monitor['client_identity'] in json.loads(cm['data']['config.json'])['allowed_peers']
    helper=runpy.run_path(str(ROOT/'scripts/integrate-workload-tls.py'))
    bundle=helper['monitoring_bindings'](monitor);job=bundle['scrape_configs'][0]
    assert job['scheme']=='https' and job['tls_config']['server_name']=='deployment-service.cloudforge.svc.cluster.local'
    assert 'insecure_skip_verify' not in job['tls_config'] and job['authorization']['credentials_file'].endswith('authorization-token')
    broken=copy.deepcopy(config);broken['workload_tls'].pop('monitoring')
    with pytest.raises(ValueError):base['base']['renderer'].render(broken)


def test_four_day_free_plan_cost_capacity_and_no_activation():
    model=runpy.run_path(str(ROOT/'scripts/portfolio-free-plan-model.py'))
    c=json.loads((ROOT/'deploy/portfolio/cost-inputs.json').read_bytes());result=model['evaluate'](c)
    assert c['initial_planning_days']==result['days']==4
    m7={x['workers']:x for x in result['candidates'] if x['shape']=='m7i-flex.large'}
    assert not m7[2]['phases']['steady-with-tenant-and-drift']['aggregate_fit']
    assert m7[3]['phases']['rolling-canary-bluegreen']['aggregate_fit']
    assert not m7[4]['phases']['steady-with-tenant-and-drift']['guaranteed_baseline_cpu_fit']
    assert all(not x['account_eligibility_verified'] for x in result['candidates'])
    assert m7[3]['four_day_cost']['combined_preserves_reserve']
    assert 'm7i-flex.large' in (ROOT/'infrastructure/terraform/environments/dev/portfolio.tf').read_text()


def test_monitoring_patch_merges_into_prometheus_cleanly():
    render_mod = runpy.run_path(str(ROOT/'scripts/render-preview-monitoring.py'))
    helper = runpy.run_path(str(ROOT/'scripts/integrate-workload-tls.py'))
    cfg = json.loads((ROOT/'deploy/preview/monitoring-bindings.template.json').read_text())
    cfg.update(storage_class='fixture-encrypted-ebs', ca_configmap='fixture-ca', api_server_cidrs=['10.40.10.5/32'],
               grafana_admin_secret='fixture-grafana-admin', alertmanager_identity_secret='fixture-alert-identity', alertmanager_webhook_tls_secret='fixture-alert-client')
    cfg['tls_secrets'] = {n: 'fixture-' + n + '-tls' for n in render_mod['PORTS']}
    cfg['preseeded_secret_keys'] = {n: ['tls.crt', 'tls.key'] for n in cfg['tls_secrets'].values()}
    cfg['preseeded_secret_keys'].update({'fixture-grafana-admin': ['admin-user', 'admin-password'], 'fixture-alert-identity': ['CLOUDFORGE_ALERTMANAGER_KEY'], 'fixture-alert-client': ['ca.crt', 'tls.crt', 'tls.key']})
    docs = render_mod['render'](cfg)
    prom_dep = next(d for d in docs if d['kind'] == 'Deployment' and d['metadata']['name'] == 'prometheus')
    monitor_cfg = dict(namespace='monitoring', deployment_name='prometheus', client_identity='prometheus.monitoring.svc.cluster.local', certificate_secret='fixture-monitor-leaf', bearer_token_secret='fixture-evidence-token')
    bundle = helper['monitoring_bindings'](monitor_cfg)
    merged = helper['merge_monitoring_patch'](prom_dep, bundle['pod_patch'])
    prom_c = merged['spec']['template']['spec']['containers'][0]
    assert prom_c['securityContext']['readOnlyRootFilesystem'] is True
    assert prom_c['securityContext']['runAsNonRoot'] is True
    assert prom_c['securityContext']['allowPrivilegeEscalation'] is False
    assert prom_c['securityContext']['capabilities']['drop'] == ['ALL']
    assert merged['spec']['template']['spec']['securityContext']['runAsNonRoot'] is True
    vol_names = {v['name'] for v in merged['spec']['template']['spec']['volumes']}
    assert {'workload-scrape-tls', 'project-evidence-token'}.issubset(vol_names)
    mount_paths = {m['mountPath'] for m in prom_c['volumeMounts']}
    assert {'/etc/cloudforge/workload-scrape-tls', '/etc/cloudforge/project-evidence'}.issubset(mount_paths)
