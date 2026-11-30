import runpy
from pathlib import Path
import pytest

m = runpy.run_path(str(Path(__file__).resolve().parents[1]/'scripts/release-authorization.py'))


def fixture():
    expected=dict(purpose='production',source='a'*40,artifact_sha256='b'*64,
                  scope_sha256='c'*64,run_id=42,run_attempt=1,requester=1)
    return expected, dict(expected,id='approval-12345678',approver=2,issued_at=100,expires_at=200)


def check(receipt, expected, **overrides):
    options=dict(now=150,independent_reviewers={2},used_ids=set(),revoked_ids=set())
    options.update(overrides)
    m['validate_contract'](receipt,expected,**options)


def test_valid_contract_is_not_execution_authority():
    expected,receipt=fixture();check(receipt,expected)
    with pytest.raises(ValueError,match='disabled'):m['authorize_execution'](receipt)


@pytest.mark.parametrize('key,value', [('approver',1),('approver',3),('source','d'*40),
    ('artifact_sha256','d'*64),('scope_sha256','d'*64),('run_attempt',2),
    ('purpose','publication'),('purpose','restricted-acceptance'),('expires_at',140),
    ('issued_at',160),('expires_at',4000)])
def test_bypass_stale_changed_or_widened_contract_rejected(key,value):
    expected,receipt=fixture();receipt[key]=value
    with pytest.raises(ValueError):check(receipt,expected)


@pytest.mark.parametrize('option',['used_ids','revoked_ids'])
def test_replay_revocation(option):
    expected,receipt=fixture()
    with pytest.raises(ValueError):check(receipt,expected,**{option:{receipt['id']}})


def test_extra_exception_fields_rejected():
    expected,receipt=fixture();receipt['allow_all_services']=True
    with pytest.raises(ValueError):check(receipt,expected)


def test_solo_portfolio_demo_authorizes_owner_and_bounds_duration(tmp_path):
    expected = dict(purpose='solo-portfolio-demo', source='a'*40, artifact_sha256='b'*64,
                    scope_sha256='c'*64, run_id=42, run_attempt=1, requester=1)
    # Owner approver == requester is permitted for solo-portfolio-demo
    receipt = dict(expected, id='approval-portfolio-123456', approver=1, issued_at=100, expires_at=100 + 345600)
    check(receipt, expected, now=150, independent_reviewers={1})

    # Duration exceeding 96 hours is rejected
    too_long = dict(receipt, expires_at=100 + 345601)
    with pytest.raises(ValueError, match='Fresh bounded approval required'):
        check(too_long, expected, now=150, independent_reviewers={1})

    # Non-enrolled approver is rejected
    with pytest.raises(ValueError, match='Enrolled reviewer required'):
        check(receipt, expected, now=150, independent_reviewers={2})


def test_durable_approval_controller_fails_closed_on_integrity_error(tmp_path):
    db_path = tmp_path / 'corrupt.db'
    db_path.write_bytes(b'corrupted sqlite database content')
    with pytest.raises(ValueError, match='Ledger storage integrity failure'):
        m['DurableApprovalController'](db_path, {}, {'protected_scopes': set()})
