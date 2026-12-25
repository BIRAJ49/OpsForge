"""Exercise project isolation and failure paths without a live cluster."""

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.api.routes import logs as logs_routes
from app.services import argocd_service as argo
from app.services import logs_service, namespace_service as ns
from app.tests.test_project_isolation import _enable_limits, _project
from app.tests.test_project_operations import _create_project, _token


@pytest.mark.parametrize("status,expected", [(404, 409), (403, 502)])
def test_namespace_api_failure(monkeypatch, status, expected):
    project = _project()
    core = Mock()
    core.read_namespace.side_effect = ApiException(status=status)
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (core, Mock()))
    with pytest.raises(HTTPException) as error:
        ns.verify_project_namespace(project)
    assert error.value.status_code == expected


def test_namespace_verification_requires_matching_environment_and_active_scope(
    monkeypatch,
):
    project = _project()
    core = Mock()
    manifest = ns.namespace_manifest(project)
    core.read_namespace.return_value = manifest
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (core, Mock()))
    assert ns.verify_project_namespace(project) == project.namespace
    manifest["status"] = {"phase": "Terminating"}
    with pytest.raises(HTTPException, match="terminating"):
        ns.verify_project_namespace(project)
    project.environment = "dev"
    with pytest.raises(HTTPException) as error:
        ns.user_app_namespace(project.environment, project.namespace)
    assert error.value.status_code == 409
    with pytest.raises(HTTPException) as error:
        ns.verify_project_namespace(project)
    assert error.value.status_code == 409
    with pytest.raises(HTTPException) as error:
        ns.namespace_manifest(project)
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "failure,expected", [("missing", 409), ("drift", 409), ("forbidden", 502)]
)
def test_network_policy_must_be_operator_installed(monkeypatch, failure, expected):
    project = _project()
    _enable_limits(monkeypatch)
    core, networking = Mock(), Mock()
    core.read_namespace.return_value = ns.namespace_manifest(project)
    monkeypatch.setattr(ns, "_cluster_apis", lambda: (core, networking))
    if failure == "drift":
        policy = ns.network_policy_manifest(project)
        policy["spec"]["egress"] = []
        networking.read_namespaced_network_policy.return_value = policy
    else:
        networking.read_namespaced_network_policy.side_effect = ApiException(
            status=404 if failure == "missing" else 403
        )
    with pytest.raises(HTTPException) as error:
        ns.ensure_project_namespace(project)
    assert error.value.status_code == expected
    networking.create_namespaced_network_policy.assert_not_called()
    core.create_namespaced_resource_quota.assert_not_called()


def test_resource_create_race_reads_existing_manifest():
    existing = {"metadata": {"name": "scope"}}
    read = Mock(side_effect=[ApiException(status=404), existing])
    create = Mock(side_effect=ApiException(status=409))
    assert ns._read_or_create(read, create, existing) == existing
    assert read.call_count == 2
    create.assert_called_once_with(existing)


@pytest.mark.parametrize("status", [403, 500])
def test_resource_read_error_does_not_attempt_create(status):
    read = Mock(side_effect=ApiException(status=status))
    create = Mock()
    with pytest.raises(ApiException) as error:
        ns._read_or_create(read, create, {})
    assert error.value.status == status
    create.assert_not_called()


def test_app_project_create_race_verifies_winner():
    project = _project()
    desired = argo.isolated_app_project_manifest(project)
    api = Mock()
    api.get_namespaced_custom_object.side_effect = [ApiException(status=404), desired]
    api.create_namespaced_custom_object.side_effect = ApiException(status=409)
    argo._ensure_isolated_app_project(api, project, create=True)
    assert api.get_namespaced_custom_object.call_count == 2


@pytest.mark.parametrize(
    "read_status,create_status,allow_create,expected",
    [
        (404, None, False, 409),
        (403, None, True, 502),
        (404, 500, True, 502),
        (404, 409, True, 502),
    ],
)
def test_app_project_api_failures(read_status, create_status, allow_create, expected):
    project = _project()
    api = Mock()
    api.get_namespaced_custom_object.side_effect = ApiException(status=read_status)
    if create_status is not None:
        api.create_namespaced_custom_object.side_effect = ApiException(
            status=create_status
        )
    with pytest.raises(HTTPException) as error:
        argo._ensure_isolated_app_project(api, project, create=allow_create)
    assert error.value.status_code == expected


def _owned_application(project):
    manifest = argo.application_manifest(project)
    manifest["metadata"]["resourceVersion"] = "7"
    return argo._application_from_crd(manifest)


def test_isolated_registration_and_refresh_require_verified_scope(monkeypatch):
    project = _project()
    api = Mock()
    provision = Mock()
    verify = Mock()
    scope = Mock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "ensure_project_namespace", provision)
    monkeypatch.setattr(argo, "verify_project_namespace", verify)
    monkeypatch.setattr(argo, "_ensure_isolated_app_project", scope)
    assert argo.create_or_update_application(project)["status"] == "created"
    provision.assert_called_once_with(project)
    scope.assert_called_once_with(api, project, create=True)
    application = _owned_application(project)
    monkeypatch.setattr(
        argo, "_get_application_from_kubernetes", lambda name: application
    )
    assert argo.refresh(project)["status"] == "pending"
    verify.assert_called_once_with(project)
    assert (
        api.patch_namespaced_custom_object.call_args.kwargs["body"]["metadata"][
            "resourceVersion"
        ]
        == "7"
    )
    application["resource_version"] = None
    with pytest.raises(HTTPException) as error:
        argo.refresh(project)
    assert error.value.status_code == 409


@pytest.mark.parametrize("patch_status,expected", [(409, 409), (500, 502)])
def test_registration_cannot_overwrite_concurrently_changed_application(
    monkeypatch, patch_status, expected
):
    project = _project()
    application = _owned_application(project)
    api = Mock()
    api.create_namespaced_custom_object.side_effect = ApiException(status=409)
    api.patch_namespaced_custom_object.side_effect = ApiException(status=patch_status)
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "ensure_project_namespace", Mock())
    monkeypatch.setattr(argo, "_ensure_isolated_app_project", Mock())
    monkeypatch.setattr(
        argo, "_get_application_from_kubernetes", lambda name: application
    )
    with pytest.raises(HTTPException) as error:
        argo.create_or_update_application(project)
    assert error.value.status_code == expected
    assert (
        api.patch_namespaced_custom_object.call_args.kwargs["body"]["metadata"][
            "resourceVersion"
        ]
        == "7"
    )


def test_isolated_sync_checks_scope_before_request(monkeypatch):
    project = _project()
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value.post.return_value = httpx.Response(202)
    monkeypatch.setattr(argo.httpx, "AsyncClient", lambda **kwargs: mock_client)
    monkeypatch.setattr(argo, "configured", lambda: True)
    monkeypatch.setattr(
        argo, "status", AsyncMock(return_value=_owned_application(project))
    )
    api = Mock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    verify = Mock()
    scope = Mock()
    monkeypatch.setattr(argo, "verify_project_namespace", verify)
    monkeypatch.setattr(argo, "_ensure_isolated_app_project", scope)
    assert asyncio.run(argo.sync(project))["status"] == "pending"
    verify.assert_called_once_with(project)
    scope.assert_called_once_with(api, project)
    scope.side_effect = HTTPException(409, "scope unavailable")
    mock_client.__aenter__.return_value.post.reset_mock()
    with pytest.raises(HTTPException) as error:
        asyncio.run(argo.sync(project))
    assert error.value.status_code == 409
    mock_client.__aenter__.return_value.post.assert_not_called()


def test_project_logs_never_fall_back_to_demo_data(monkeypatch):
    project = _project()
    monkeypatch.setattr(logs_service.settings, "LOGS_MODE", "mock")
    assert (
        logs_service.logs(namespace=project.namespace, allow_mock=False)["rows"] == []
    )
    assert logs_service.services(namespace=project.namespace, allow_mock=False) == []
    monkeypatch.setattr(logs_service.settings, "LOGS_MODE", "loki")
    monkeypatch.setattr(
        logs_service, "_loki_query", Mock(side_effect=RuntimeError("offline"))
    )
    assert (
        logs_service.logs(namespace=project.namespace, allow_mock=False)["mode"]
        == "unavailable"
    )
    assert logs_service.services(namespace=project.namespace, allow_mock=False) == []


def test_log_routes_scope_ownership_and_empty_project(client, monkeypatch):
    token = _token(client, "logs-scope@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/logs", headers=headers).json()["data"]["rows"] == []
    assert client.get("/api/logs/services", headers=headers).json()["data"] == []
    assert (
        client.get("/api/logs/search?q=error", headers=headers).json()["data"]["rows"]
        == []
    )
    project = _create_project(client, token, "scope")
    other = _create_project(client, _token(client, "logs-other@example.com"), "other")
    verify = Mock(return_value=project["namespace"])
    monkeypatch.setattr(logs_routes, "verify_project_namespace", verify)
    monkeypatch.setattr(logs_service.settings, "LOGS_MODE", "mock")
    assert (
        client.get(
            f"/api/logs?namespace={other['namespace']}", headers=headers
        ).status_code
        == 403
    )
    assert (
        client.get(f"/api/logs?project_id={other['id']}", headers=headers).status_code
        == 404
    )
    for query in (
        "",
        f"?namespace={project['namespace']}",
        f"?project_id={project['id']}",
    ):
        response = client.get("/api/logs" + query, headers=headers)
        assert response.status_code == 200
        assert response.json()["data"]["mode"] == "unavailable"
    assert verify.call_count == 3
