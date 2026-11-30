"""Offline RDS IAM regressions; never call STS, RDS or Secrets Manager."""
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from . import rds_auth


@pytest.fixture
def configured(monkeypatch,tmp_path):
    for name in ['AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN','AWS_PROFILE','PGPASSWORD']:
        monkeypatch.delenv(name,raising=False)
    monkeypatch.setenv('DATABASE_AUTH_MODE','iam');monkeypatch.setenv('AWS_REGION','eu-west-1')
    monkeypatch.setenv('AWS_ROLE_ARN','arn:aws:iam::123456789012:role/fixture')
    monkeypatch.setenv('AWS_WEB_IDENTITY_TOKEN_FILE','/var/run/aws-identity/token')
    ca=tmp_path/'ca.crt';ca.write_text('nonfunctional local fixture')
    monkeypatch.setenv('PGSSLROOTCERT',str(ca))
    dsn='postgres://cf_aiops@db.fixture.eu-west-1.rds.amazonaws.com:5432/cloudforge?sslmode=verify-full'
    return dsn


def test_fresh_token_each_connection_and_no_stale_fallback(configured,monkeypatch,caplog):
    generate=Mock(side_effect=['first-nonfunctional-fixture','second-nonfunctional-fixture',RuntimeError('DSN=secret-canary')])
    monkeypatch.setattr(rds_auth,'_rds_client',lambda *args:SimpleNamespace(generate_db_auth_token=generate))
    db=Mock();monkeypatch.setattr(rds_auth.psycopg,'connect',db)
    rds_auth.connect(configured,'cf_aiops');rds_auth.connect(configured,'cf_aiops')
    assert [call.kwargs['password'] for call in db.call_args_list]==['first-nonfunctional-fixture','second-nonfunctional-fixture']
    with pytest.raises(RuntimeError) as error:rds_auth.connect(configured,'cf_aiops')
    assert 'canary' not in str(error.value) and 'canary' not in caplog.text and db.call_count==2
    assert generate.call_args.kwargs==dict(DBHostname='db.fixture.eu-west-1.rds.amazonaws.com',Port=5432,DBUsername='cf_aiops')


@pytest.mark.parametrize('failure',['tls','user','alias','address','password','override','static','region','mode','ca','endpoint'])
def test_unsafe_identity_tls_or_override_denied(configured,monkeypatch,failure):
    dsn=configured;extra={}
    if failure=='tls':dsn=dsn.replace('verify-full','require')
    if failure=='user':dsn=dsn.replace('cf_aiops','postgres')
    if failure=='alias':dsn=dsn.replace('db.fixture.eu-west-1.rds.amazonaws.com','alias.invalid')
    if failure=='address':dsn+='&hostaddr=192.0.2.1'
    if failure=='password':monkeypatch.setenv('PGPASSWORD','nonfunctional')
    if failure=='override':extra['sslmode']='disable'
    if failure=='static':monkeypatch.setenv('AWS_ACCESS_KEY_ID','nonfunctional')
    if failure=='region':monkeypatch.setenv('AWS_REGION','us-east-1')
    if failure=='mode':monkeypatch.setenv('DATABASE_AUTH_MODE','unknown')
    if failure=='endpoint':monkeypatch.setenv('AWS_ENDPOINT_URL_STS','https://untrusted.invalid')
    if failure=='ca':monkeypatch.setenv('PGSSLROOTCERT','/missing/ca')
    generate=Mock(side_effect=AssertionError('Unexpected signer use'))
    monkeypatch.setattr(rds_auth,'_rds_client',generate)
    with pytest.raises(RuntimeError):rds_auth.connect(dsn,'cf_aiops',**extra)
    generate.assert_not_called()


def test_password_profile_does_not_create_aws_client(configured,monkeypatch):
    monkeypatch.setenv('DATABASE_AUTH_MODE','password')
    monkeypatch.setattr(rds_auth,'_rds_client',Mock(side_effect=AssertionError('No IAM in password profile')))
    db=Mock();monkeypatch.setattr(rds_auth.psycopg,'connect',db)
    rds_auth.connect(configured,'cf_aiops',connect_timeout=2)
    db.assert_called_once_with(configured,connect_timeout=2)


def test_cached_client_rejects_non_irsa_credentials(monkeypatch):
    rds_auth._rds_client.cache_clear()
    session=SimpleNamespace(get_credentials=lambda:SimpleNamespace(method='env'))
    import boto3
    monkeypatch.setattr(boto3,'Session',lambda **kwargs:session)
    with pytest.raises(RuntimeError):rds_auth._rds_client('eu-west-1','fixture','fixture')


def test_portfolio_proxy_requires_authenticated_tls_and_trust(monkeypatch,tmp_path):
    monkeypatch.setenv('CLOUDFORGE_DEPLOYMENT_PROFILE','portfolio')
    monkeypatch.setenv('CLOUDFORGE_PROXY_PRINCIPAL','finops-service')
    ca=tmp_path/'public-ca.crt';ca.write_text('nonfunctional trust fixture')
    monkeypatch.setenv('AWS_PROXY_CA_BUNDLE',str(ca))
    for name in ['AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN','AWS_PROFILE']:monkeypatch.delenv(name,raising=False)
    good='https://finops-service:'+('x'*32)+'@cloudforge-egress.cloudforge.svc.cluster.local:8443'
    monkeypatch.setenv('HTTPS_PROXY',good)
    assert rds_auth.proxy_config().proxies_config=={'proxy_ca_bundle':str(ca)}
    for value in ['',good.replace('https:','http:'),good.replace('cloudforge-egress','attacker'),good+'/path',good.replace('finops-service:','other:')]:
        monkeypatch.setenv('HTTPS_PROXY',value)
        with pytest.raises(RuntimeError,match='Approved authenticated HTTPS'):rds_auth.proxy_config()
    monkeypatch.setenv('HTTPS_PROXY',good);ca.unlink()
    with pytest.raises(RuntimeError):rds_auth.proxy_config()
    monkeypatch.delenv('CLOUDFORGE_DEPLOYMENT_PROFILE')
    assert rds_auth.proxy_config() is None
