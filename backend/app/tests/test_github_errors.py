import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app.core.exceptions import PUBLIC_ERRORS
from app.services import github_service as github
from app.services.github_service import WRITE_ACCESS_MISSING

LATER = (502, "GitHub operation failed")


def test_missing_write_access_has_a_message_of_its_own():
    code, _ = PUBLIC_ERRORS[(409, WRITE_ACCESS_MISSING)]
    assert code == "GITHUB_WRITE_ACCESS_MISSING"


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
    result = asyncio.run(github.create_repo(project, "test", "example"))
    assert result["status"] == "configured"
    remote.post.reset_mock()
    assert asyncio.run(github.create_repo(project, "test", "example")) == result
    remote.post.assert_not_awaited()
    project.github_repo_url = None
    remote.post.return_value = httpx.Response(422, text="internal diagnostic")
    remote.get.return_value = httpx.Response(200)
    assert (
        asyncio.run(github.create_repo(project, "test", "example"))["status"]
        == "configured"
    )
    project.github_repo_url = None
    remote.get.return_value = httpx.Response(404)
    with pytest.raises(HTTPException) as err:
        asyncio.run(github.create_repo(project, "test", "example"))
    assert err.value.status_code == 502
    assert err.value.detail == "GitHub operation failed"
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
    repo_url = "https://github.com/organization/existing"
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
            asyncio.run(github.push_files(repo_url, files, "test", "feature/ops"))
        assert err.value.detail == "GitHub operation failed"
    responses = iter(replies)
    remote.patch.return_value = httpx.Response(200)
    result = asyncio.run(github.push_files(repo_url, files, "test", "feature/ops"))
    assert result["files_pushed"] == 1
    assert result["repo_url"] == repo_url
    assert result["branch"] == "feature/ops"
    assert (
        remote.get.call_args_list[-2]
        .args[0]
        .endswith("/organization/existing/git/ref/heads/feature/ops")
    )
    assert remote.patch.call_args.kwargs["json"]["force"] is False


@pytest.mark.parametrize("step", range(3))
@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (httpx.Response(403), (409, WRITE_ACCESS_MISSING)),
        # GitHub hides from strangers what they may not do.
        (httpx.Response(404), (409, WRITE_ACCESS_MISSING)),
        (httpx.Response(403, headers={"Retry-After": "60"}), LATER),
        (httpx.Response(403, headers={"X-RateLimit-Remaining": "0"}), LATER),
        (httpx.Response(500), LATER),
    ],
)
def test_push_without_write_access_says_so(monkeypatch, step, answer, expected):
    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    remote.get.side_effect = [
        httpx.Response(200, json={"object": {"sha": "base"}}),
        httpx.Response(200, json={"tree": {"sha": "tree"}}),
    ]
    written = [httpx.Response(201, json={"sha": name}) for name in ("blob", "new-tree")]
    remote.post.side_effect = [*written[:step], answer]
    files = [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")]
    push = github.push_files("https://github.com/octo/shop", files, "test", "main")
    with pytest.raises(HTTPException) as error:
        asyncio.run(push)
    status, detail = expected
    assert error.value.status_code == status
    assert error.value.detail == detail


def test_push_uses_existing_repo_default_branch_and_never_force_updates(monkeypatch):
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
    remote.get.side_effect = [
        httpx.Response(200, json={"default_branch": "trunk"}),
        *[
            response
            for _ in range(3)
            for response in (
                httpx.Response(200, json={"object": {"sha": "base"}}),
                httpx.Response(200, json={"tree": {"sha": "tree"}}),
            )
        ],
    ]
    remote.post.return_value = httpx.Response(201, json={"sha": "generated"})
    remote.patch.return_value = httpx.Response(409)
    repo_url = "https://github.com/organization/existing.git/"
    files = [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")]
    with pytest.raises(HTTPException) as err:
        asyncio.run(github.push_files(repo_url, files, "test"))

    assert err.value.status_code == 409
    api_url = "https://api.github.com/repos/organization/existing"
    assert remote.get.call_args_list[0].args[0] == api_url
    assert remote.patch.await_count == 3
    for call in remote.patch.call_args_list:
        assert call.args[0] == f"{api_url}/git/refs/heads/trunk"
        assert call.kwargs["json"]["force"] is False
    for call in remote.post.call_args_list:
        assert call.args[0].startswith(f"{api_url}/git/")


def test_push_creates_new_branch_at_generated_commit(monkeypatch):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    import httpx
    from app.services import github_service as github

    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    remote.get.side_effect = [
        httpx.Response(404),
        httpx.Response(200, json={"object": {"sha": "parent"}}),
        httpx.Response(200, json={"tree": {"sha": "base-tree"}}),
    ]
    remote.post.side_effect = [
        httpx.Response(201, json={"sha": "generated-blob"}),
        httpx.Response(201, json={"sha": "generated-tree"}),
        httpx.Response(201, json={"sha": "generated-commit"}),
        httpx.Response(201),
    ]
    result = asyncio.run(
        github.push_files(
            "https://github.com/organization/existing",
            [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")],
            "test",
            "release/base",
            new_branch_name="opsforge/generated",
        )
    )

    assert result["branch"] == "opsforge/generated"
    assert result["files_pushed"] == 1
    api_url = "https://api.github.com/repos/organization/existing/git"
    assert [call.args[0] for call in remote.get.call_args_list] == [
        f"{api_url}/ref/heads/opsforge/generated",
        f"{api_url}/ref/heads/release/base",
        f"{api_url}/commits/parent",
    ]
    assert remote.post.call_args_list[1].kwargs["json"]["base_tree"] == "base-tree"
    assert remote.post.call_args_list[2].kwargs["json"]["parents"] == ["parent"]
    assert remote.post.call_args.args[0] == f"{api_url}/refs"
    assert remote.post.call_args.kwargs["json"] == {
        "ref": "refs/heads/opsforge/generated",
        "sha": "generated-commit",
    }
    remote.patch.assert_not_awaited()


def test_push_rejects_duplicate_new_branch_without_writing(monkeypatch):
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
    repo_url = "https://github.com/organization/existing"
    files = [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")]

    remote.get.return_value = httpx.Response(200, json={"object": {"sha": "existing"}})
    with pytest.raises(HTTPException, match="GitHub branch already exists") as err:
        asyncio.run(
            github.push_files(repo_url, files, "test", "main", new_branch_name="dev")
        )
    assert err.value.status_code == 409

    remote.get.return_value = httpx.Response(404)
    with pytest.raises(HTTPException, match="GitHub branch not found") as err:
        asyncio.run(github.push_files(repo_url, files, "test", "missing"))
    assert err.value.status_code == 404

    remote.post.assert_not_awaited()
    remote.patch.assert_not_awaited()


def test_lists_only_branch_names_and_next_page(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock

    import httpx
    from app.services import github_service as github

    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    remote.get.return_value = httpx.Response(
        200,
        json=[{"name": "release/base", "commit": {"sha": "upstream"}}],
        headers={
            "Link": '<https://api.github.com/repositories/1/branches?page=3>; rel="next"'
        },
    )
    result = asyncio.run(
        github.list_branches("https://github.com/team/source", "test", 2)
    )
    assert result == {
        "repo_url": "https://github.com/team/source",
        "branches": ["release/base"],
        "next_page": 3,
    }
    assert (
        remote.get.call_args.args[0]
        == "https://api.github.com/repos/team/source/branches"
    )
    assert remote.get.call_args.kwargs["params"] == {"per_page": 100, "page": 2}
    remote.post.assert_not_awaited()
    remote.patch.assert_not_awaited()


def test_push_keeps_files_and_recovers_original_import_repository(
    client, admin_token, monkeypatch
):
    from unittest.mock import AsyncMock

    from app.api.routes import github
    from app.core.database import SessionLocal
    from app.models.project import Project
    from app.models.project_analysis import UploadedProject, UploadStatus, UploadType

    headers = {"Authorization": f"Bearer {admin_token}"}
    project = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "Local name",
            "app_type": "backend",
            "deployment_type": "docker",
            "environment": "dev",
        },
    ).json()["data"]
    base = f"/api/projects/{project['id']}"
    monkeypatch.setattr(github, "get_user_secret", lambda *args: "test")
    push = AsyncMock()
    monkeypatch.setattr(github.github_service, "push_files", push)

    endpoint = f"{base}/github/push-generated-files"
    target = f"{base}/github/push-target"
    branches = f"{base}/github/branches"
    assert client.get(target, headers=headers).json()["data"] == {
        "github_repo_url": None,
        "branch_name": None,
        "project_name": project["name"],
        "environment": "dev",
        "file_count": 0,
        "can_deploy": False,
    }
    assert (
        client.post(endpoint, headers=headers).json()["error_code"]
        == "GITHUB_NO_GENERATED_FILES"
    )
    generation = client.post(
        f"{base}/generate", headers=headers, json={"selected_file_paths": ["README.md"]}
    )
    assert generation.status_code == 200
    files = generation.json()["data"]
    assert (
        client.post(endpoint, headers=headers).json()["error_code"]
        == "GITHUB_REPO_REQUIRED"
    )
    invalid = client.post(
        endpoint,
        headers=headers,
        json={"github_repo_url": "https://example.com/team/source"},
    )
    assert invalid.json()["error_code"] == "GITHUB_REPO_INVALID"
    push.assert_not_awaited()

    existing_repo = "https://github.com/team/original"
    push.return_value = {
        "status": "configured",
        "repo_url": existing_repo,
        "branch": "trunk",
        "files_pushed": 1,
    }
    assert (
        client.post(
            endpoint,
            headers=headers,
            json={"github_repo_url": existing_repo, "branch_name": "trunk"},
        ).status_code
        == 200
    )
    assert push.call_args.args[0] == existing_repo
    assert push.call_args.args[3] == "trunk"
    assert (
        client.get(base, headers=headers).json()["data"]["github_repo_url"]
        == existing_repo
    )

    # A prior publish could replace the project's link while retaining its import record.
    source_url = "https://github.com/team/source"
    with SessionLocal() as db:
        saved = db.get(Project, project["id"])
        saved.github_repo_url = "https://github.com/user/generated-repo"
        db.add(
            UploadedProject(
                project_id=saved.id,
                owner_id=saved.owner_id,
                upload_type=UploadType.github,
                github_repo_url=source_url,
                branch_name="delivery/dev",
                status=UploadStatus.analyzed,
            )
        )
        db.commit()
    assert client.get(target, headers=headers).json()["data"] == {
        "github_repo_url": source_url,
        "branch_name": "delivery/dev",
        "project_name": project["name"],
        "environment": "dev",
        "file_count": len(files),
        "can_deploy": False,
    }
    list_branches = AsyncMock(
        return_value={
            "repo_url": source_url,
            "branches": ["delivery/dev"],
            "next_page": None,
        }
    )
    monkeypatch.setattr(github.github_service, "list_branches", list_branches)
    assert client.get(branches, headers=headers, params={"page": 2}).json()["data"][
        "branches"
    ] == ["delivery/dev"]
    list_branches.assert_awaited_once_with(source_url, "test", 2)
    assert (
        client.get(
            branches, headers=headers, params={"github_repo_url": existing_repo}
        ).json()["error_code"]
        == "GITHUB_REPO_MISMATCH"
    )
    assert list_branches.await_count == 1
    overwrite = client.post(
        endpoint,
        headers=headers,
        json={"github_repo_url": "https://github.com/user/generated-repo"},
    )
    assert overwrite.json()["error_code"] == "GITHUB_REPO_MISMATCH"
    push.return_value = {
        "status": "configured",
        "repo_url": source_url,
        "branch": "delivery/dev",
        "files_pushed": 1,
    }
    push.reset_mock()
    for payload in (None, {"branch_name": " "}, {"new_branch_name": "opsforge/update"}):
        response = client.post(endpoint, headers=headers, json=payload)
        assert response.status_code == 400
        assert response.json()["error_code"] == "GITHUB_BRANCH_REQUIRED"
    push.assert_not_awaited()
    assert (
        client.post(
            endpoint, headers=headers, json={"branch_name": "develop"}
        ).status_code
        == 200
    )
    assert push.call_args.args[0] == source_url
    assert push.call_args.args[3] == "develop"
    assert push.call_args.kwargs["new_branch_name"] is None
    assert (
        client.post(
            endpoint,
            headers=headers,
            json={"branch_name": "delivery/dev", "new_branch_name": "opsforge/update"},
        ).status_code
        == 200
    )
    assert push.call_args.args[3] == "delivery/dev"
    assert push.call_args.kwargs["new_branch_name"] == "opsforge/update"
    assert (
        client.get(target, headers=headers).json()["data"]["branch_name"]
        == "delivery/dev"
    )
    assert (
        client.get(base, headers=headers).json()["data"]["github_repo_url"]
        == source_url
    )
    assert (
        client.get(f"{base}/generated-files", headers=headers).json()["data"] == files
    )
    assert len(client.get("/api/projects", headers=headers).json()["data"]) == 1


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
    refused = client.get(
        "/api/integrations/github/oauth/callback",
        params={"code": "example", "state": "invalid"},
        follow_redirects=False,
    )
    assert refused.headers["location"].endswith("/app/connect-github?github=failed")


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
