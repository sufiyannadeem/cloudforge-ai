"""RDS-only DBA script must fail closed on standard PostgreSQL (no fake rds_iam role)."""
import json
import os
from pathlib import Path
import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[3]
MANIFEST = json.loads((ROOT / 'deploy/postgres/bootstrap-manifest.json').read_text())


def test_rds_only_script_rejects_missing_rds_iam_role():
    dsn = os.getenv('RELEASE_TEST_POSTGRES_DSN')
    if not dsn:
        pytest.skip('Explicit disposable release PostgreSQL database not supplied')
    cfg = conninfo_to_dict(dsn)
    if cfg.get('host') not in {'127.0.0.1', 'localhost', '::1'} or cfg.get('dbname') != 'cloudforge_release_test':
        pytest.fail('Requires explicit isolated database')
    with psycopg.connect(dsn, connect_timeout=2) as db:
        assert db.execute("SELECT 1 FROM pg_roles WHERE rolname='rds_iam'").fetchone() is None
        with pytest.raises(psycopg.errors.RaiseException, match='Verified RDS IAM role unavailable'):
            db.execute((ROOT / 'deploy/postgres' / MANIFEST['rds_dba_only'][0]).read_text())
