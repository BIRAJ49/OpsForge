from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from app.core.config import settings
from app.models.project import Environment
from app.services import argocd_service

DEPLOY_DIR = Path(__file__).resolve().parents[3] / "deploy" / "k8s"
TENANT_PROJECT_FILE = DEPLOY_DIR / "projects" / "opsforge-tenants.yaml"


def _project():
    return SimpleNamespace(
        id=7,
        name="shop",
        environment=Environment.dev,
        namespace="opsforge",
        github_repo_url="https://github.com/example/shop",
    )


def test_default_project_keeps_the_repository_namespace(monkeypatch):
    monkeypatch.setattr(settings, "ARGOCD_TENANT_PROJECT", "default")
    spec = argocd_service.application_manifest(_project())["spec"]
    assert spec["project"] == "default"
    # Leaving namespace.yaml out here would let Argo CD prune the shared namespace.
    assert "directory" not in spec["source"]
    assert "syncOptions" not in spec["syncPolicy"]


def test_tenant_project_creates_the_namespace(monkeypatch):
    monkeypatch.setattr(settings, "ARGOCD_TENANT_PROJECT", "opsforge-tenants")
    spec = argocd_service.application_manifest(_project())["spec"]
    assert spec["project"] == "opsforge-tenants"
    assert spec["source"]["path"] == "k8s"
    assert spec["source"]["directory"] == {"exclude": "namespace.yaml"}
    assert spec["syncPolicy"]["syncOptions"] == ["CreateNamespace=true"]
    assert spec["destination"]["namespace"] == "opsforge"


def test_tenant_project_leaves_other_sources_untyped(monkeypatch):
    monkeypatch.setattr(settings, "ARGOCD_TENANT_PROJECT", "opsforge-tenants")
    spec = argocd_service.application_manifest(_project(), path="helm")["spec"]
    # A directory block would make Argo CD render a Helm chart as plain files.
    assert "directory" not in spec["source"]
    assert spec["syncPolicy"]["syncOptions"] == ["CreateNamespace=true"]


@pytest.mark.skipif(
    not TENANT_PROJECT_FILE.is_file(), reason="cluster manifests are not checked out"
)
def test_tenant_app_project_matches_the_backend_settings():
    project = yaml.safe_load(TENANT_PROJECT_FILE.read_text())
    kustomization = yaml.safe_load((DEPLOY_DIR / "kustomization.yaml").read_text())
    configmap = yaml.safe_load((DEPLOY_DIR / "opsforge" / "configmap.yaml").read_text())
    data = configmap["data"]

    assert "projects/opsforge-tenants.yaml" in kustomization["resources"]
    assert project["kind"] == "AppProject"
    assert project["metadata"]["name"] == data["ARGOCD_TENANT_PROJECT"]
    assert project["metadata"]["namespace"] == data["ARGOCD_NAMESPACE"]
    spec = project["spec"]
    assert spec["sourceRepos"] == ["https://github.com/*/*"]
    assert {item["namespace"] for item in spec["destinations"]} == {
        data["KUBERNETES_DEFAULT_NAMESPACE"],
        data["KUBERNETES_PRODUCTION_NAMESPACE"],
    }
    assert {item["server"] for item in spec["destinations"]} == {
        "https://kubernetes.default.svc"
    }
    assert spec["clusterResourceWhitelist"] == []
    kinds = {
        (item["group"], item["kind"]) for item in spec["namespaceResourceWhitelist"]
    }
    assert ("apps", "Deployment") in kinds
    assert not {kind for _group, kind in kinds} & {
        "Namespace",
        "Role",
        "RoleBinding",
        "ServiceAccount",
    }
