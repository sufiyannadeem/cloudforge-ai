"""One narrow function grant; no access to business tables or ledger mutations."""
import os
import psycopg


def reserve_request(nonce: str, body_hash: str, expiry: int) -> bool:
    from psycopg.conninfo import make_conninfo
    from .rds_auth import connect
    dsn=make_conninfo(host=os.environ['AI_LEDGER_HOST'],port=int(os.getenv('AI_LEDGER_PORT','5432')),
        dbname=os.environ['AI_LEDGER_DATABASE'],user='cf_inference',sslmode='verify-full',
        sslrootcert=os.environ['PGSSLROOTCERT'])
    with connect(dsn,'cf_inference',auth_mode='iam',connect_timeout=2,
                 options='-c statement_timeout=2000 -c lock_timeout=1500') as db:
        row = db.execute('SELECT public.cloudforge_reserve_inference(%s,%s,%s)',
                         (nonce, body_hash, expiry)).fetchone()
        return row is not None and row[0] is True
