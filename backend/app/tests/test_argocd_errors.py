import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock, AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException
from app.services import argocd_service as argo


def project():
    return SimpleNamespace(
        id=1,
        name="example",
        environment="dev",
        namespace="example",
        github_repo_url=None,
        gitops_repo_url=None,
    )


def owned_application(owner_project=None):
    owner_project = owner_project or project()
    return {
        "metadata": {
            "name": argo.app_name(owner_project),
            "namespace": argo.settings.ARGOCD_NAMESPACE,
            "resourceVersion": "7",
            "labels": {"opsforge.io/project-id": str(owner_project.id)},
        },
        "spec": {"destination": {"namespace": owner_project.namespace}},
        "status": {"sync": {"status": "Synced"}, "health": {"status": "Healthy"}},
    }


def test_kubernetes_unavailable(monkeypatch):
    monkeypatch.setattr(argo, "_custom_api", lambda: None)
    monkeypatch.setattr(argo, "configured", lambda: False)
    for operation in [
        lambda: argo._get_application_from_kubernetes("example"),
        argo.list_applications_from_kubernetes,
        lambda: argo.create_or_update_application(project()),
        lambda: asyncio.run(argo.sync(project())),
        lambda: argo.refresh(project()),
    ]:
        with pytest.raises(HTTPException) as err:
            operation()
        assert err.value.status_code == 503


def test_cluster_failures_and_refresh(monkeypatch):
    api = MagicMock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "configured", lambda: False)
    api.get_namespaced_custom_object.side_effect = ApiException(status=404)
    assert argo._get_application_from_kubernetes("example") is None
    assert asyncio.run(argo.status(project()))["sync_status"] == "pending"
    api.get_namespaced_custom_object.side_effect = ApiException(
        status=500, reason="internal diagnostic"
    )
    with pytest.raises(HTTPException) as err:
        argo._get_application_from_kubernetes("example")
    assert err.value.detail == "GitOps operation failed"
    api.create_namespaced_custom_object.side_effect = ApiException(status=500)
    with pytest.raises(HTTPException):
        argo.create_or_update_application(project())
    api.create_namespaced_custom_object.side_effect = ApiException(status=409)
    api.patch_namespaced_custom_object.side_effect = ApiException(status=500)
    with pytest.raises(HTTPException):
        argo.create_or_update_application(project())
    api.get_namespaced_custom_object.side_effect = None
    api.get_namespaced_custom_object.return_value = owned_application()
    with pytest.raises(HTTPException) as err:
        argo.refresh(project())
    assert err.value.status_code == 502
    api.patch_namespaced_custom_object.side_effect = ApiException(status=404)
    with pytest.raises(HTTPException) as err:
        argo.refresh(project())
    assert err.value.status_code == 404
    api.patch_namespaced_custom_object.side_effect = None
    assert argo.create_or_update_application(project())["status"] == "updated"
    assert argo.refresh(project())["status"] == "pending"
    api.list_namespaced_custom_object.side_effect = ApiException(status=500)
    with pytest.raises(HTTPException) as err:
        asyncio.run(argo.list_applications())
    assert err.value.status_code == 502


def test_http_api_fallback_and_sync(monkeypatch):
    monkeypatch.setattr(argo, "configured", lambda: True)
    monkeypatch.setattr(argo, "list_applications_from_kubernetes", lambda: [])
    mock = AsyncMock()
    client = mock.__aenter__.return_value
    monkeypatch.setattr(argo.httpx, "AsyncClient", lambda **kwargs: mock)
    client.get.return_value = httpx.Response(500, text="internal diagnostic")
    assert asyncio.run(argo.list_applications()) == {
        "mode": "kubernetes_crd",
        "items": [],
        "error": "GITOPS_FALLBACK",
    }
    client.get.side_effect = httpx.ConnectError("internal diagnostic")
    assert asyncio.run(argo.list_applications())["error"] == "GITOPS_FALLBACK"
    client.get.side_effect = None
    client.get.return_value = httpx.Response(200, json={"items": []})
    assert asyncio.run(argo.list_applications())["mode"] == "argocd_api"
    client.get.return_value = httpx.Response(200, json=owned_application())
    client.post.return_value = httpx.Response(500, text="internal diagnostic")
    with pytest.raises(HTTPException) as err:
        asyncio.run(argo.sync(project()))
    assert err.value.status_code == 502
    client.post.return_value = httpx.Response(202)
    assert asyncio.run(argo.sync(project()))["status"] == "pending"


def test_configured_refresh_really_updates_owned_application(monkeypatch):
    api = MagicMock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "configured", lambda: True)
    api.get_namespaced_custom_object.return_value = owned_application()
    assert argo.refresh(project())["status"] == "pending"
    body = api.patch_namespaced_custom_object.call_args.kwargs["body"]
    assert body["metadata"]["resourceVersion"] == "7"
    assert body["metadata"]["annotations"]["argocd.argoproj.io/refresh"] == "hard"


def test_name_collision_cannot_be_claimed_or_viewed(monkeypatch):
    api = MagicMock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "configured", lambda: False)
    other_application = owned_application()
    other_application["metadata"]["labels"]["opsforge.io/project-id"] = "999"
    api.get_namespaced_custom_object.return_value = other_application
    api.create_namespaced_custom_object.side_effect = ApiException(status=409)
    for operation in [
        lambda: argo.create_or_update_application(project()),
        lambda: argo.refresh(project()),
        lambda: asyncio.run(argo.status(project())),
        lambda: asyncio.run(argo.history(project())),
    ]:
        with pytest.raises(HTTPException) as err:
            operation()
        assert err.value.status_code == 409
    api.patch_namespaced_custom_object.assert_not_called()


def test_history_is_empty_without_deployments(monkeypatch):
    api = MagicMock()
    monkeypatch.setattr(argo, "_custom_api", lambda: api)
    monkeypatch.setattr(argo, "configured", lambda: False)
    api.get_namespaced_custom_object.return_value = owned_application()
    assert asyncio.run(argo.history(project())) == []


def test_gitops_routes_delegate_to_argocd_service(client, admin_token, monkeypatch):
    from app.api.routes import gitops

    headers = {"Authorization": f"Bearer {admin_token}"}
    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "gitops-route-test",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    ).json()["data"]
    project_id = created["id"]
    assert (
        client.post(
            f"/api/projects/{project_id}/gitops/application", headers=headers
        ).status_code
        == 409
    )
    from app.core.database import SessionLocal
    from app.models.project import Project

    with SessionLocal() as db:
        db.get(Project, project_id).github_repo_url = "https://github.com/example/shop"
        db.commit()

    monkeypatch.setattr(
        gitops.argocd_service,
        "list_applications",
        AsyncMock(return_value={"mode": "kubernetes_crd", "items": []}),
    )
    monkeypatch.setattr(
        gitops.gitops_lifecycle_service,
        "registration_preflight",
        AsyncMock(return_value={"revision": "a" * 40}),
    )
    monkeypatch.setattr(
        gitops.argocd_service,
        "create_or_update_application",
        lambda _project, path="k8s": {"status": "updated", "path": path},
    )
    monkeypatch.setattr(
        gitops.argocd_service,
        "status",
        AsyncMock(return_value={"sync_status": "Synced"}),
    )
    monkeypatch.setattr(
        gitops.argocd_service,
        "sync",
        AsyncMock(return_value={"status": "pending"}),
    )
    monkeypatch.setattr(
        gitops.argocd_service,
        "refresh",
        lambda _project: {"status": "pending"},
    )
    monkeypatch.setattr(
        gitops.argocd_service,
        "history",
        AsyncMock(return_value=[{"revision": "abc"}]),
    )

    assert (
        client.get("/api/gitops/applications", headers=headers).json()["data"]["mode"]
        == "kubernetes_crd"
    )
    assert (
        client.post(
            f"/api/projects/{project_id}/gitops/application", headers=headers
        ).json()["data"]["status"]
        == "updated"
    )
    assert (
        client.get(f"/api/projects/{project_id}/gitops/status", headers=headers).json()[
            "data"
        ]["sync_status"]
        == "Synced"
    )
    assert (
        client.post(f"/api/projects/{project_id}/gitops/sync", headers=headers).json()[
            "data"
        ]["status"]
        == "pending"
    )
    assert (
        client.post(
            f"/api/projects/{project_id}/gitops/refresh", headers=headers
        ).json()["data"]["status"]
        == "pending"
    )
    assert client.get(
        f"/api/projects/{project_id}/gitops/history", headers=headers
    ).json()["data"] == [{"revision": "abc"}]
