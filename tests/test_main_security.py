import copy,runpy
from pathlib import Path
import pytest,yaml
ROOT=Path(__file__).resolve().parents[1]
M=runpy.run_path(str(ROOT/'scripts/ci/require-main-security.py'))
SHA='a'*40

def evidence():
    return ([{'id':i,'run_attempt':1,'head_sha':SHA,'head_branch':'main','event':'push','path':'.github/workflows/'+n+'.yml','status':'completed','conclusion':'success'} for i,n in enumerate(('ci','security'),1)],
            [{'id':3,'head_sha':SHA,'name':'SonarCloud Code Analysis','app':{'id':12526},'status':'completed','conclusion':'success'}])

def test_exact_main_evidence_accepts_only_success():M['validate'](*evidence(),SHA)

@pytest.mark.parametrize('attack',['missing-ci','missing-security','wrong-sha','feature','pr-only','wrong-workflow','failed','skipped','pending','latest-failed','missing-sonar','fake-sonar','sonar-failed'])
def test_main_security_rejects_missing_skipped_or_stale_green(attack):
    runs,checks=evidence()
    if attack=='missing-ci':runs.pop(0)
    elif attack=='missing-security':runs.pop()
    elif attack=='wrong-sha':runs[0]['head_sha']='b'*40
    elif attack=='feature':runs[0]['head_branch']='feature/x'
    elif attack=='pr-only':runs[0]['event']='pull_request'
    elif attack=='wrong-workflow':runs[0]['path']='fake.yml'
    elif attack in {'failed','skipped'}:runs[0]['conclusion']=attack
    elif attack=='pending':runs[0]['status']='in_progress'
    elif attack=='latest-failed':runs.append({**runs[0],'id':99,'conclusion':'failure'})
    elif attack=='missing-sonar':checks=[]
    elif attack=='fake-sonar':checks[0]['app']['id']=15368
    elif attack=='sonar-failed':checks[0]['conclusion']='failure'
    with pytest.raises(ValueError):M['validate'](runs,checks,SHA)

def test_publication_step_checks_main_without_new_privileges():
    d=yaml.load((ROOT/'.github/workflows/release-images.yml').read_text(),Loader=yaml.BaseLoader)
    steps=d['jobs']['publish']['steps'];guard=next(i for i,s in enumerate(steps) if 'require-main-security.py' in s.get('run',''))
    publication=next(i for i,s in enumerate(steps) if s.get('name')=='Publish without rebuilding, sign and verify actual registry digests')
    assert guard<publication and steps[guard]['env']['GH_TOKEN']=='${{ github.token }}'
