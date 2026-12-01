import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / 'deploy/postgres'
MANIFEST = json.loads((DIR / 'bootstrap-manifest.json').read_text())


def test_manifest_classifies_every_script_and_isolates_rds_only():
    portable, rds = MANIFEST['portable'], MANIFEST['rds_dba_only']
    assert not set(portable) & set(rds)
    assert sorted(portable + rds) == sorted(p.name for p in DIR.glob('*.sql')), 'Every SQL script must be explicitly classified'
    assert rds == ['006_rds_iam.sql']
    assert all('GRANT rds_iam' not in (DIR / name).read_text() for name in portable)


def test_rds_script_keeps_fail_closed_guards():
    sql = (DIR / '006_rds_iam.sql').read_text()
    for needle in ("Verified RDS IAM role unavailable", "Unsafe/missing database principal",
                   "Unexpected database role membership", 'WITH ADMIN FALSE, INHERIT FALSE, SET FALSE',
                   'ALTER ROLE %I PASSWORD NULL'):
        assert needle in sql


def test_no_consumer_globs_bootstrap_directory():
    for path in list((ROOT / 'services').rglob('*.py')) + list((ROOT / 'scripts').rglob('*.py')) + list((ROOT / '.github').rglob('*.yml')):
        if path == Path(__file__):
            continue
        text = path.read_text(errors='ignore')
        assert not ("deploy/postgres'" in text and 'glob(' in text.split("deploy/postgres'", 1)[1][:40]), path
