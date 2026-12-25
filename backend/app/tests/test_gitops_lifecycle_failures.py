"""Verify lifecycle failures and retry audit behavior at integration boundaries."""

import asyncio
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from fastapi import HTTPException

from app.api.routes import gitops as routes
from app.services import argocd_service as argo
from app.services import gitops_lifecycle_service as lifecycle
from app.tests.test_gitops_lifecycle import (
    HEAD,
    OLD,
    REPO,
    ROOT,
    TREE,
    _application,
    _enabled,
    _entry,
    _project,
)
from app.tests.test_project_operations import _create_project, _token


@pytest.mark.parametrize(
    "response,status",
    [
        (httpx.Response(403), 409),
        (httpx.Response(500), 502),
        (httpx.Response(200, text="invalid json"), 502),
        (httpx.ConnectError("private diagnostic"), 502),
    ],
)
def test_github_transport_failure_returns_safe_error(response, status):
    client = AsyncMock()
    if isinstance(response, Exception):
        client.request.side_effect = response
    else:
        client.request.return_value = response
    with pytest.raises(HTTPException) as error:
        asyncio.run(lifecycle._json(client, "GET", REPO, {}))
    assert error.value.status_code == status
    assert "private diagnostic" not in error.value.detail


def test_github_transport_returns_valid_response():
    client = AsyncMock()
    client.request.return_value = httpx.Response(201, json={"sha": HEAD})
    assert asyncio.run(lifecycle._json(client, "POST", REPO, {}, json={})) == {
        "sha": HEAD
    }
    client.request.assert_awaited_once_with("POST", REPO, headers={}, json={})


@pytest.mark.parametrize("value", [None, "not-a-sha", "f" * 39])
def test_invalid_revision_is_not_used_in_github_requests(value):
    with pytest.raises(HTTPException) as error:
        lifecycle._sha(value)
    assert error.value.status_code == 502


@pytest.mark.parametrize(
    "payload",
    [
        {"truncated": True, "tree": []},
        {"tree": "unexpected"},
        {"tree": [_entry("same", HEAD), _entry("same", OLD)]},
    ],
)
def test_incomplete_or_ambiguous_tree_rejected(monkeypatch, payload):
    monkeypatch.setattr(lifecycle, "_json", AsyncMock(return_value=payload))
    with pytest.raises(HTTPException) as error:
        asyncio.run(lifecycle._tree(None, REPO, {}, ROOT))
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "path,files",
    [
        ("k8s", [_entry("link", HEAD, "commit")]),
        ("k8s", [_entry("namespace.yaml", HEAD)]),
        ("helm", [_entry("values.yaml", HEAD)]),
        (
            "k8s",
            [{"path": "symlink.yaml", "sha": HEAD, "type": "blob", "mode": "120000"}],
        ),
    ],
)
def test_unsupported_deployment_tree_rejected(monkeypatch, path, files):
    monkeypatch.setattr(
        lifecycle, "_tree", AsyncMock(side_effect=[[_entry(path, TREE, "tree")], files])
    )
    with pytest.raises(HTTPException) as error:
        asyncio.run(lifecycle._scope(None, REPO, {}, ROOT, path))
    assert error.value.status_code == 409


def test_repository_requires_connected_github():
    with pytest.raises(HTTPException) as error:
        lifecycle._repository(REPO, None)
    assert error.value.status_code == 409


@pytest.mark.parametrize(
    "url",
    ["git@github.com:example/shop.git", "ssh://git@github.com/EXAMPLE/SHOP"],
)
def test_rollback_detects_shared_repository_with_ssh_url(monkeypatch, url):
    _enabled(monkeypatch)
    monkeypatch.setattr(
        argo,
        "list_applications_from_kubernetes",
        Mock(return_value=[{"app_name": "another", "source_repos": [url]}]),
    )
    project = _project()
    with pytest.raises(HTTPException, match="Repository is shared"):
        asyncio.run(lifecycle.rollback_context(project, OLD))


def test_rollback_ignores_other_repositories_and_self(monkeypatch):
    app = _application()
    _enabled(monkeypatch, app)
    monkeypatch.setattr(
        argo,
        "list_applications_from_kubernetes",
        Mock(
            return_value=[
                {"app_name": app["app_name"], "repo_url": REPO},
                {"app_name": "empty"},
                {
                    "app_name": "external",
                    "repo_url": "https://gitlab.example.com/team/app",
                },
                {
                    "app_name": "different",
                    "repo_url": "https://github.com/example/different",
                },
            ]
        ),
    )
    assert asyncio.run(lifecycle.rollback_context(_project(), OLD)) == app


@pytest.mark.parametrize(
    "status,expected",
    [
        (
            {"conditions": [{"type": "ComparisonError", "message": "private"}]},
            "Git revision or manifest comparison failed",
        ),
        (
            {"conditions": [{"type": "InvalidSpecError"}]},
            "Application specification is invalid",
        ),
        ({"operationState": {"phase": "Failed"}}, "Argo CD synchronization failed"),
        ({"health": {"status": "Degraded"}}, "One or more workloads are degraded"),
        ({}, None),
    ],
)
def test_operation_failure_classifies_without_exposing_diagnostics(status, expected):
    assert argo.operation_failure(status) == expected


def test_retry_records_both_rejections_and_uncertain_remote_results(
    client, monkeypatch
):
    token = _token(client, "retry-audit@example.com")
    project = _create_project(client, token, "retry")
    path = f"/api/projects/{project['id']}/gitops"
    headers = {"Authorization": f"Bearer {token}"}
    retry = AsyncMock(
        side_effect=[
            HTTPException(409, "conflict"),
            HTTPException(502, "offline"),
            {"status": "pending"},
        ]
    )
    monkeypatch.setattr(routes.argocd_service, "retry", retry)
    assert client.post(path + "/retry", headers=headers).status_code == 400
    retry.assert_not_called()
    for status in (409, 502, 200):
        assert (
            client.post(path + "/retry?confirmed=true", headers=headers).status_code
            == status
        )
    operations = client.get(path + "/operations", headers=headers).json()["data"]
    assert [row["status"] for row in operations] == [
        "pending",
        "not_confirmed",
        "rejected",
    ]


def test_retry_success_reconciles_latest_git_state(monkeypatch):
    project = _project()
    client = AsyncMock()
    client.__aenter__.return_value.post.return_value = httpx.Response(202)
    monkeypatch.setattr(argo.httpx, "AsyncClient", lambda **kwargs: client)
    monkeypatch.setattr(argo, "configured", lambda: True)
    monkeypatch.setattr(
        argo,
        "status",
        AsyncMock(
            return_value={
                "registered": True,
                "operation_phase": "Failed",
                "operation_active": False,
            }
        ),
    )
    monkeypatch.setattr(argo, "_custom_api", Mock(return_value=object()))
    proof = Mock()
    monkeypatch.setattr(argo, "verify_project_namespace", proof)
    monkeypatch.setattr(argo, "_ensure_isolated_app_project", Mock())
    assert asyncio.run(argo.retry(project))["status"] == "pending"
    proof.assert_called_once_with(project)
    assert client.__aenter__.return_value.post.await_count == 1
    assert "json" not in client.__aenter__.return_value.post.await_args.kwargs
