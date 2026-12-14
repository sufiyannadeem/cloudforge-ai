import copy
import runpy
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "deploy/release"
POLICY = runpy.run_path(
    str(BASE / "valkey-core/controller_resources.py")
)

apply = POLICY["apply_resources"]
profiles = POLICY["PROFILES"]


def workload(name, resources=None):
    return {
        "kind": "Deployment",
        "spec": {
            "template": {
                "spec": {
                    "containers": [{
                        "name": name,
                        "resources": resources or {}
                    }]
                }
            }
        }
    }


@pytest.mark.parametrize("name", sorted(profiles))
def test_required_resource_fields(name):
    doc = apply(workload(name))
    r = doc["spec"]["template"]["spec"]["containers"][0]["resources"]

    assert {"cpu", "memory", "ephemeral-storage"} <= r["requests"].keys()
    assert {"memory", "ephemeral-storage"} <= r["limits"].keys()


def test_unknown_container_denied():
    with pytest.raises(ValueError, match="Unreviewed container"):
        apply(workload("unknown-sidecar"))


def test_existing_resources_preserved():
    existing = {
        "requests": {"cpu": "300m", "memory": "256Mi"},
        "limits": {"cpu": "500m", "memory": "512Mi"}
    }
    doc = apply(workload("redis", copy.deepcopy(existing)))
    actual = doc["spec"]["template"]["spec"]["containers"][0]["resources"]

    for group, values in existing.items():
        for key, value in values.items():
            assert actual[group][key] == value


@pytest.mark.parametrize("filename", [
    "manifests.yaml",
    "valkey-replacement.yaml"
])
def test_committed_manifests_are_idempotent(filename):
    docs = [
        d for d in yaml.safe_load_all(
            (BASE / "argocd" / filename).read_text()
        ) if d
    ]

    assert [apply(copy.deepcopy(d)) for d in docs] == docs


def test_non_workload_unchanged():
    doc = {"kind": "ConfigMap", "data": {"key": "value"}}
    assert apply(copy.deepcopy(doc)) == doc


def test_copyutil_budget_covers_hardened_binary():
    cpu, mem, mem_limit, storage, storage_limit = profiles["copyutil"]
    assert cpu == "25m"
    assert mem in {"128Mi", "256Mi", "512Mi"}
    assert mem_limit == "512Mi"
    assert storage in {"320Mi", "384Mi", "512Mi"}
    assert storage_limit == "512Mi"
