"""Execute actual gate scripts and check event routing; no live GitHub writes."""
import json,os,runpy,subprocess
from pathlib import Path
import pytest,yaml
ROOT=Path(__file__).resolve().parents[1]
CHECK=runpy.run_path(str(ROOT/'scripts/ci/check-ci-skip-directives.py'))['check']

def workflow(name):
    return yaml.load((ROOT/'.github/workflows'/name).read_text(),Loader=yaml.BaseLoader)

@pytest.mark.parametrize('message',['[skip ci]','[CI SKIP]','[no ci]','[skip actions]',
 '[actions skip]','fix\n\nskip-checks: true','fix\n\nskip-checks:true'])
def test_native_skip_forms_denied(message):
    with pytest.raises(ValueError): CHECK(message)

def test_ordinary_commit_allowed(): CHECK('fix(ci): require all security results')

def test_required_names_unique_and_no_feature_push_collisions():
    names=[]
    for file in ('ci.yml','security.yml'):
        data=workflow(file)
        assert data['on']['push']['branches']==['main','develop']
        assert 'paths' not in data['on']['pull_request']
        names.extend(job.get('name',key) for key,job in data['jobs'].items())
    assert len(names)==len(set(names))
    assert names.count('All CI Checks Passed')==names.count('Security Gate')==1

@pytest.mark.parametrize('file,gate,label',[
 ('ci.yml','ci-gate','Gate evaluation'),('security.yml','security-summary','Security gate evaluation')])
@pytest.mark.parametrize('status',['failure','cancelled','skipped','missing'])
def test_aggregate_denies_each_non_success(file,gate,label,status):
    job=workflow(file)['jobs'][gate];assert job['if']=='always()'
    step=next(s for s in job['steps'] if s.get('name')==label)
    for failed in job['needs']:
        results={n:{'result':'success'} for n in job['needs']}
        if status=='missing': results.pop(failed)
        else: results[failed]['result']=status
        result=subprocess.run(['bash','-eo','pipefail','-c',step['run']],capture_output=True,text=True,
            env=dict(os.environ,RESULTS=json.dumps(results),EVENT_NAME='pull_request',COMMIT_MSG='[skip ci]'))
        assert result.returncode!=0,(file,failed,status)

def test_trusted_verifier_never_executes_pr_tree_or_receives_main_secrets():
    d=workflow('pr-gitleaks-verifier.yml')
    assert set(d['on'])=={'pull_request_target'}
    assert d['permissions']=={'contents':'read'}
    text=(ROOT/'.github/workflows/pr-gitleaks-verifier.yml').read_text()
    assert 'git --git-dir=' in text and 'check-ci-skip-directives.py' in text
    assert 'GITLEAKS_SOLO_CLOSURE_JSON' not in text and 'secrets.' not in text
    assert '--bare' in text and 'refs/heads/pr-head' in text
