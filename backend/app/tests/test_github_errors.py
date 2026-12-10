def test_repository_creation_requires_github_connection(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    response = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Example",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    project_id = response.json()["data"]["id"]
    for action in ("create-repo", "push-generated-files"):
        response = client.post(
            f"/api/projects/{project_id}/github/{action}", headers=headers
        )
        assert response.status_code == 409
        assert response.json()["error_code"] == "GITHUB_CONNECTION_REQUIRED"


def test_repository_create_checks_upstream_result(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    import pytest
    from fastapi import HTTPException
    from app.services import github_service as github

    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    project = SimpleNamespace(name="example", github_repo_url=None)
    remote.post.return_value = httpx.Response(201)
    result = asyncio.run(github.create_repo(None, project, "test", "example"))
    assert result["status"] == "configured"
    remote.post.return_value = httpx.Response(422, text="internal diagnostic")
    remote.get.return_value = httpx.Response(200)
    assert (
        asyncio.run(github.create_repo(None, project, "test", "example"))["status"]
        == "configured"
    )
    remote.get.return_value = httpx.Response(404)
    with pytest.raises(HTTPException) as err:
        asyncio.run(github.create_repo(None, project, "test", "example"))
    assert err.value.status_code == 502
    assert err.value.detail == "GitHub operation failed"
    assert (
        asyncio.run(github.update_gitops_image(project, "latest", "test"))["status"]
        == "pending"
    )
    remote.post.return_value = httpx.Response(201)
    assert (
        asyncio.run(github.create_gitops_repo("test", "example"))["status"]
        == "configured"
    )


def test_push_stops_on_failed_upstream_operation(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    import pytest
    from fastapi import HTTPException
    from app.services import github_service as github

    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    project = SimpleNamespace(name="example")
    files = [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")]
    replies = [
        httpx.Response(200, json={"object": {"sha": "base"}}),
        httpx.Response(200, json={"tree": {"sha": "tree"}}),
        httpx.Response(201, json={"sha": "blob"}),
        httpx.Response(201, json={"sha": "new-tree"}),
        httpx.Response(201, json={"sha": "new-commit"}),
    ]
    for failing_index in range(5):
        responses = iter(
            [*replies[:failing_index], httpx.Response(500, text="internal diagnostic")]
        )

        async def respond(*args, **kwargs):
            return next(responses)

        remote.get.side_effect = respond
        remote.post.side_effect = respond
        with pytest.raises(HTTPException) as err:
            asyncio.run(github.push_files(None, project, files, "test", "example"))
        assert err.value.detail == "GitHub operation failed"
    responses = iter(replies)
    remote.patch.return_value = httpx.Response(200)
    result = asyncio.run(github.push_files(None, project, files, "test", "example"))
    assert result["files_pushed"] == 1


def test_oauth_unavailable_and_invalid_state(client, admin_token, monkeypatch):
    from app.api.routes import integrations

    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_ID", "")
    headers = {"Authorization": f"Bearer {admin_token}"}
    assert (
        client.post("/api/integrations/github/oauth/start", headers=headers).status_code
        == 503
    )
    assert (
        client.get(
            "/api/integrations/github/oauth/callback",
            params={"code": "example", "state": "invalid"},
        ).status_code
        == 503
    )
    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_ID", "example")
    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_SECRET", "example")
    assert (
        client.post("/api/integrations/github/oauth/start", headers=headers).status_code
        == 200
    )
    assert (
        client.get(
            "/api/integrations/github/oauth/callback",
            params={"code": "example", "state": "invalid"},
        ).status_code
        == 400
    )


def test_integration_configuration_routes(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    for provider in ("github", "ghcr", "argocd", "kubernetes"):
        response = client.post(
            f"/api/integrations/{provider}/connect",
            json={"server": "https://example.invalid"},
            headers=headers,
        )
        assert response.status_code == 200
        assert (
            client.get(
                f"/api/integrations/{provider}/status", headers=headers
            ).status_code
            == 200
        )
    assert (
        client.post(
            "/api/integrations/github/user/connect",
            json={"username": "example"},
            headers=headers,
        ).status_code
        == 200
    )
    assert (
        client.get("/api/integrations/github/status", headers=headers).json()["data"][
            "status"
        ]
        == "configured"
    )
    assert (
        client.delete("/api/integrations/github/user", headers=headers).status_code
        == 200
    )
    assert (
        client.delete("/api/integrations/github/user", headers=headers).status_code
        == 200
    )
