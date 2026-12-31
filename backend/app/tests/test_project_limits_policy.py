"""The policy that keeps a project inside its own namespace and on its own hosts."""

from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.services import argocd_service, namespace_service as ns
from app.tests.test_project_isolation import _enable_limits, _project

DEPLOY_DIR = Path(__file__).resolve().parents[3] / "deploy" / "k8s"
POLICY_FILE = DEPLOY_DIR / "projects" / "project-limits.yaml"
needs_manifests = pytest.mark.skipif(
    not POLICY_FILE.is_file(), reason="cluster manifests are not checked out"
)


def _manifests() -> dict[str, dict]:
    return {item["kind"]: item for item in yaml.safe_load_all(POLICY_FILE.read_text())}


def _refused(project) -> int:
    with pytest.raises(HTTPException) as error:
        ns.ensure_project_namespace(project)
    return error.value.status_code


@pytest.mark.parametrize("status,expected", [(404, 409), (403, 502)])
@pytest.mark.parametrize(
    "read",
    [
        "read_validating_admission_policy",
        "read_validating_admission_policy_binding",
    ],
)
def test_nothing_is_created_without_the_policy(monkeypatch, read, status, expected):
    admission = _enable_limits(monkeypatch)
    getattr(admission, read).side_effect = ApiException(status=status)
    core = Mock()
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (core, Mock()))
    assert _refused(_project()) == expected
    core.create_namespace.assert_not_called()


@pytest.mark.parametrize(
    "change",
    [
        {"validationActions": ["Audit"]},
        {"policyName": "another-policy"},
        {"matchResources": {"namespaceSelector": {"matchLabels": {"a": "b"}}}},
    ],
)
def test_a_weaker_binding_is_refused(monkeypatch, change):
    admission = _enable_limits(monkeypatch)
    admission.read_validating_admission_policy_binding.return_value["spec"].update(
        change
    )
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (Mock(), Mock()))
    assert _refused(_project()) == 409


def test_a_policy_that_lets_errors_pass_is_refused(monkeypatch):
    admission = _enable_limits(monkeypatch)
    admission.read_validating_admission_policy.return_value["spec"] = {
        "failurePolicy": "Ignore"
    }
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (Mock(), Mock()))
    assert _refused(_project()) == 409


@needs_manifests
def test_the_installed_policy_is_the_one_the_backend_asks_for():
    manifests = _manifests()
    policy = manifests["ValidatingAdmissionPolicy"]
    binding = manifests["ValidatingAdmissionPolicyBinding"]
    assert policy["metadata"]["name"] == ns.PROJECT_LIMITS_POLICY
    assert binding["metadata"]["name"] == ns.PROJECT_LIMITS_POLICY
    admission = Mock()
    admission.read_validating_admission_policy.return_value = policy
    admission.read_validating_admission_policy_binding.return_value = binding
    ns._require_project_limits(admission)
    kustomization = yaml.safe_load((DEPLOY_DIR / "kustomization.yaml").read_text())
    assert "projects/project-limits.yaml" in kustomization["resources"]


@needs_manifests
def test_the_policies_cover_every_project_namespace():
    manifests = _manifests()
    for kind in ("ValidatingAdmissionPolicy", "MutatingAdmissionPolicy"):
        conditions = manifests[kind]["spec"]["matchConditions"]
        assert [item["expression"] for item in conditions] == [
            "request.namespace.startsWith('opsforge-tenant-')"
        ]
    assert ns.new_project_namespace("dev").startswith("opsforge-tenant-")


@needs_manifests
def test_the_policy_checks_everything_that_can_publish_a_project():
    rules = _manifests()["ValidatingAdmissionPolicy"]["spec"]["matchConstraints"][
        "resourceRules"
    ]
    checked = {
        (group, resource)
        for rule in rules
        for group in rule["apiGroups"]
        for resource in rule["resources"]
    }
    assert checked == {
        ("", "pods"),
        ("", "secrets"),
        ("", "services"),
        ("networking.k8s.io", "ingresses"),
        ("gateway.networking.k8s.io", "*"),
        ("traefik.io", "*"),
        ("traefik.containo.us", "*"),
    }
    assert all(rule["operations"] == ["CREATE", "UPDATE"] for rule in rules)


@needs_manifests
def test_only_a_project_with_its_own_namespace_may_use_an_ingress():
    shared = yaml.safe_load(
        (DEPLOY_DIR / "projects" / "opsforge-tenants.yaml").read_text()
    )
    kinds = {item["kind"] for item in shared["spec"]["namespaceResourceWhitelist"]}
    assert "Ingress" not in kinds
    assert ("networking.k8s.io", "Ingress") in argocd_service.ALLOWED_TENANT_KINDS
