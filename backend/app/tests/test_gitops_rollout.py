import asyncio
import base64
from unittest.mock import AsyncMock

import httpx
import pytest
import yaml
from fastapi import HTTPException

from app.models.project import Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services import github_service as github
from app.services.generate_from_analysis_service import (
    app_slug,
    build_analysis_files,
    image_repositories,
)

REPO = "https://github.com/organization/shop"


def _files(name: str = "shop") -> dict[str, str]:
    project = Project(name=name, environment=Environment.dev, github_repo_url=REPO)
    analysis = ProjectAnalysis(
        detected_stack=["FastAPI"],
        backend_path=".",
        security_warnings=[],
        analysis_json={"project_profile": {"backend": {"enabled": True, "root": "."}}},
    )
    return {
        spec["file_path"]: spec["content"]
        for spec in build_analysis_files(project, analysis, {}, "Organization")
    }


def test_project_names_become_dns_labels():
    assert app_slug("My Shop_API!") == "my-shop-api"
    assert app_slug("---") == "app"
    assert len(app_slug("x" * 90)) == 40
    files = _files("My Shop")
    deployment = yaml.safe_load(files["k8s/backend-deployment.yaml"])
    assert deployment["metadata"]["name"] == "my-shop-backend"
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "ghcr.io/organization/my-shop-backend:latest"


def test_workflow_commits_the_built_image_tag_for_argo_cd():
    workflow = yaml.safe_load(_files()[".github/workflows/ci-cd.yml"])
    deploy = workflow["jobs"]["deploy"]
    assert deploy["needs"] == "build"
    assert deploy["permissions"] == {"contents": "write"}
    assert "github.event.repository.default_branch" in deploy["if"]
    assert "github.event_name == 'push'" in deploy["if"]
    assert (
        deploy["env"]["DEPLOY_BRANCH"]
        == "${{ github.event.repository.default_branch }}"
    )
    assert deploy["steps"][0]["with"]["ref"] == "${{ env.DEPLOY_BRANCH }}"
    assert workflow["name"] == "shop delivery"
    assert workflow["jobs"]["build"]["if"] == (
        "github.event_name == 'pull_request' || github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
    )
    assert workflow[True] == {
        "push": {"branches": ["**"]},
        "pull_request": None,
        "workflow_dispatch": None,
    }
    assert "refs/heads/main" not in str(workflow)
    script = "\n".join(step.get("run", "") for step in deploy["steps"])
    assert "ghcr\\.io/organization/shop-(backend|frontend)" in script
    assert "k8s/*.yaml helm/values.yaml" in script
    assert "[skip ci]" in script
    assert 'git push origin "HEAD:refs/heads/$DEPLOY_BRANCH"' in script
    assert 'git pull --rebase origin "$DEPLOY_BRANCH"' in script
    # The rest of the workflow stays read-only.
    assert workflow["permissions"] == {"contents": "read"}


def test_image_repositories_match_the_generated_manifests():
    project = Project(name="My Shop", environment=Environment.dev)
    assert image_repositories(project, "Organization") == [
        "ghcr.io/organization/my-shop-backend",
        "ghcr.io/organization/my-shop-frontend",
    ]


def _blob(text: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "content": base64.b64encode(text.encode()).decode(),
            "encoding": "base64",
        },
    )


def _remote(monkeypatch, files: dict[str, str]):
    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    tree = [{"path": "README.md", "type": "blob", "sha": "readme"}] + [
        {"path": path, "type": "blob", "sha": path} for path in files
    ]
    reads = {
        "/git/ref/heads/main": httpx.Response(200, json={"object": {"sha": "parent"}}),
        "/git/commits/parent": httpx.Response(200, json={"tree": {"sha": "tree"}}),
        "/git/trees/tree": httpx.Response(200, json={"tree": tree}),
        **{f"/git/blobs/{path}": _blob(content) for path, content in files.items()},
    }

    async def get(url, **kwargs):
        return next(
            response for suffix, response in reads.items() if url.endswith(suffix)
        )

    remote.get.side_effect = get
    return remote


def test_update_gitops_image_commits_only_this_projects_images(monkeypatch):
    deployment = (
        "image: ghcr.io/organization/shop-backend:latest\n"
        "image: postgres:16-alpine\n"
        "image: ghcr.io/organization/shop-backend-tools:1.0\n"
    )
    remote = _remote(
        monkeypatch,
        {
            "k8s/backend-deployment.yaml": deployment,
            "helm/values.yaml": "image: ghcr.io/organization/shop-backend:latest\n",
            "helm/templates/backend-deployment.yaml": "image: {{ .Values.image }}\n",
        },
    )
    blobs = []

    async def post(url, json, **kwargs):
        if url.endswith("/git/blobs"):
            blobs.append(json["content"])
            return httpx.Response(201, json={"sha": f"blob-{len(blobs)}"})
        if url.endswith("/git/trees"):
            return httpx.Response(201, json={"sha": "new-tree"})
        assert json["message"] == "OpsForge: deploy image tag abc123"
        return httpx.Response(201, json={"sha": "new-commit"})

    remote.post.side_effect = post
    remote.patch.return_value = httpx.Response(200, json={})

    result = asyncio.run(
        github.update_gitops_image(
            REPO, ["ghcr.io/organization/shop-backend"], "abc123", "token"
        )
    )

    assert result["status"] == "updated"
    assert result["files"] == ["k8s/backend-deployment.yaml", "helm/values.yaml"]
    assert blobs[0] == deployment.replace("shop-backend:latest", "shop-backend:abc123")
    assert "postgres:16-alpine" in blobs[0]
    assert "shop-backend-tools:1.0" in blobs[0]
    assert remote.patch.await_args.kwargs["json"] == {
        "sha": "new-commit",
        "force": False,
    }


def test_update_gitops_image_skips_commit_when_tag_is_current(monkeypatch):
    remote = _remote(
        monkeypatch,
        {
            "k8s/backend-deployment.yaml": "image: ghcr.io/organization/shop-backend:abc123\n"
        },
    )
    result = asyncio.run(
        github.update_gitops_image(
            REPO, ["ghcr.io/organization/shop-backend"], "abc123", "token"
        )
    )
    assert result["status"] == "unchanged"
    remote.post.assert_not_awaited()
    remote.patch.assert_not_awaited()


@pytest.mark.parametrize(
    "files,tag,status,detail",
    [
        ({}, "abc123", 404, github.GITOPS_MANIFESTS_NOT_FOUND),
        ({"k8s/a.yaml": "image: x\n"}, "../evil", 400, github.IMAGE_TAG_INVALID),
        ({"k8s/a.yaml": "image: x\n"}, "-rc1", 400, github.IMAGE_TAG_INVALID),
    ],
)
def test_update_gitops_image_rejects_bad_requests(
    monkeypatch, files, tag, status, detail
):
    _remote(monkeypatch, files)
    with pytest.raises(HTTPException) as error:
        asyncio.run(
            github.update_gitops_image(
                REPO, ["ghcr.io/organization/shop-backend"], tag, "token"
            )
        )
    assert (error.value.status_code, error.value.detail) == (status, detail)


def test_image_tag_pattern_accepts_commit_shas_and_versions():
    for tag in ("3f9c2a1", "v1.2.3", "release_2026.12", "a" * 128):
        assert github.IMAGE_TAG_PATTERN.fullmatch(tag)
    assert not github.IMAGE_TAG_PATTERN.fullmatch("a" * 129)


def test_gitops_image_route_commits_and_reports_errors(
    client, admin_token, monkeypatch
):
    from app.api.routes import github as routes
    from app.core.database import SessionLocal
    from app.models.project import Project as ProjectModel

    headers = {"Authorization": f"Bearer {admin_token}"}
    project = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "My Shop",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    ).json()["data"]
    endpoint = f"/api/projects/{project['id']}/github/update-gitops-image"

    response = client.post(endpoint, headers=headers, params={"image_tag": "abc123"})
    assert response.json()["error_code"] == "GITHUB_CONNECTION_REQUIRED"

    monkeypatch.setattr(routes, "get_user_secret", lambda *args: "token")
    monkeypatch.setattr(routes, "get_user_config_value", lambda *args: "Organization")
    response = client.post(endpoint, headers=headers, params={"image_tag": "abc123"})
    assert response.json()["error_code"] == "GITHUB_REPO_REQUIRED"

    with SessionLocal() as db:
        db.get(ProjectModel, project["id"]).github_repo_url = REPO
        db.commit()
    response = client.post(endpoint, headers=headers, params={"image_tag": "../x"})
    assert response.status_code == 400
    assert response.json()["error_code"] == "IMAGE_TAG_INVALID"

    update = AsyncMock(return_value={"status": "updated", "branch": "main"})
    monkeypatch.setattr(routes.github_service, "update_gitops_image", update)
    response = client.post(endpoint, headers=headers, params={"image_tag": "abc123"})
    assert response.status_code == 200
    assert response.json()["data"]["status"] == "updated"
    repo_url, repositories, tag, token = update.await_args.args
    assert (repo_url, tag, token) == (REPO, "abc123", "token")
    assert repositories[0] == "ghcr.io/organization/my-shop-backend"
