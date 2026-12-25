from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.services import (
    argocd_service,
    logs_service,
    namespace_service,
)
from app.tests.test_project_operations import _create_project, _token


def _project():
    return SimpleNamespace(
        id=42,
        owner_id=17,
        name="checkout",
        environment="prod",
        namespace=namespace_service.new_project_namespace("prod"),
        github_repo_url="https://github.com/example/checkout",
    )


def test_project_targets_are_unique_and_immutable(client):
    token = _token(client, "scope@example.com")
    first = _create_project(client, token, "checkout")
    second = _create_project(client, token, "checkout")
    assert first["namespace"] != second["namespace"]
    assert namespace_service.is_project_namespace(first["namespace"], "dev")
    headers = {"Authorization": f"Bearer {token}"}
    renamed = client.patch(
        f"/api/projects/{first['id']}", headers=headers, json={"name": "new-name"}
    )
    assert renamed.status_code == 200
    assert renamed.json()["data"]["namespace"] == first["namespace"]
    changed = client.patch(
        f"/api/projects/{first['id']}", headers=headers, json={"environment": "prod"}
    )
    assert changed.status_code == 409


def test_application_scope_is_exact_and_immutable():
    project = _project()
    application = argocd_service.application_manifest(project)
    scope = argocd_service.isolated_app_project_manifest(project)
    assert application["metadata"]["name"] == project.namespace
    assert application["spec"]["project"] == project.namespace
    assert application["spec"]["destination"]["namespace"] == project.namespace
    assert application["spec"]["source"]["directory"]["exclude"] == "namespace.yaml"
    assert "CreateNamespace=true" not in application["spec"]["syncPolicy"].get(
        "syncOptions", []
    )
    assert scope["spec"]["sourceRepos"] == [project.github_repo_url]
    assert scope["spec"]["destinations"] == [
        {"server": argocd_service.LOCAL_CLUSTER, "namespace": project.namespace}
    ]
    assert not scope["spec"]["clusterResourceWhitelist"]
    assert not {"Namespace", "Role", "RoleBinding", "NetworkPolicy"} & {
        item["kind"] for item in scope["spec"]["namespaceResourceWhitelist"]
    }
    project.name = "renamed"
    assert argocd_service.app_name(project) == project.namespace


def _enable_limits(monkeypatch):
    monkeypatch.setattr(
        namespace_service.settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", True
    )
    monkeypatch.setattr(
        namespace_service.settings,
        "PROJECT_NAMESPACE_QUOTA",
        {
            "pods": "4",
            "requests.cpu": "1",
            "requests.memory": "1Gi",
            "limits.cpu": "2",
            "limits.memory": "2Gi",
            "requests.storage": "1Gi",
            "persistentvolumeclaims": "1",
        },
    )
    monkeypatch.setattr(
        namespace_service.settings,
        "PROJECT_CONTAINER_LIMITS",
        {
            "default": {"cpu": "500m", "memory": "256Mi"},
            "defaultRequest": {"cpu": "100m", "memory": "128Mi"},
        },
    )


def test_provisioning_requires_operator_approval_and_limits(monkeypatch):
    cluster = Mock()
    monkeypatch.setattr(namespace_service, "_cluster_apis", cluster)
    monkeypatch.setattr(
        namespace_service.settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", False
    )
    project = _project()
    with pytest.raises(HTTPException) as error:
        namespace_service.ensure_project_namespace(project)
    assert error.value.status_code == 503
    monkeypatch.setattr(
        namespace_service.settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", True
    )
    monkeypatch.setattr(namespace_service.settings, "PROJECT_NAMESPACE_QUOTA", {})
    monkeypatch.setattr(namespace_service.settings, "PROJECT_CONTAINER_LIMITS", {})
    with pytest.raises(HTTPException) as error:
        namespace_service.ensure_project_namespace(project)
    assert error.value.status_code == 503
    cluster.assert_not_called()


def test_provisions_owned_namespace_and_rejects_foreign_namespace(monkeypatch):
    project = _project()
    _enable_limits(monkeypatch)
    core, networking = Mock(), Mock()
    monkeypatch.setattr(namespace_service, "_cluster_apis", lambda: (core, networking))
    core.read_namespace.side_effect = ApiException(status=404)
    core.create_namespace.side_effect = lambda body: body
    networking.read_namespaced_network_policy.return_value = (
        namespace_service.network_policy_manifest(project)
    )
    for api, resource in (
        (core, "resource_quota"),
        (core, "limit_range"),
    ):
        getattr(api, f"read_namespaced_{resource}").side_effect = ApiException(
            status=404
        )
        getattr(api, f"create_namespaced_{resource}").side_effect = (
            lambda namespace, body: body
        )
    assert namespace_service.ensure_project_namespace(project) == project.namespace
    assert (
        core.create_namespace.call_args.kwargs["body"]["metadata"]["labels"][
            "opsforge.io/owner-id"
        ]
        == "17"
    )
    assert core.create_namespaced_resource_quota.call_args.args[0] == project.namespace
    assert core.create_namespaced_limit_range.call_args.args[0] == project.namespace
    networking.create_namespaced_network_policy.assert_not_called()
    networking.read_namespaced_network_policy.assert_called_once_with(
        "opsforge-tenant-isolation", project.namespace
    )
    foreign = namespace_service.namespace_manifest(project)
    foreign["metadata"]["labels"]["opsforge.io/owner-id"] = "999"
    core.read_namespace.side_effect = None
    core.read_namespace.return_value = foreign
    networking.reset_mock()
    with pytest.raises(HTTPException) as error:
        namespace_service.ensure_project_namespace(project)
    assert error.value.status_code == 409
    networking.create_namespaced_network_policy.assert_not_called()


def test_rejects_widened_argocd_scope():
    project = _project()
    api = Mock()
    desired = argocd_service.isolated_app_project_manifest(project)
    api.get_namespaced_custom_object.side_effect = ApiException(status=404)
    api.create_namespaced_custom_object.return_value = desired
    argocd_service._ensure_isolated_app_project(api, project, create=True)
    assert api.create_namespaced_custom_object.call_args.kwargs["body"] == desired
    widened = deepcopy(desired)
    widened["spec"]["sourceRepos"] = ["*"]
    api.get_namespaced_custom_object.side_effect = None
    api.get_namespaced_custom_object.return_value = widened
    with pytest.raises(HTTPException) as error:
        argocd_service._ensure_isolated_app_project(api, project)
    assert error.value.status_code == 409


def test_loki_does_not_return_foreign_namespace_streams(monkeypatch):
    project = _project()
    result = Mock()
    result.json.return_value = {
        "status": "success",
        "data": {
            "result": [
                {
                    "stream": {"namespace": project.namespace},
                    "values": [["1700000000000000000", "own message"]],
                },
                {
                    "stream": {"namespace": "foreign"},
                    "values": [["1700000000000000000", "foreign message"]],
                },
            ]
        },
    }
    query = Mock(return_value=result)
    monkeypatch.setattr(logs_service.httpx, "get", query)
    rows = logs_service._loki_query(project.namespace, None, None, 10)
    assert [row["message"] for row in rows] == ["own message"]
    assert (
        query.call_args.kwargs["params"]["query"]
        == '{namespace="' + project.namespace + '"}'
    )
