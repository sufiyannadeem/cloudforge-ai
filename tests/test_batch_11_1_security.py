"""Safe scanner regression: generated credentials never leave a temporary fixture."""
import json
from pathlib import Path
import string
import shutil
import subprocess
import pytest

ROOT = Path(__file__).resolve().parents[1]

def test_metric_exception_does_not_exempt_file(tmp_path):
    if not shutil.which('gitleaks'):
        pytest.skip('cached gitleaks unavailable')
    path = tmp_path/'frontend/src/app/incidents/[id]/page.tsx'
    path.parent.mkdir(parents=True)
    path.write_text('key === "p95_latency_seconds"\n')
    def scan():
        report=tmp_path/'report.json'
        result=subprocess.run(['gitleaks','detect','--no-git','--source',str(tmp_path/'frontend'),
            '--config',str(ROOT/'.gitleaks.toml'),'--redact','--report-format','json','--report-path',str(report)],capture_output=True,timeout=15)
        return result.returncode,json.loads(report.read_text())
    code, findings=scan()
    assert code==0 and not findings
    # Deterministic, nonfunctional canary: every character occurs once, so its
    # entropy is log2(62), always above the generic detector's entropy threshold.
    # This is an alphabet, not a provider-issued key, and exists only in this fixture.
    canary = string.ascii_letters + string.digits
    assert len(canary) == len(set(canary)) == 62
    path.write_text(path.read_text()+'api_key = "'+canary+'"\n')
    for _ in range(5):
        code, findings=scan()
        assert code==1 and len(findings)==1
        assert findings[0]['StartLine']==2
