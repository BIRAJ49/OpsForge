from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.services import (
    argocd_service,
    logs_service,
    monitoring_service,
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
    second = _create_project(client, token, "checkout", description="Another one")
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
            "limits.ephemeral-storage": "1Gi",
        },
    )
    monkeypatch.setattr(
        namespace_service.settings,
        "PROJECT_CONTAINER_LIMITS",
        {
            "default": {
                "cpu": "500m",
                "memory": "256Mi",
                "ephemeral-storage": "256Mi",
            },
            "defaultRequest": {
                "cpu": "100m",
                "memory": "128Mi",
                "ephemeral-storage": "64Mi",
            },
        },
    )
    admission = Mock()
    admission.read_validating_admission_policy.return_value = {
        "spec": {"failurePolicy": "Fail"}
    }
    admission.read_validating_admission_policy_binding.return_value = {
        "spec": {
            "policyName": namespace_service.PROJECT_LIMITS_POLICY,
            "validationActions": ["Deny"],
        }
    }
    monkeypatch.setattr(
        namespace_service.client, "AdmissionregistrationV1Api", lambda _: admission
    )
    return admission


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


def test_telemetry_only_queries_verified_namespace(monkeypatch):
    project = _project()
    monkeypatch.setattr(monitoring_service.settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(
        monitoring_service, "verify_project_namespace", lambda p: p.namespace
    )

    def prometheus(path, params):
        if path == "/api/v1/alerts":
            return {
                "alerts": [
                    {
                        "state": "firing",
                        "labels": {
                            "namespace": project.namespace,
                            "alertname": "OwnAlert",
                        },
                    },
                    {
                        "state": "firing",
                        "labels": {"namespace": "another", "alertname": "OtherAlert"},
                    },
                    {
                        "state": "pending",
                        "labels": {
                            "namespace": project.namespace,
                            "alertname": "PendingAlert",
                        },
                    },
                ]
            }
        assert path == "/api/v1/query_range"
        assert f'namespace="{project.namespace}"' in params["query"]
        return {"result": [{"values": [[1700000000, "0.25"], [1700000120, "NaN"]]}]}

    query = Mock(side_effect=prometheus)
    monkeypatch.setattr(monitoring_service, "_prometheus_get", query)
    result = monitoring_service.project_telemetry(project)
    assert result["metrics_mode"] == "prometheus"
    assert set(result["metrics"]) == {"cpu_cores", "memory_mib", "restarts"}
    for metric in result["metrics"].values():
        assert len(metric["data"]) == 1
        assert metric["data"][0]["value"] == 0.25
    assert [item["name"] for item in result["alerts"]] == ["OwnAlert"]
    assert query.call_count == 4
    query.reset_mock()
    project.namespace = "legacy-shared"
    assert (
        monitoring_service.project_telemetry(project)["metrics_mode"] == "unavailable"
    )
    query.assert_not_called()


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
