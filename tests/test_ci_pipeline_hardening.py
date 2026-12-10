"""Tests for CloudForge AI CI/CD pipeline, security gates, and software supply-chain hardening."""

import os
import subprocess
import json
from pathlib import Path
import yaml
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_ci_workflow_valid_structure():
    """Verify that .github/workflows/ci.yml exists and has proper jobs and gate definitions."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    assert ci_path.exists(), "ci.yml must exist"

    with open(ci_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    assert data.get("name") == "CloudForge AI CI"
    assert "jobs" in data

    expected_jobs = {
        "security-gate-ci",
        "terraform-ci",
        "project-service-ci",
        "infrastructure-service-ci",
        "deployment-service-ci",
        "aiops-service-ci",
        "finops-service-ci",
        "frontend-ci",
        "ci-gate",
    }
    actual_jobs = set(data["jobs"].keys())
    assert expected_jobs.issubset(actual_jobs), f"Missing jobs in CI workflow: {expected_jobs - actual_jobs}"

    # Verify ci-gate dependencies
    gate_needs = set(data["jobs"]["ci-gate"]["needs"])
    for job in expected_jobs - {"ci-gate"}:
        assert job in gate_needs, f"ci-gate must depend on {job}"


def test_ci_commit_loop_protection():
    """Verify that CI workflows prevent automated Git commit loops."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    with open(ci_path, "r", encoding="utf-8") as f:
        content = f.read()

    # Permissions must be read-only at workflow level
    assert "permissions:\n  contents: read" in content or "permissions:\n    contents: read" in content

    # Checkouts must have persist-credentials: false
    assert "persist-credentials: false" in content

    # No workflow-level skip directive: mandatory jobs must run on every triggered event.
    assert "[skip ci]" not in content and "[ci skip]" not in content and "head_commit.message" not in content


def test_security_workflow_matrix_coverage():
    """Verify that security.yml scans all 6 services with proper failure gates."""
    sec_path = REPO_ROOT / ".github" / "workflows" / "security.yml"
    assert sec_path.exists(), "security.yml must exist"

    with open(sec_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    matrix_includes = data["jobs"]["image-security"]["strategy"]["matrix"]["include"]
    scanned_services = {item["name"] for item in matrix_includes}

    expected_services = {
        "project-service",
        "infrastructure-service",
        "deployment-service",
        "aiops-service",
        "finops-service",
        "frontend",
    }
    assert expected_services == scanned_services, f"Expected {expected_services}, found {scanned_services}"

    # Verify failure gates (exit-code 1)
    with open(sec_path, "r", encoding="utf-8") as f:
        content = f.read()
    assert 'exit-code: "1"' in content


def test_artifact_traceability_tags_and_labels():
    """Verify that Docker builds apply traceable commit SHA tags and OCI labels."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    sec_path = REPO_ROOT / ".github" / "workflows" / "security.yml"

    for path in [ci_path, sec_path]:
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        assert "${{ github.sha }}" in content, f"Traceable git SHA tag missing in {path.name}"
        assert "org.opencontainers.image.revision" in content, f"OCI revision label missing in {path.name}"


def test_terraform_formatting():
    """Verify that Terraform configurations are properly formatted."""
    res = subprocess.run(
        ["terraform", "fmt", "-check", "-recursive", "infrastructure/terraform"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, f"Unformatted Terraform files detected:\n{res.stdout}"


def test_terraform_validate_bootstrap_and_dev(tmp_path):
    """Use only an explicitly supplied local provider mirror; never discover/download."""
    mirror = os.getenv("TF_OFFLINE_PROVIDER_MIRROR")
    if not mirror:
        pytest.skip("Offline Terraform provider mirror unavailable; native validation BLOCKED")
    mirror_path = Path(mirror).resolve()
    assert mirror_path.is_dir(), "Approved local provider mirror required"
    config = tmp_path / "terraform-offline.tfrc"
    config.write_text('provider_installation { filesystem_mirror { path = ' + json.dumps(str(mirror_path)) +
                      ' include = ["registry.terraform.io/*/*"] } }\n')
    env = dict(os.environ, TF_CLI_CONFIG_FILE=str(config))
    for directory in ["infrastructure/terraform/bootstrap", "infrastructure/terraform/environments/dev"]:
        res_init = subprocess.run(
            ["terraform", "init", "-backend=false", "-lockfile=readonly", "-input=false", "-get=false"],
            cwd=REPO_ROOT / directory, capture_output=True, text=True, env=env, timeout=60,
        )
        assert res_init.returncode == 0, f"Offline Terraform init failed in {directory}:\n{res_init.stderr}"
        res_val = subprocess.run(
            ["terraform", "validate"], cwd=REPO_ROOT / directory,
            capture_output=True, text=True, env=env, timeout=60,
        )
        assert res_val.returncode == 0, f"Terraform validate failed in {directory}:\n{res_val.stderr}"


def test_trivy_ignore_justification_documentation():
    """Verify that .trivyignore documents justifications for any excluded rules."""
    trivyignore_path = REPO_ROOT / ".trivyignore"
    assert trivyignore_path.exists(), ".trivyignore must exist"

    with open(trivyignore_path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f if line.strip()]

    # Ensure comments containing justifications exist before ignored rules
    has_justification = any(line.startswith("#") and "justification" in line.lower() for line in lines)
    assert has_justification, ".trivyignore must contain documented justifications"


def test_gitleaks_secret_scan(tmp_path):
    """Current tracked/unignored source must be clean; historical findings use the signed gate.

    Snapshot current bytes without .git or ignored local evidence. Never assert a
    clean history: the active historical verifier separately denies GL-1..GL-4.
    """
    import shutil
    snapshot=tmp_path/'source';snapshot.mkdir()
    names=subprocess.check_output(['git','ls-files','-z','--cached','--others','--exclude-standard'],cwd=REPO_ROOT).decode().split('\0')
    for name in set(names)-{''}:
        source=REPO_ROOT/name
        if source.is_symlink():
            continue  # scanner never follows links to private operator files
        if source.is_file():
            destination=snapshot/name;destination.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(source,destination)
    result=subprocess.run(['gitleaks','detect','--no-git','--source',str(snapshot),
        '--config',str(REPO_ROOT/'.gitleaks.toml'),'--redact','--no-banner'],capture_output=True,text=True)
    assert result.returncode==0,'Current-source secret scan failed; rerun with --redact for details'


def test_gitignore_protects_credentials():
    """Verify that .gitignore excludes local environment, state, and credential files."""
    gitignore_path = REPO_ROOT / ".gitignore"
    assert gitignore_path.exists()

    with open(gitignore_path, "r", encoding="utf-8") as f:
        ignored = {line.strip() for line in f if line.strip() and not line.startswith("#")}

    assert ".env" in ignored
    assert ".env.*" in ignored
    assert "*.tfstate" in ignored
    assert "*.key" in ignored
    assert "*.pem" in ignored


def test_ci_gate_uses_always_and_evaluates_results():
    """Verify that ci-gate uses if: always() and evaluates all required job results."""
    ci_path = REPO_ROOT / ".github" / "workflows" / "ci.yml"
    with open(ci_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    gate_job = data["jobs"]["ci-gate"]
    assert gate_job.get("if") == "always()", "ci-gate must specify if: always()"

    step = next(step for step in gate_job["steps"] if step.get("name") == "Gate evaluation")
    assert "python3" in step["run"] and "required_jobs" in step["run"]
    assert step["env"]["RESULTS"] == "${{ toJson(needs) }}"
    assert step["env"]["EVENT_NAME"] == "${{ github.event_name }}"
    assert "COMMIT_MSG" not in step["env"]
    assert set(gate_job["needs"]) == {
        "security-gate-ci", "terraform-ci", "project-service-ci",
        "infrastructure-service-ci", "deployment-service-ci",
        "aiops-service-ci", "finops-service-ci", "frontend-ci",
    }


def test_ci_jobs_have_no_skip_conditions():
    """Every mandatory CI job runs unconditionally on each triggered event; only the aggregate uses always()."""
    data = yaml.safe_load((REPO_ROOT / ".github" / "workflows" / "ci.yml").read_text())
    for name, job in data["jobs"].items():
        if name == "ci-gate":
            assert job["if"] == "always()"
        else:
            assert "if" not in job, f"Job {name} must not be conditionally skipped"


def _run_gate_script(event_name: str, commit_msg: str, results: dict) -> subprocess.CompletedProcess:
    """Execute the actual workflow shell step with simulated GitHub job results."""
    import json

    workflow = yaml.safe_load((REPO_ROOT / ".github/workflows/ci.yml").read_text())
    steps = [step for step in workflow["jobs"]["ci-gate"]["steps"]
             if step.get("name") == "Gate evaluation"]
    assert len(steps) == 1
    script = steps[0]["run"]

    env = os.environ.copy()
    env["EVENT_NAME"] = event_name
    env["COMMIT_MSG"] = commit_msg
    env["RESULTS"] = json.dumps(results)

    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", script],
        env=env,
        capture_output=True,
        text=True,
    )


def test_ci_gate_all_passed():
    """Gate succeeds and emits success banner when all 8 required jobs pass."""
    required = [
        "security-gate-ci",
        "terraform-ci",
        "project-service-ci",
        "infrastructure-service-ci",
        "deployment-service-ci",
        "aiops-service-ci",
        "finops-service-ci",
        "frontend-ci",
    ]
    results = {job: {"result": "success"} for job in required}

    res = _run_gate_script("pull_request", "Merge feature", results)
    assert res.returncode == 0, f"Expected success, got {res.returncode}:\n{res.stderr}"
    assert "All CloudForge AI CI checks passed!" in res.stdout


def test_ci_gate_job_failure_detected():
    """Gate fails and identifies specific failed job."""
    required = [
        "security-gate-ci",
        "terraform-ci",
        "project-service-ci",
        "infrastructure-service-ci",
        "deployment-service-ci",
        "aiops-service-ci",
        "finops-service-ci",
        "frontend-ci",
    ]
    results = {job: {"result": "success"} for job in required}
    results["terraform-ci"]["result"] = "failure"

    res = _run_gate_script("pull_request", "Test PR", results)
    assert res.returncode != 0, "Gate must fail when dependency fails"
    assert "terraform-ci (status: failure)" in res.stdout
    assert "All CloudForge AI CI checks passed!" not in res.stdout


def test_ci_gate_job_cancelled_detected():
    """Gate fails when a dependency is cancelled."""
    required = [
        "security-gate-ci",
        "terraform-ci",
        "project-service-ci",
        "infrastructure-service-ci",
        "deployment-service-ci",
        "aiops-service-ci",
        "finops-service-ci",
        "frontend-ci",
    ]
    results = {job: {"result": "success"} for job in required}
    results["deployment-service-ci"]["result"] = "cancelled"

    res = _run_gate_script("push", "Regular commit", results)
    assert res.returncode != 0, "Gate must fail when dependency is cancelled"
    assert "deployment-service-ci (status: cancelled)" in res.stdout


CI_REQUIRED = [
    "security-gate-ci", "terraform-ci", "project-service-ci", "infrastructure-service-ci",
    "deployment-service-ci", "aiops-service-ci", "finops-service-ci", "frontend-ci",
]


@pytest.mark.parametrize("event", ["push", "pull_request", "workflow_dispatch"])
@pytest.mark.parametrize("message", ["feat: add feature", "docs: notes [skip ci]", "docs: notes [ci skip]"])
@pytest.mark.parametrize("status", ["skipped", "failure", "cancelled", "missing"])
@pytest.mark.parametrize("job", CI_REQUIRED)
def test_ci_gate_rejects_any_non_success_mandatory_job(event, message, status, job):
    results = {name: {"result": "success"} for name in CI_REQUIRED}
    if status == "missing":
        del results[job]
    else:
        results[job]["result"] = status
    res = _run_gate_script(event, message, results)
    assert res.returncode != 0
    assert f"{job} (status: {status})" in res.stdout
    assert "All CloudForge AI CI checks passed!" not in res.stdout


@pytest.mark.parametrize("message", ["feat: ok", "docs: [skip ci]", "docs: [ci skip]"])
def test_ci_gate_all_skipped_is_never_success(message):
    res = _run_gate_script("push", message, {name: {"result": "skipped"} for name in CI_REQUIRED})
    assert res.returncode != 0
    assert "intentionally" not in res.stdout and "All CloudForge AI CI checks passed!" not in res.stdout


def test_security_image_builds_wire_local_shared_identity_context():
    security = yaml.safe_load((REPO_ROOT / '.github/workflows/security.yml').read_text())
    job = security['jobs']['image-security']
    entries = job['strategy']['matrix']['include']
    build = next(step for step in job['steps'] if step.get('uses', '').startswith('docker/build-push-action@'))
    assert build['with']['build-contexts'] == '${{ matrix.identity_context }}'
    for entry in entries:
        source = (REPO_ROOT / entry['dockerfile']).read_text()
        if 'COPY --from=service_identity' in source:
            assert entry['identity_context'] == 'service_identity=./services/service-identity'
            assert (REPO_ROOT / 'services/service-identity/go.mod').is_file()
        else:
            assert not entry.get('identity_context')
    assert build['with']['push'] is False


def test_security_trigger_scans_and_frontend_toolchain_match_release_policy():
    # BaseLoader retains the YAML 1.2 `on` key as a string (GitHub syntax).
    security = yaml.load((REPO_ROOT / '.github/workflows/security.yml').read_text(), Loader=yaml.BaseLoader)
    assert security['on']['push']['branches'] == ['main', 'develop']  # feature pushes are verified through the PR
    for filename in ['ci.yml', 'security.yml']:
        workflow = yaml.safe_load((REPO_ROOT / '.github/workflows' / filename).read_text())
        for job in workflow['jobs'].values():
            for step in job.get('steps', []):
                if not step.get('uses', '').startswith('aquasecurity/trivy-action@'):
                    continue
                settings = step['with']
                assert settings['version'] == 'v0.76.2'
                assert settings.get('ignore-unfixed') is not True
                if settings.get('exit-code') == '1' and settings.get('scan-type') in ['fs','config'] and settings.get('scan-ref') == '.':
                    assert settings['trivyignores'] == 'deploy/kubernetes/trivy-rbac-exceptions.yaml'
    ci = yaml.safe_load((REPO_ROOT / '.github/workflows/ci.yml').read_text())
    node = next(step for step in ci['jobs']['frontend-ci']['steps'] if step.get('uses', '').startswith('actions/setup-node@'))
    assert node['with']['node-version'] == 22


def test_python_ci_installs_only_hash_locked_wheels():
    data=yaml.safe_load((REPO_ROOT/'.github/workflows/ci.yml').read_text())
    for name in ['aiops-service-ci','finops-service-ci']:
        step=next(s for s in data['jobs'][name]['steps'] if s.get('name')=='Install locked dependencies')
        commands=step['run'].splitlines()
        assert len(commands)==2
        assert all('--only-binary=:all:' in cmd and '--require-hashes' in cmd for cmd in commands)
        assert '../../tests/requirements-ci.lock' in commands[1]
    lock=(REPO_ROOT/'tests/requirements-ci.lock').read_text()
    import re
    entries=[line for line in lock.splitlines() if line and not line.startswith('#')]
    assert len(entries)==5
    assert all(re.fullmatch(r'[a-z]+==[0-9.]+ --hash=sha256:[a-f0-9]{64}', line) for line in entries)


def test_frontend_ci_cannot_run_dependency_install_hooks_or_fetch_npx_tools():
    data=yaml.safe_load((REPO_ROOT/'.github/workflows/ci.yml').read_text())
    steps=data['jobs']['frontend-ci']['steps']
    assert next(s for s in steps if s.get('name')=='Install dependencies')['run']=='npm ci --ignore-scripts'
    assert next(s for s in steps if s.get('name')=='Run TypeScript typecheck')['run']=='./node_modules/.bin/tsc --noEmit'
    assert 'RUN npm ci --ignore-scripts' in (REPO_ROOT/'frontend/Dockerfile').read_text()


PROTECTED_BRANCHES = ['main', 'develop']


def _triggers(filename):
    # BaseLoader keeps the GitHub `on` key as a string and everything else as text.
    return yaml.load((REPO_ROOT / '.github/workflows' / filename).read_text(), Loader=yaml.BaseLoader)['on']


@pytest.mark.parametrize('filename', ['ci.yml', 'security.yml'])
def test_full_push_workflows_do_not_duplicate_required_checks_on_feature_branches(filename):
    """A feature push plus its PR would publish the same required check names twice; a failing
    non-PR (push-mode) Gitleaks result could then block an otherwise green PR."""
    triggers = _triggers(filename)
    assert triggers['push'] == {'branches': PROTECTED_BRANCHES}  # no tags, paths or feature/feat patterns
    assert triggers['pull_request'] == {'branches': PROTECTED_BRANCHES}
    assert 'pull_request_target' not in triggers
    assert ('workflow_dispatch' in triggers) == (filename == 'security.yml')
    text = (REPO_ROOT / '.github/workflows' / filename).read_text()
    assert 'feature/**' not in text and 'feat/**' not in text


def test_required_aggregate_names_and_always_guards_survive_trigger_change():
    ci = yaml.safe_load((REPO_ROOT / '.github/workflows/ci.yml').read_text())
    security = yaml.safe_load((REPO_ROOT / '.github/workflows/security.yml').read_text())
    assert ci['jobs']['ci-gate']['name'] == 'All CI Checks Passed' and ci['jobs']['ci-gate']['if'] == 'always()'
    assert security['jobs']['security-summary']['name'] == 'Security Gate'
    assert security['jobs']['security-summary']['if'] == 'always()'
    for workflow in (ci, security):
        assert workflow['permissions'] == {'contents': 'read'}


def test_exact_sha_gitleaks_authorization_wiring_is_unchanged():
    for filename in ('ci.yml', 'security.yml'):
        text = (REPO_ROOT / '.github/workflows' / filename).read_text()
        assert 'scripts/ci/evaluate-gitleaks-gate.py' in text
        assert 'GITLEAKS_PR_SOLO_CLOSURES_JSON' in text and 'GITHUB_PR_HEAD_SHA: ${{ github.event.pull_request.head.sha }}' in text
        assert "if: github.event_name == 'pull_request'" in text and "if: github.event_name != 'pull_request'" in text

SECURITY_REQUIRED = ["secret-scan", "trivy-filesystem", "trivy-config", "image-security", "sbom"]


def _run_security_summary(event, message, results):
    workflow = yaml.safe_load((REPO_ROOT / '.github/workflows/security.yml').read_text())
    gate = workflow['jobs']['security-summary']
    assert gate['if'] == 'always()' and set(gate['needs']) == set(SECURITY_REQUIRED)
    step = next(step for step in gate['steps'] if 'run' in step)
    assert "COMMIT_MSG" not in step['env']
    return subprocess.run(['bash', '--noprofile', '--norc', '-e', '-o', 'pipefail', '-c', step['run']],
                          env=dict(os.environ, EVENT_NAME=event, COMMIT_MSG=message, RESULTS=json.dumps(results)),
                          capture_output=True, text=True, timeout=10)


@pytest.mark.parametrize('event', ['push', 'pull_request', 'workflow_dispatch'])
@pytest.mark.parametrize('message', ['feat: add feature', 'docs: [skip ci]', 'docs: [ci skip]'])
@pytest.mark.parametrize('status', ['skipped', 'failure', 'cancelled', 'missing'])
@pytest.mark.parametrize('job', SECURITY_REQUIRED)
def test_security_gate_rejects_any_non_success_mandatory_job(event, message, status, job):
    results = {name: {'result': 'success'} for name in SECURITY_REQUIRED}
    if status == 'missing':
        del results[job]
    else:
        results[job]['result'] = status
    res = _run_security_summary(event, message, results)
    assert res.returncode != 0 and f'{job} (status: {status})' in res.stdout
    assert 'ALL PASSED' not in res.stdout


@pytest.mark.parametrize('message', ['feat: ok', 'docs: [skip ci]'])
def test_security_gate_all_skipped_is_never_success(message):
    res = _run_security_summary('push', message, {name: {'result': 'skipped'} for name in SECURITY_REQUIRED})
    assert res.returncode != 0 and 'intentionally' not in res.stdout and 'ALL PASSED' not in res.stdout
    assert _run_security_summary('push', 'ok', {name: {'result': 'success'} for name in SECURITY_REQUIRED}).returncode == 0


@pytest.mark.parametrize('filename', ['ci.yml', 'security.yml'])
def test_workflows_contain_no_skip_directive_bypass(filename):
    text = (REPO_ROOT / '.github/workflows' / filename).read_text()
    workflow = yaml.safe_load(text)
    for marker in ('[skip ci]', '[ci skip]', 'head_commit.message', 'is_intentional_skip', 'COMMIT_MSG'):
        assert marker not in text, marker
    for name, job in workflow['jobs'].items():
        assert job.get('if') in (None, 'always()'), name  # only the aggregate gates may use if: always()
        if job.get('if') == 'always()':
            assert name in ('ci-gate', 'security-summary')


def test_controller_and_acceptance_workflows_env_contract(monkeypatch, tmp_path):
    """Ensure release-controllers.yml and hosted-k8s-acceptance.yml map every validator-required var/secret and fail closed."""
    import hashlib
    import runpy

    rc_wf = yaml.safe_load((REPO_ROOT / '.github/workflows/release-controllers.yml').read_text(encoding='utf-8'))
    acc_wf = yaml.safe_load((REPO_ROOT / '.github/workflows/hosted-k8s-acceptance.yml').read_text(encoding='utf-8'))

    build_job = rc_wf['jobs']['build-and-gate']
    pub_job = rc_wf['jobs']['publish']
    acc_job = acc_wf['jobs']['acceptance']

    assert build_job['environment'] == 'release-verification'
    assert acc_job['environment'] == 'release-verification'
    assert "release-portfolio" in pub_job['environment'] and "release" in pub_job['environment']

    expected_check_env_map = {
        'GH_TOKEN': '${{ github.token }}',
        'GITHUB_TOKEN': '${{ github.token }}',
        'CI_ACQUISITION_APPROVED': '${{ vars.CI_ACQUISITION_APPROVED }}',
        'CI_ACQUISITION_LOCK_SHA256': '${{ vars.CI_ACQUISITION_LOCK_SHA256 }}',
        'CI_CONTROLLER_ACQUISITION_APPROVED': '${{ vars.CI_CONTROLLER_ACQUISITION_APPROVED }}',
        'CI_CONTROLLER_ACQUISITION_LOCK_SHA256': '${{ vars.CI_CONTROLLER_ACQUISITION_LOCK_SHA256 }}',
        'CI_CONTROLLER_ZERO_CASH_VERIFIED': '${{ vars.CI_CONTROLLER_ZERO_CASH_VERIFIED }}',
        'HOSTED_EXECUTION_LOCK_SHA256': '${{ vars.HOSTED_EXECUTION_LOCK_SHA256 }}',
        'SEMANTIC_CANDIDATE_SHA256': '${{ vars.SEMANTIC_CANDIDATE_SHA256 }}',
        'ARGOCD_CHART_TRUST_KEY_SHA256': '${{ vars.ARGOCD_CHART_TRUST_KEY_SHA256 }}',
        'ARGOCD_CHART_TRUST_PUBLIC_KEY': '${{ vars.ARGOCD_CHART_TRUST_PUBLIC_KEY }}',
        'ARGOCD_CHART_TRUST_ENROLLMENT': '${{ secrets.ARGOCD_CHART_TRUST_ENROLLMENT }}',
    }
    for k, expr in expected_check_env_map.items():
        assert build_job['env'].get(k) == expr, f"release-controllers build-and-gate missing/mismatched env {k}"
        assert acc_job['env'].get(k) == expr, f"hosted-k8s-acceptance missing/mismatched env {k}"

    assert pub_job['env'].get('PORTFOLIO_PUBLICATION_PUBLIC_KEY') == '${{ vars.PORTFOLIO_PUBLICATION_PUBLIC_KEY }}'
    assert pub_job['env'].get('PORTFOLIO_PUBLICATION_KEY_SHA256') == '${{ vars.PORTFOLIO_PUBLICATION_KEY_SHA256 }}'
    assert pub_job['env'].get('CI_CONTROLLER_ZERO_CASH_VERIFIED') == '${{ vars.CI_CONTROLLER_ZERO_CASH_VERIFIED }}'
    assert pub_job['env'].get('ARGOCD_CHART_TRUST_KEY_SHA256') == '${{ vars.ARGOCD_CHART_TRUST_KEY_SHA256 }}'
    assert pub_job['env'].get('ARGOCD_CHART_TRUST_PUBLIC_KEY') == '${{ vars.ARGOCD_CHART_TRUST_PUBLIC_KEY }}'
    assert pub_job['env'].get('ARGOCD_CHART_TRUST_ENROLLMENT') == '${{ secrets.ARGOCD_CHART_TRUST_ENROLLMENT }}'
    pub_step = next(s for s in pub_job['steps'] if 'release_controllers.py' in s.get('run', ''))
    assert pub_step['env'].get('RELEASE_PUBLISH_APPROVED') == 'true'
    assert pub_step['env'].get('GH_TOKEN') == '${{ github.token }}'
    assert pub_step['env'].get('PORTFOLIO_PUBLICATION_APPROVAL') == '${{ secrets.PORTFOLIO_PUBLICATION_APPROVAL }}'

    acc_mod = runpy.run_path(str(REPO_ROOT / 'scripts/ci/hosted_k8s_acceptance.py'))

    def good_api(path):
        if path == 'repos/sufiyannadeem/cloudforge-ai':
            return {'private': False, 'visibility': 'public', 'owner': {'login': 'sufiyannadeem'}}
        if path == 'repos/sufiyannadeem/cloudforge-ai/environments/release-verification':
            return {'can_admins_bypass': False, 'protection_rules': [{'type': 'required_reviewers', 'reviewers': [{'id': 1}]}]}
        raise AssertionError(path)

    # Exercise check-env strictly with ONLY keys declared in build-and-gate YAML env
    for wf_env_keys in (build_job['env'], acc_job['env']):
        simulated = {
            'GITHUB_ACTIONS': 'true',
            'RUNNER_ENVIRONMENT': 'github-hosted',
            'GITHUB_REF': 'refs/heads/main',
            'GITHUB_REPOSITORY': 'sufiyannadeem/cloudforge-ai',
        }
        for key in wf_env_keys:
            if key in ('CI_ACQUISITION_APPROVED', 'CI_CONTROLLER_ACQUISITION_APPROVED', 'CI_CONTROLLER_ZERO_CASH_VERIFIED'):
                simulated[key] = 'true'
            elif key.endswith('_SHA256'):
                simulated[key] = 'a' * 64
            else:
                simulated[key] = 'populated'
        for k, v in simulated.items():
            monkeypatch.setenv(k, v)
        assert acc_mod['verify_zero_cash_and_environment'](api_fn=good_api)['status'] == 'ZERO_CASH_AND_ENV_VERIFIED'

    # Negative controls: missing/malformed SEMANTIC_CANDIDATE_SHA256 and other pins fail closed
    for pin in ('SEMANTIC_CANDIDATE_SHA256', 'HOSTED_EXECUTION_LOCK_SHA256', 'CI_CONTROLLER_ACQUISITION_LOCK_SHA256'):
        for bad in ('', 'short', 'g' * 64, '0' * 64):
            monkeypatch.setenv(pin, bad)
            with pytest.raises(ValueError, match=pin):
                acc_mod['verify_zero_cash_and_environment'](api_fn=good_api)
        monkeypatch.setenv(pin, 'a' * 64)

    # Missing secrets in publish contract fail closed
    ctrl_pub = runpy.run_path(str(REPO_ROOT / 'scripts/ci/release_controllers.py'))
    chart_mod = runpy.run_path(str(REPO_ROOT / 'deploy/release/valkey-core/verify_chart_trust.py'))
    with pytest.raises(ValueError, match='Owner-signed ARGOCD_CHART_TRUST'):
        monkeypatch.delenv('ARGOCD_CHART_TRUST_ENROLLMENT', raising=False)
        chart_mod['main'](['--quarantine-dir', str(tmp_path)])
    assert 'verify_portfolio_approval' in runpy.run_path(str(REPO_ROOT / 'scripts/release-images.py'))
    assert callable(ctrl_pub['publish_controllers'])

    # Cross-revision semantic substitution rejection
    rel_mod = runpy.run_path(str(REPO_ROOT / 'scripts/release-images.py'))
    m1_sha = '1' * 40
    m3_sha = '3' * 40
    acq_sha = hashlib.sha256((REPO_ROOT / 'ci/integration-acquisition.json').read_bytes()).hexdigest()
    binding = {
        'candidate_sha256': 'a' * 64,
        'preparation_source': m1_sha,
        'acquisition_sha256': acq_sha,
        'configuration_sha256': 'b' * 64,
        'provenance_sha256': 'c' * 64,
        'runtime_sha256': 'd' * 64,
    }
    monkeypatch.setenv('SEMANTIC_CANDIDATE_SHA256', 'a' * 64)
    rel_mod['validate_semantic_binding'](binding, m1_sha)
    with pytest.raises(ValueError, match='Semantic acquisition contract mismatch'):
        rel_mod['validate_semantic_binding'](binding, m3_sha)
    monkeypatch.setenv('SEMANTIC_CANDIDATE_SHA256', 'e' * 64)
    with pytest.raises(ValueError, match='Semantic acquisition contract mismatch'):
        rel_mod['validate_semantic_binding'](binding, m1_sha)


def _extract_disk_check_snippet(wf_rel_path: str, job_name: str) -> list[str]:
    wf = yaml.safe_load((REPO_ROOT / wf_rel_path).read_text(encoding='utf-8'))
    steps = wf['jobs'][job_name]['steps']
    step = next(
        s for s in steps
        if s.get('name') == 'Enforce zero-cash hosted execution, protected env, controller pins, and minimum 8 GiB free disk'
    )
    lines = [line.strip() for line in step['run'].splitlines() if line.strip()]
    start = next(i for i, line in enumerate(lines) if line.startswith('avail='))
    return lines[start:]


def test_controller_and_acceptance_disk_check_real_gnu_df_and_boundaries(tmp_path):
    """Execute extracted workflow disk checks under real Bash + GNU df and verify boundary/malformed/error cases."""
    import re
    import shutil

    # Ensure no workflow combines mutually exclusive GNU df -P and --output options.
    for wf_path in sorted((REPO_ROOT / '.github/workflows').glob('*.yml')):
        raw = wf_path.read_text(encoding='utf-8')
        assert not re.search(r'\bdf\b[^\n]*-P[^\n]*--output', raw), f"Incompatible df -P --output in {wf_path}"
        assert not re.search(r'\bdf\b[^\n]*--output[^\n]*-P', raw), f"Incompatible df --output -P in {wf_path}"

    targets = (
        ('.github/workflows/release-controllers.yml', 'build-and-gate'),
        ('.github/workflows/hosted-k8s-acceptance.yml', 'acceptance'),
    )
    real_avail_host = os.statvfs(tmp_path).f_bavail * os.statvfs(tmp_path).f_frsize

    for wf_rel, job_name in targets:
        snippet_lines = _extract_disk_check_snippet(wf_rel, job_name)
        assert snippet_lines[0] == "avail=$(LC_ALL=C df -B1 --output=avail \"$RUNNER_TEMP\" | tail -n1 | tr -d '[:space:]')"
        assert snippet_lines[-1] == 'test "$avail" -ge 8589934592'
        script = 'set -euo pipefail\n' + '\n'.join(snippet_lines) + '\n'

        # 1. Real GNU df invocation (no mocking).
        real_env = {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'RUNNER_TEMP': str(tmp_path)}
        real_res = subprocess.run(['bash', '-c', script], env=real_env, capture_output=True, text=True)
        if real_avail_host >= 8589934592:
            assert real_res.returncode == 0, f"Real GNU df check failed on {wf_rel}: {real_res.stderr}"
        else:
            assert real_res.returncode != 0

        # 2. Real GNU df failure propagation on missing RUNNER_TEMP path.
        missing_dir = tmp_path / f'missing-{job_name}'
        fail_real = subprocess.run(
            ['bash', '-c', script],
            env={'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'RUNNER_TEMP': str(missing_dir)},
            capture_output=True,
            text=True,
        )
        assert fail_real.returncode != 0

        # 3. Boundary, malformed, and failing df output cases (isolated shim bin for df only).
        bash_bin = shutil.which('bash')
        assert bash_bin, 'Missing bash binary'
        shim_bin = tmp_path / f'shim-{job_name}'
        shim_bin.mkdir()
        for tool in ('tail', 'tr'):
            tool_path = shutil.which(tool)
            assert tool_path, f'Missing coreutils binary {tool}'
            (shim_bin / tool).symlink_to(tool_path)
        df_shim = shim_bin / 'df'

        def _run_df_case(body: str) -> subprocess.CompletedProcess[str]:
            df_shim.write_text(f'#!{bash_bin}\n' + body + '\n', encoding='utf-8')
            df_shim.chmod(0o700)
            return subprocess.run(
                [bash_bin, '-c', script],
                env={'PATH': str(shim_bin), 'RUNNER_TEMP': str(tmp_path)},
                capture_output=True,
                text=True,
            )

        # Valid numeric output and exact 8 GiB boundary (8589934592 bytes) pass.
        for ok_val in ('8589934592', '10737418240'):
            res_ok = _run_df_case(f'printf "      Avail\\n  %s  \\n" "{ok_val}"')
            assert res_ok.returncode == 0, f"Expected pass for {ok_val}: {res_ok.stderr}"

        # Below-threshold rejection (8 GiB - 1 byte and 0).
        for low_val in ('8589934591', '0'):
            res_low = _run_df_case(f'printf "Avail\\n%s\\n" "{low_val}"')
            assert res_low.returncode != 0

        # Malformed or empty output rejection.
        for bad_out in (
            '',
            'printf "   \\n"',
            'printf "Avail\\n"',
            'printf "Avail\\n-\\n"',
            'printf "Avail\\n-1\\n"',
            'printf "Avail\\n8589934592.5\\n"',
            'printf "Avail\\n8589934592B\\n"',
        ):
            res_bad = _run_df_case(bad_out)
            assert res_bad.returncode != 0, f"Malformed df output unexpectedly passed: {bad_out!r}"

        # Non-zero df exit status must propagate even if stdout looks numeric.
        res_err = _run_df_case('printf "Avail\\n10737418240\\n"; exit 1')
        assert res_err.returncode != 0


def test_execution_lock_disk_requirements_preserved(tmp_path):
    """Preserve the 8 GiB floor and enrolled 10 GiB hosted-execution.lock.json disk requirement."""
    import hashlib
    import runpy

    exec_lock_path = REPO_ROOT / 'deploy/release/argocd/hosted-execution.lock.json'
    exec_lock = json.loads(exec_lock_path.read_text(encoding='utf-8'))
    exec_sha = hashlib.sha256(exec_lock_path.read_bytes()).hexdigest()
    assert exec_lock['minimum_free_disk_bytes'] == 10737418240
    assert exec_lock['minimum_free_disk_bytes'] >= 8589934592

    rev = runpy.run_path(str(REPO_ROOT / 'deploy/release/argocd/review_inputs.py'))
    policy = rev['verify_execution_budget'](exec_sha, 'full')
    assert policy['minimum_free_disk_bytes'] == 10737418240

    below_floor = {**exec_lock, 'minimum_free_disk_bytes': 8589934591}
    bad_lock_path = tmp_path / 'bad-exec.lock.json'
    bad_lock_path.write_text(json.dumps(below_floor), encoding='utf-8')
    bad_sha = hashlib.sha256(bad_lock_path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='Approved disk is smaller'):
        rev['verify_execution_budget'](bad_sha, 'full', policy_path=bad_lock_path)


def test_release_controllers_image_loading_uses_manifest_load_and_oci_layout(tmp_path):
    """Ensure release-controllers.yml loads valkey-oci via manifest.json and feeds alpine-base.tar via offline oci-layout://."""
    import hashlib
    import tarfile

    rc_raw = (REPO_ROOT / '.github/workflows/release-controllers.yml').read_text(encoding='utf-8')
    assert 'docker load -i "$ARGO_INPUTS/alpine-base.tar"' not in rc_raw
    assert 'skopeo copy "oci:$RUNNER_TEMP/valkey-oci:final"' not in rc_raw
    assert 'docker-image://cloudforge-alpine:locked' not in rc_raw
    assert rc_raw.count('--build-context "cloudforge-alpine:locked=oci-layout://$RUNNER_TEMP/alpine-oci:locked"') == 2

    # Exercise the exact Valkey OCI -> manifest.json + tar packing block from release-controllers.yml.
    rc_wf = yaml.safe_load(rc_raw)
    build_steps = rc_wf['jobs']['build-and-gate']['steps']
    build_step = next(s for s in build_steps if 'valkey-load.tar' in s.get('run', ''))
    run_text = build_step['run']
    py_block = run_text.split("<<'PYVALKEY'\n", 1)[1].split('\nPYVALKEY\n', 1)[0]

    oci_dir = tmp_path / 'valkey-oci'
    blobs = oci_dir / 'blobs/sha256'
    blobs.mkdir(parents=True)
    layer_bytes = b'layer'
    cfg_bytes = b'{}'
    layer_hex = hashlib.sha256(layer_bytes).hexdigest()
    cfg_hex = hashlib.sha256(cfg_bytes).hexdigest()
    (blobs / layer_hex).write_bytes(layer_bytes)
    (blobs / cfg_hex).write_bytes(cfg_bytes)
    manifest_bytes = json.dumps({
        'schemaVersion': 2,
        'config': {'digest': f'sha256:{cfg_hex}', 'size': len(cfg_bytes)},
        'layers': [{'digest': f'sha256:{layer_hex}', 'size': len(layer_bytes)}],
    }).encode('utf-8')
    mf_hex = hashlib.sha256(manifest_bytes).hexdigest()
    (blobs / mf_hex).write_bytes(manifest_bytes)
    (oci_dir / 'oci-layout').write_text('{"imageLayoutVersion":"1.0.0"}', encoding='utf-8')
    (oci_dir / 'index.json').write_text(json.dumps({
        'schemaVersion': 2,
        'manifests': [{'digest': f'sha256:{mf_hex}', 'size': len(manifest_bytes)}],
    }), encoding='utf-8')

    load_tar = tmp_path / 'valkey-load.tar'
    subprocess.run(
        [os.environ.get('PYTHON', 'python3'), '-', str(oci_dir), str(load_tar)],
        input=py_block,
        text=True,
        check=True,
    )
    with tarfile.open(load_tar, 'r') as tf:
        names = set(tf.getnames())
        assert {'oci-layout', 'index.json', 'manifest.json', 'blobs'} <= names
        mf_data = json.loads(tf.extractfile('manifest.json').read().decode('utf-8'))
        assert mf_data[0]['RepoTags'] == ['cloudforge-valkey-core:release']
        assert mf_data[0]['Config'] == f'blobs/sha256/{cfg_hex}'
        assert mf_data[0]['Layers'] == [f'blobs/sha256/{layer_hex}']

    # Verify the extracted PYALPINE block rejects mismatched layer digests and accepts exact pinned digests.
    py_alpine = run_text.split("<<'PYALPINE'\n", 1)[1].split('\nPYALPINE\n', 1)[0]
    bad_tar = tmp_path / 'bad-alpine.tar'
    bad_tar.write_bytes(b'not-the-pinned-alpine-layer')
    bad_res = subprocess.run(
        [os.environ.get('PYTHON', 'python3'), '-', str(bad_tar), str(tmp_path / 'bad-alpine-oci')],
        input=py_alpine,
        capture_output=True,
        text=True,
    )
    assert bad_res.returncode != 0
    assert 'Unexpected alpine-base.tar sha256' in bad_res.stderr



