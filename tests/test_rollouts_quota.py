"""Unit regressions for Rollouts evaluator/quota remediation and hosted gate ordering.

Purely offline unit tests; never establishes live Kubernetes quota enforcement.
"""
import ast
import copy
import json
from pathlib import Path
import runpy
from types import SimpleNamespace
import pytest

ROOT = Path(__file__).resolve().parents[1]
QUOTA = runpy.run_path(str(ROOT / "scripts/ci/rollouts_quota.py"))
HOSTED_PATH = ROOT / "scripts/ci/hosted_k8s_acceptance.py"

CRD = {
    "apiVersion": "apiextensions.k8s.io/v1",
    "kind": "CustomResourceDefinition",
    "metadata": {"name": "rollouts.argoproj.io"},
    "spec": {
        "group": "argoproj.io",
        "scope": "Namespaced",
        "names": {"plural": "rollouts", "kind": "Rollout"},
        "versions": [{
            "name": "v1alpha1",
            "served": True,
            "storage": True,
            "schema": {"openAPIV3Schema": {"properties": {"spec": {"properties": {"paused": {}, "replicas": {}}}}}},
        }],
    },
    "status": {
        "conditions": [{"type": "Established", "status": "True"}, {"type": "NamesAccepted", "status": "True"}],
        "acceptedNames": {"plural": "rollouts"},
        "storedVersions": ["v1alpha1"],
    },
}

DISCOVERY = {
    "groupVersion": "argoproj.io/v1alpha1",
    "resources": [{
        "name": "rollouts",
        "kind": "Rollout",
        "namespaced": True,
        "verbs": ["get", "list", "watch", "create", "delete"],
    }],
}

ERROR = (
    'Error from server (Forbidden): error when creating "STDIN": '
    'rollouts.argoproj.io "proof" is forbidden: exceeded quota: tenant-budget, '
    "requested: count/rollouts.argoproj.io=1, used: count/rollouts.argoproj.io=4, "
    "limited: count/rollouts.argoproj.io=4"
)


def test_exact_pinned_crd_scope_and_versions_are_supported():
    QUOTA["verify_crd"](CRD)
    QUOTA["verify_discovery"](DISCOVERY)


@pytest.mark.parametrize("change", ["unserved", "cluster-scope", "unestablished", "wrong-plural", "unstored"])
def test_crd_variants_fail_closed(change):
    value = copy.deepcopy(CRD)
    if change == "unserved":
        value["spec"]["versions"][0]["served"] = False
    elif change == "cluster-scope":
        value["spec"]["scope"] = "Cluster"
    elif change == "unestablished":
        value["status"]["conditions"][0]["status"] = "False"
    elif change == "wrong-plural":
        value["status"]["acceptedNames"]["plural"] = "wrong"
    elif change == "unstored":
        value["status"]["storedVersions"] = []
    with pytest.raises(ValueError):
        QUOTA["verify_crd"](value)


@pytest.mark.parametrize("change", ["wrong-group", "subresource-only", "no-create", "cluster-scope"])
def test_discovery_must_expose_real_namespaced_rollouts(change):
    value = copy.deepcopy(DISCOVERY)
    if change == "wrong-group":
        value["groupVersion"] = "other/v1"
    elif change == "subresource-only":
        value["resources"][0]["name"] = "rollouts/status"
    elif change == "no-create":
        value["resources"][0]["verbs"].remove("create")
    elif change == "cluster-scope":
        value["resources"][0]["namespaced"] = False
    with pytest.raises(ValueError):
        QUOTA["verify_discovery"](value)


def test_exact_requested_used_limit_denial_required():
    assert QUOTA["genuine_quota_denial"](SimpleNamespace(returncode=1, stderr=ERROR))
    assert not QUOTA["genuine_quota_denial"](SimpleNamespace(returncode=1, stderr=ERROR.replace("tenant-budget,", "tenant-budget ")))


@pytest.mark.parametrize("message", [
    ERROR.replace("(Forbidden)", "(Timeout)"),
    ERROR.replace("tenant-budget", "other"),
    ERROR.replace("tenant-budget", "tenant-budget-other"),
    ERROR.replace("rollouts.argoproj.io", "deployments.apps"),
    ERROR.replace("used: count/rollouts.argoproj.io=4", "used: count/rollouts.argoproj.io=3"),
    ERROR.replace("limited: count/rollouts.argoproj.io=4", "limited: count/rollouts.argoproj.io=5"),
    "Warning: " + ERROR + "\nError from server (Forbidden): RBAC denied",
    "Error from server (Forbidden): ValidatingAdmissionPolicy denied request",
])
def test_other_denials_warnings_or_limits_never_pass(message):
    assert not QUOTA["genuine_quota_denial"](SimpleNamespace(returncode=1, stderr=message))


@pytest.mark.parametrize("returncode", [0, 2])
def test_success_or_transport_exit_never_counts_as_quota_denial(returncode):
    assert not QUOTA["genuine_quota_denial"](SimpleNamespace(returncode=returncode, stderr=ERROR))


def test_positive_and_negative_objects_differ_only_in_name():
    template = {"metadata": {"name": "original", "namespace": "cf-unit"}, "spec": {"replicas": 2, "paused": False}}
    before = copy.deepcopy(template)
    first = QUOTA["positive_object"](template, "proof-0", "owner")
    last = QUOTA["positive_object"](template, "proof-4", "owner")
    assert template == before and first["spec"]["replicas"] == 0 and first["spec"]["paused"] is True
    first["metadata"]["name"] = last["metadata"]["name"]
    assert first == last


def test_expired_registration_budget_does_not_issue_positive_operations():
    class Gate:
        def read(self, *args):
            return CRD

        def kubectl(self, *args, **kwargs):
            raise AssertionError("No API calls after expired deadline")

    with pytest.raises(ValueError, match="deadline"):
        QUOTA["wait_registered"](Gate(), None, "node", 0, lambda _x: None)


def test_wait_registered_requires_discovery_and_controller_marker():
    records = []

    class Gate:
        def read(self, kind, name):
            assert kind == "crd" and name == QUOTA["RESOURCE"]
            return CRD

        def kubectl(self, args, ok=True):
            assert args == ["get", "--raw", "/apis/argoproj.io/v1alpha1"]
            return SimpleNamespace(returncode=0, stdout=json.dumps(DISCOVERY), stderr="")

    def command(args, timeout=5):
        if "ps" in args:
            return SimpleNamespace(stdout=json.dumps({"containers": [{"id": "a" * 12, "metadata": {"name": "kube-controller-manager"}, "state": "CONTAINER_RUNNING"}]}), stderr="")
        return SimpleNamespace(stdout='I1224 10:27:07.191693 1 resource_quota_monitor.go:229] "QuotaMonitor created object count evaluator" resource="rollouts.argoproj.io"\n', stderr="")

    import time
    QUOTA["wait_registered"](Gate(), command, "node-1", time.monotonic() + 10, records.append)
    assert records == [{"phase": "rollouts-registration", "discovered": True, "evaluator_registered": True}]


def test_enforcement_runs_four_creates_fifth_denial_and_cleanup():
    ns = "cf-11111111-1111-4111-8111-111111111111"
    hard = {"count/rollouts.argoproj.io": "4", "pods": "12"}
    created = {}
    records = []

    class Gate:
        def read(self, kind, name, namespace):
            assert kind == "resourcequota" and name == "tenant-budget" and namespace == ns
            return {
                "spec": {"hard": dict(hard)},
                "status": {"hard": dict(hard), "used": {"count/rollouts.argoproj.io": str(len(created))}},
            }

        def kubectl(self, args, body=None, ok=True, timeout=20):
            if args[0] == "get" and "--ignore-not-found=true" in args:
                name = args[2]
                out = json.dumps(created[name]) if name in created else ""
                return SimpleNamespace(returncode=0, stdout=out, stderr="")
            if args[0] == "get":
                return SimpleNamespace(returncode=0, stdout=json.dumps({"items": list(created.values())}), stderr="")
            if args[0] == "create":
                name = body["metadata"]["name"]
                if len(created) < 4:
                    obj = copy.deepcopy(body)
                    obj["metadata"]["uid"] = "uid-" + name
                    created[name] = obj
                    return SimpleNamespace(returncode=0, stdout=json.dumps(obj), stderr="")
                return SimpleNamespace(returncode=1, stdout="", stderr=ERROR)
            if args[0] == "delete":
                created.pop(args[2], None)
                return SimpleNamespace(returncode=0, stdout="", stderr="")
            raise AssertionError(args)

    import time
    template = {"apiVersion": "argoproj.io/v1alpha1", "kind": "Rollout", "metadata": {"name": "tmpl", "namespace": ns}, "spec": {"replicas": 1}}
    QUOTA["enforcement"](Gate(), template, "owner1", time.monotonic() + 10, records.append)
    assert created == {}
    assert records[-1] == {
        "phase": "quota-proof",
        "namespace": ns,
        "status": "PASS",
        "positive_creates": 4,
        "negative_denials": 1,
        "real_usage_restored": "0",
    }


def test_hosted_acceptance_integrates_r8_r9_gates_and_preserves_predicate():
    hosted_src = HOSTED_PATH.read_text(encoding="utf-8")
    quota_src = (ROOT / "scripts/ci/rollouts_quota.py").read_text(encoding="utf-8")
    ast.parse(hosted_src)
    ast.parse(quota_src)
    assert hosted_src.index('rollouts_mod["wait_registered"]') < hosted_src.index('tenant_mod["render"](cfg)')
    assert hosted_src.index('gate.admission_ready(cfg)') < hosted_src.index('verify_native_namespace_regressions')
    assert hosted_src.index('verify_native_namespace_regressions') < hosted_src.index('verify_native_omissions')
    assert hosted_src.index('verify_native_omissions') < hosted_src.index('rollouts_mod["enforcement"]')
    assert hosted_src.index('rollouts_mod["enforcement"]') < hosted_src.index("rq = gate.read(\"resourcequota\", \"tenant-budget\", ns_wait)")
    assert "accounting_deadline = time.monotonic() + 180.0" in hosted_src
    assert "--dry-run" not in quota_src and "['patch'" not in quota_src and "['replace'" not in quota_src
    nodes = [
        n for n in ast.walk(ast.parse(hosted_src))
        if isinstance(n, ast.If) and "rq.get('status'" in ast.unparse(n.test) and "count/rollouts.argoproj.io" in ast.unparse(n.test)
    ]
    assert len(nodes) == 1


def test_hosted_workflow_provides_regression_dependencies_and_failure_retention():
    wf_raw = (ROOT / ".github/workflows/hosted-k8s-acceptance.yml").read_text(encoding="utf-8")
    assert "tests/requirements-ci.lock" in wf_raw
    assert "tests/requirements-security-ci.lock" in wf_raw
    assert "pytest==" in (ROOT / "tests/requirements-ci.lock").read_text(encoding="utf-8")
    sec_lock = (ROOT / "tests/requirements-security-ci.lock").read_text(encoding="utf-8")
    assert "pyyaml==" in sec_lock and "jsonschema==" in sec_lock
    assert "if: always()" in wf_raw and "acceptance-receipt.json" in wf_raw

    hosted_src = HOSTED_PATH.read_text(encoding="utf-8")
    assert '"tenant_diagnostics": gate.diagnostics if gate is not None else []' in hosted_src
    assert '"rollouts_accounting": rollouts_accounting' in hosted_src


def test_consolidated_paths_satisfy_release_reuse_allowlist():
    hosted_mod = runpy.run_path(str(HOSTED_PATH))
    paths = [
        "scripts/ci/hosted_k8s_acceptance.py",
        "scripts/ci/rollouts_quota.py",
        "scripts/render-tenant-isolation.py",
        "scripts/verify-tenant-acceptance.py",
        "tests/fixtures/tenant-isolation-baseline-434e4b43.json",
        "tests/test_hosted_k8s_acceptance.py",
        "tests/test_rollouts_quota.py",
        "tests/test_tenant_admission_readiness.py",
        "tests/test_tenant_cel_equivalence.py",
        "tests/test_tenant_cel_safety.py",
        "tests/test_tenant_expected_denials.py",
        "tests/test_tenant_schema_consistency.py",
    ]
    for path in paths:
        assert not any(path.startswith(d) for d in hosted_mod["DENIED_APP_REUSE_PREFIXES"])
        assert any(path == a or path.startswith(a) for a in hosted_mod["INFRA_ONLY_ALLOWED_PREFIXES"])
