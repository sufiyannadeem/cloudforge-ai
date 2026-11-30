"""Offline wiring and adversarial rendering; not live IAM/admission proof."""
import copy
import importlib.util
import json
from pathlib import Path
import runpy
import pytest

ROOT=Path(__file__).resolve().parents[1]
foundation=runpy.run_path(str(ROOT/'tests/test_deployment_foundation.py'))
render=foundation['renderer'].render


@pytest.fixture
def configured():
    config=foundation['config'].__wrapped__()
    config['database_auth']='iam'
    for name in ['project-service','deployment-service','aiops-service','migrator','inference']:
        config['roles'][name]='arn:aws:iam::123456789012:role/fixture-'+name
    config['inference_image']='ghcr.io/sufiyannadeem/cloudforge-ai/inference-worker@sha256:'+'b'*64
    config['inference']=dict(enabled=True,auth_secret_arn='arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-auth-Abcdef',
        tls_secret_arn='arn:aws:secretsmanager:eu-west-1:123456789012:secret:fixture-tls-Abcdef',
        inference_ca_configmap='fixture-inference-ca',ledger_host='database.fixture.eu-west-1.rds.amazonaws.com',ledger_database='cloudforge')
    return config


def test_iam_runtime_migrator_and_disabled_inference_bindings(configured):
    docs=render(configured)
    deps={d['metadata']['name']:d for d in docs if d['kind']=='Deployment'}
    sas={d['metadata']['name']:d for d in docs if d['kind']=='ServiceAccount'}
    for name in ['project-service','infrastructure-service','deployment-service','aiops-service','finops-service']:
        env={item['name']:item.get('value') for item in deps[name]['spec']['template']['spec']['containers'][0]['env']}
        assert env['DATABASE_AUTH_MODE']=='iam' and env['AWS_STS_REGIONAL_ENDPOINTS']=='regional'
        assert sas['cloudforge-'+name]['metadata']['annotations']['eks.amazonaws.com/role-arn']==configured['roles'][name]
    assert sas['cloudforge-migrator']['metadata']['annotations']['eks.amazonaws.com/role-arn']==configured['roles']['migrator']
    for d in docs:
        if d['kind']=='Job':
            container=d['spec']['template']['spec']['containers'][0]
            assert next(x['value'] for x in container['env'] if x['name']=='DATABASE_AUTH_MODE')=='iam'
    for item in docs:
        if item['kind']=='SecretProviderClass':assert item['metadata']['annotations']['argocd.argoproj.io/sync-wave']=='-10'
    worker=deps['ai-inference']['spec']['template']['spec']
    env={e['name']:e['value'] for e in worker['containers'][0]['env']}
    assert env['AI_PROVIDER']=='disabled' and env['AI_MODEL']=='' and 'AI_GEMINI_SECRET_ARN' not in env
    assert env['AWS_ROLE_ARN']==configured['roles']['inference'] and env['AI_LEDGER_HOST']==configured['inference']['ledger_host']
    assert worker['containers'][0]['image']==configured['inference_image']
    assert not any('semantic' in v.get('name','') for v in worker['volumes'])
    assert not any('REPLACE_' in json.dumps(d) for d in docs)
    policies={d['metadata']['name']:d for d in docs if d['kind']=='NetworkPolicy'}
    assert any(rule.get('ports')==[{'protocol':'TCP','port':443}] for rule in policies['database-migrations-egress']['spec']['egress'])
    assert any(rule.get('ports')==[{'protocol':'TCP','port':8443}] for rule in policies['aiops-service-egress']['spec']['egress'])
    for d in docs:
        if d['kind']=='Service':
            assert all(p['port']==p['targetPort'] for p in d['spec']['ports'])


@pytest.mark.parametrize('failure',['password','provider','tag','missing-role','same-role','secret-wildcard','secret-account','alias','same-secret','extra','free-profile','broad-endpoint','public-endpoint'])
def test_inference_and_iam_binding_bypasses_rejected(configured,failure):
    c=copy.deepcopy(configured)
    if failure=='password':c['database_auth']='password'
    if failure=='provider':c['ai']['provider']='bedrock'
    if failure=='tag':c['inference_image']='ghcr.io/example/inference:latest'
    if failure=='missing-role':del c['roles']['migrator']
    if failure=='same-role':c['roles']['inference']=c['roles']['aiops-service']
    if failure=='secret-wildcard':c['inference']['auth_secret_arn']+='*'
    if failure=='secret-account':c['inference']['auth_secret_arn']=c['inference']['auth_secret_arn'].replace('123456789012','999999999999')
    if failure=='alias':c['inference']['ledger_host']='database.alias.invalid'
    if failure=='same-secret':c['inference']['tls_secret_arn']=c['inference']['auth_secret_arn']
    if failure=='extra':c['inference']['api_secret_arn']='forbidden'
    if failure=='free-profile':c['free_plan']=True
    if failure=='broad-endpoint':c['egress_cidrs']['aws_https']=['10.40.0.0/16']
    if failure=='public-endpoint':c['egress_cidrs']['aws_https']=['8.8.8.8/32']
    with pytest.raises((ValueError,KeyError)):render(c)


def test_all_go_pools_install_physical_connection_hook_and_no_gate_drift():
    for name in ['project-service','infrastructure-service','deployment-service']:
        source=(ROOT/'services'/name/'internal/database/database.go').read_text()
        assert 'identity.DatabaseBeforeConnect(' in source and '.BeforeConnect = hook' in source
    source=(ROOT/'scripts/verify-consolidated-release.py').read_text()
    assert 'TestReplicaSafeLoginAdmission' in source and '-count=1' in source
    assert "raise ValueError('Deployment and restricted acceptance execution disabled" in (ROOT/'scripts/release-authorization.py').read_text()


def test_rds_membership_exception_remains_auth_only_and_dba_scoped():
    for name in ['001_principals.sql','003_inference_grants.sql']:
        sql=(ROOT/'deploy/postgres'/name).read_text()
        assert "parent.rolname <> 'rds_iam' OR m.admin_option OR m.inherit_option OR m.set_option" in sql
    sql=(ROOT/'deploy/postgres/006_rds_iam.sql').read_text()
    assert 'WITH ADMIN FALSE, INHERIT FALSE, SET FALSE' in sql
    assert 'ALTER ROLE %I PASSWORD NULL' in sql
    assert 'GRANT ALL' not in sql and 'rds_superuser' not in sql
