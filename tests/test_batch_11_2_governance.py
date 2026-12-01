"""Synthetic gate execution: never connects to PostgreSQL or downloads modules."""
from pathlib import Path
import runpy
import pytest

ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('outcome',['pass','missing','skip','failure'])
def test_admission_is_mandatory_in_real_postgres_gate(monkeypatch,outcome):
    for key in ('AI_TEST_POSTGRES_DSN','REMEDIATION_TEST_DATABASE_URL','RELEASE_TEST_POSTGRES_DSN'):
        monkeypatch.setenv(key,'synthetic-isolated-'+key)
    gate=runpy.run_path(str(ROOT/'scripts/verify-consolidated-release.py'))
    calls=[]
    def run(command,**kwargs):
        calls.append((command,kwargs))
        if '-m' in command:
            report=next(str(arg).split('=',1)[1] for arg in command if str(arg).startswith('--junitxml='))
            Path(report).write_text('<testsuites><testsuite tests="9" skipped="0" errors="0" failures="0"/></testsuites>')
            return ''
        if 'TestClaimRemediationApproval' in command:return '--- PASS: TestClaimRemediationApproval (0.1s)'
        assert kwargs['cwd']==ROOT/'services/project-service'
        assert kwargs['env']['DATABASE_URL']=='synthetic-isolated-RELEASE_TEST_POSTGRES_DSN'
        assert kwargs['env']['GOPROXY']=='off'
        assert '^TestReplicaSafeLoginAdmission$' in command and '-count=1' in command
        if outcome=='failure':raise RuntimeError('synthetic failed test')
        return {'pass':'--- PASS: TestReplicaSafeLoginAdmission (0.1s)',
                'missing':'ok no cases selected','skip':'--- SKIP: TestReplicaSafeLoginAdmission'}[outcome]
    gate['postgres'].__globals__['run']=run
    if outcome=='pass':assert gate['postgres']()[0]['status']=='PASS'
    else:
        with pytest.raises((ValueError,RuntimeError)):gate['postgres']()
    assert len(calls)==3


def test_worker_contains_contract_and_only_isolated_runtime_dependencies():
    source=(ROOT/'services/aiops-service/Dockerfile.inference').read_text()
    for path in ['app/model_contract.py','app/gemini-model-contract.json','app/safe_errors.py']:
        assert path in source
    assert 'COPY knowledge' not in source and 'COPY app ' not in source
