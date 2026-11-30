"""Per-connection RDS IAM tokens; never cache a password token or downgrade TLS."""
from functools import lru_cache
import os
import re
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict


@lru_cache(maxsize=8)
def _rds_client(region, role, token_file):
    import boto3
    import botocore.session
    from botocore.config import Config
    # A private SDK session avoids a previously resolved default-session identity.
    # Credentials refresh from the projected token; no static/node fallback.
    core=botocore.session.Session()
    core.set_default_client_config(Config(connect_timeout=2,read_timeout=3,retries={'total_max_attempts':1}))
    core.set_config_variable('config_file','/dev/null')
    core.set_config_variable('credentials_file','/dev/null')
    core.set_config_variable('sts_regional_endpoints','regional')
    core.set_config_variable('ignore_configured_endpoint_urls',True)
    session=boto3.Session(region_name=region,botocore_session=core)
    credentials=session.get_credentials()
    if credentials is None or credentials.method!='assume-role-with-web-identity':
        raise RuntimeError('IRSA credentials required')
    return session.client('rds')


def connect(dsn, principal, *, auth_mode=None, **kwargs):
    if auth_mode not in {None,'iam'}:
        raise RuntimeError('Database auth downgrade override forbidden')
    mode=auth_mode or os.getenv('DATABASE_AUTH_MODE','password')
    if mode=='password':
        return psycopg.connect(dsn,**kwargs)
    if mode!='iam':
        raise RuntimeError('Unsupported database authentication mode')
    try:
        config=conninfo_to_dict(dsn)
        region=os.environ['AWS_REGION']
        host=config.get('host','')
        port=int(config.get('port','5432'))
        ca=config.get('sslrootcert') or os.getenv('PGSSLROOTCERT','')
        if (not re.fullmatch(r'[a-z]{2}(?:-[a-z]+)+-[0-9]+',region)
            or not re.fullmatch(r'[a-z0-9][a-z0-9.-]*\.'+re.escape(region)+r'\.rds\.amazonaws\.com',host)
            or port!=5432 or config.get('hostaddr') or config.get('service')
            or config.get('user')!=principal or config.get('password') or os.getenv('PGPASSWORD')
            or config.get('sslmode')!='verify-full' or not ca or not Path(ca).is_file()
            or not re.fullmatch(r'cf_(project|infrastructure|deployment|aiops|migrator|finops_project|finops_audit|drift|inference)',principal)
            or any(key in kwargs for key in ('password','host','hostaddr','user','port','sslmode','sslrootcert','dbname','service'))
            or not re.fullmatch(r'arn:aws:iam::[0-9]{12}:role/[A-Za-z0-9+=,.@_/-]+',os.getenv('AWS_ROLE_ARN',''))
            or os.getenv('AWS_WEB_IDENTITY_TOKEN_FILE') not in {'/var/run/secrets/eks.amazonaws.com/serviceaccount/token','/var/run/aws-identity/token'}
            or any(key.startswith('AWS_ENDPOINT_URL') and value for key,value in os.environ.items())
            or any(os.getenv(key) for key in ['AWS_ACCESS_KEY_ID','AWS_SECRET_ACCESS_KEY','AWS_SESSION_TOKEN','AWS_PROFILE'])):
            raise ValueError
        # Regional STS is required for IRSA in a private VPC. SDK web-identity
        # credentials refresh; the RDS password token is NEW for each connection.
        os.environ['AWS_STS_REGIONAL_ENDPOINTS']='regional'
        token=_rds_client(region,os.environ['AWS_ROLE_ARN'],os.environ['AWS_WEB_IDENTITY_TOKEN_FILE']).generate_db_auth_token(DBHostname=host,Port=port,DBUsername=principal)
        if not isinstance(token,str) or not token:
            raise ValueError
    except Exception:
        raise RuntimeError('RDS IAM identity or verified TLS unavailable') from None
    return psycopg.connect(dsn,password=token,sslrootcert=ca,**kwargs)
