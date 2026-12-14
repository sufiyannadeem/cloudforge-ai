"""Provisional portfolio controller resource budgets.

Runtime capacity and load validation remain mandatory.
"""
from copy import deepcopy

PROFILES = {
    "argocd-application-controller": ("250m", "256Mi", "512Mi", "256Mi", "1Gi"),
    "argocd-applicationset-controller": ("100m", "128Mi", "256Mi", "64Mi", "256Mi"),
    "argocd-repo-server": ("200m", "256Mi", "512Mi", "512Mi", "2Gi"),
    "argocd-server": ("100m", "128Mi", "256Mi", "64Mi", "256Mi"),
    "argocd-notifications-controller": ("50m", "64Mi", "128Mi", "64Mi", "256Mi"),
    "redis": ("25m", "128Mi", "256Mi", "64Mi", "256Mi"),
    "secret-init": ("25m", "64Mi", "128Mi", "32Mi", "128Mi"),
    "copyutil": ("25m", "128Mi", "512Mi", "320Mi", "512Mi"),
}


def apply_resources(doc):
    if doc.get("kind") not in {
        "Deployment", "StatefulSet", "Job"
    }:
        return doc

    spec = doc["spec"]["template"]["spec"]

    for group in ("containers", "initContainers"):
        for container in spec.get(group, []):
            name = container["name"]
            if name not in PROFILES:
                raise ValueError("Unreviewed container: " + name)

            cpu, mem, limit, storage, storage_limit = PROFILES[name]
            resources = deepcopy(container.get("resources") or {})

            requests = resources.setdefault("requests", {})
            limits = resources.setdefault("limits", {})

            requests.setdefault("cpu", cpu)
            requests.setdefault("memory", mem)
            requests.setdefault("ephemeral-storage", storage)

            limits.setdefault("memory", limit)
            limits.setdefault("ephemeral-storage", storage_limit)

            container["resources"] = resources

    return doc
