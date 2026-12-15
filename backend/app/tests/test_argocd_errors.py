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


def test_kubernetes_unavailable(monkeypatch):
    monkeypatch.setattr(argo, "_custom_api", lambda: None)
    monkeypatch.setattr(argo, "configured", lambda: False)
    for operation in [
        lambda: argo._get_application_from_kubernetes("example"),
        argo.list_applications_from_kubernetes,
        lambda: argo.create_or_update_application(project()),
        lambda: asyncio.run(argo.sync(project())),
        lambda: asyncio.run(argo.refresh(project())),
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
    with pytest.raises(HTTPException) as err:
        asyncio.run(argo.refresh(project()))
    assert err.value.status_code == 502
    api.patch_namespaced_custom_object.side_effect = ApiException(status=404)
    with pytest.raises(HTTPException) as err:
        asyncio.run(argo.refresh(project()))
    assert err.value.status_code == 404
    api.patch_namespaced_custom_object.side_effect = None
    assert argo.create_or_update_application(project())["status"] == "updated"
    assert asyncio.run(argo.refresh(project()))["status"] == "pending"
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
    client.post.return_value = httpx.Response(500, text="internal diagnostic")
    with pytest.raises(HTTPException) as err:
        asyncio.run(argo.sync(project()))
    assert err.value.status_code == 502
    client.post.return_value = httpx.Response(202)
    assert asyncio.run(argo.sync(project()))["status"] == "pending"
