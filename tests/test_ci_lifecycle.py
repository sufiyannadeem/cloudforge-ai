"""Execute actual gate scripts and check event routing; no live GitHub writes."""
import json,os,runpy,subprocess,sys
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


SKIP_STEP=next(step["run"] for step in workflow("pr-gitleaks-verifier.yml")["jobs"]["verify-pr-gitleaks"]["steps"]
               if step.get("name")=="Reject native skip directives using trusted base tooling")

def _invoke_skip_step(tmp_path,message='',title='',body='',git_exit='0'):
    tools=tmp_path/'bin';tools.mkdir()
    git=tools/'git';git.write_text('#!/bin/sh\nprintf "%s" "$SYNTHETIC_MESSAGE"\nexit "$SYNTHETIC_GIT_EXIT"\n');git.chmod(0o700)
    return subprocess.run(['bash','-euo','pipefail','-c',SKIP_STEP],cwd=ROOT,capture_output=True,text=True,
        env=dict(os.environ,PATH=str(tools)+os.pathsep+str(Path(sys.executable).parent)+os.pathsep+os.environ['PATH'],RUNNER_TEMP=str(tmp_path),
                 PR_TITLE=title,PR_BODY=body,SYNTHETIC_MESSAGE=message,SYNTHETIC_GIT_EXIT=git_exit))

@pytest.mark.parametrize('field,value',[(field,value) for field in ('message','title','body')
    for value in ('[skip ci]','[CI SKIP]','[no ci]','[skip actions]','[actions skip]','fix\n\nskip-checks:true','fix\r\n\r\nskip-checks: true')])
def test_actual_guard_step_denies_each_source(tmp_path,field,value):
    result=_invoke_skip_step(tmp_path,**{field:value})
    assert result.returncode!=0 and 'Native CI skip directive denied' in result.stderr

def test_git_failure_cannot_become_empty_success(tmp_path):
    assert _invoke_skip_step(tmp_path,git_exit='1').returncode!=0

def test_untrusted_metadata_is_not_shell_code(tmp_path):
    marker=tmp_path/'injected'
    injection='$(touch '+str(marker)+') `touch '+str(marker)+'` ; exit 0'
    assert _invoke_skip_step(tmp_path,message='fix: ordinary commit',title=injection,body=injection).returncode==0
    assert not marker.exists()

def test_instruction_at_end_of_large_message_is_not_truncated(tmp_path):
    result=_invoke_skip_step(tmp_path,message='ordinary text\n'*6000+'[skip ci]')
    assert result.returncode!=0 and 'Native CI skip directive denied' in result.stderr
