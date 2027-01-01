"""Whose account the image addresses in generated files belong to."""

import re
from types import SimpleNamespace

import pytest

from app.api.routes import github
from app.core.config import settings
from app.models.project import Environment, Project
from app.services.described_project_service import build_described_files
from app.services.generate_from_analysis_service import (
    UNKNOWN_OWNER,
    image_repositories,
    name_owner,
)
from app.tests.test_chatbot_foundation import token_for

REPOSITORY = "https://github.com/Octo-Team/shop"
OTHER_NAME = "https://github.com/Octo-Team/web-store"
WORKFLOW = ".github/workflows/ci-cd.yml"
DEPLOYMENT = "k8s/backend-deployment.yaml"


def _project(repo_url: str | None = None) -> Project:
    return Project(
        name="shop",
        description="A Django shop with a pipeline",
        environment=Environment.dev,
        github_repo_url=repo_url,
    )


def _text(project: Project, login: str | None = None) -> str:
    return "\n".join(spec["content"] for spec in build_described_files(project, login))


@pytest.mark.parametrize(
    ("repo_url", "login", "owner"),
    [
        (None, None, UNKNOWN_OWNER),
        ("https://example.com/team/shop", None, UNKNOWN_OWNER),
        (REPOSITORY, None, "octo-team"),
        (REPOSITORY, "Alice", "octo-team"),
        (None, "Alice", "alice"),
    ],
)
def test_files_never_name_the_account_of_the_server(repo_url, login, owner):
    text = _text(_project(repo_url), login)
    assert f"image: ghcr.io/{owner}/shop-backend:latest" in text
    assert settings.GHCR_USERNAME not in text.lower()


def test_an_image_can_be_proposed_for_every_name_in_the_files():
    def owners(project: Project, login: str | None) -> list[str]:
        return [path.split("/")[1] for path in image_repositories(project, login)[::2]]

    assert owners(_project(REPOSITORY), "Alice") == ["octo-team", "alice"]
    assert owners(_project(REPOSITORY), "octo-team") == ["octo-team"]
    assert owners(_project(), "Alice") == ["alice"]
    assert owners(_project(), None) == []


def test_an_unreadable_address_changes_nothing():
    project = _project()
    image = f"image: ghcr.io/{UNKNOWN_OWNER}/shop-backend:latest"
    file = SimpleNamespace(content=image)
    name_owner(project, [file], "https://example.com/team/shop", "Alice")
    assert file.content == image


@pytest.mark.parametrize(
    ("saved_owner", "login"),
    [
        (UNKNOWN_OWNER, None),
        (settings.GHCR_USERNAME, None),
        # Made before anybody knew that the repository belongs to an organization.
        ("alice", "Alice"),
    ],
)
def test_a_push_fills_in_the_owner_of_the_repository(
    client, monkeypatch, saved_owner, login
):
    push = _generated(client, monkeypatch, saved_owner, login)
    pushed = push(REPOSITORY)
    assert "image: ghcr.io/octo-team/shop-backend:latest" in pushed[DEPLOYMENT]
    assert "ghcr.io/octo-team/shop-backend:${{ github.sha }}" in pushed[WORKFLOW]
    assert r"ghcr\.io/octo-team/shop-(backend|frontend)" in pushed[WORKFLOW]
    assert _repositories(pushed) == {f"{REPOSITORY}.git"}
    assert saved_owner not in "".join(pushed.values())


@pytest.mark.parametrize("address", [OTHER_NAME, f"{OTHER_NAME}.git", f"{OTHER_NAME}/"])
def test_a_push_fills_in_the_name_of_the_repository(client, monkeypatch, address):
    push = _generated(client, monkeypatch, "alice", "Alice")
    pushed = push(address)
    assert _repositories(pushed) == {f"{OTHER_NAME}.git"}
    # Images keep the name of the project.
    assert "image: ghcr.io/octo-team/shop-backend:latest" in pushed[DEPLOYMENT]


def test_a_wrong_name_from_an_earlier_push_is_corrected():
    """Earlier, only the owner was filled in."""
    project = _project(OTHER_NAME)
    file = SimpleNamespace(content="repoURL: https://github.com/octo-team/shop.git")
    name_owner(project, [file], OTHER_NAME, None)
    assert file.content == f"repoURL: {OTHER_NAME}.git"


def _repositories(files):
    """Every repository that Argo CD and the guide are told to use."""
    text = files["argocd/application.yaml"] + files["README.md"]
    return set(re.findall(r"https://github\.com/[\w.-]+/[\w.-]+\.git", text))


def _generated(client, monkeypatch, saved_owner, login):
    """A project with files from before its repository was known, and how to push them."""
    headers = token_for(client, "image-owner@example.com")
    created = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "shop",
            "description": "A Django shop with a pipeline",
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    base = f"/api/projects/{created.json()['data']['id']}"
    monkeypatch.setattr(
        "app.services.generate_from_analysis_service.UNKNOWN_OWNER", saved_owner
    )
    client.post(f"{base}/generate", headers=headers)
    monkeypatch.undo()
    pushed = {}

    async def push(repo_url, files, *_args, **_options):
        pushed.update({file.file_path: file.content for file in files})
        return {"status": "configured", "repo_url": repo_url}

    monkeypatch.setattr(github, "get_user_secret", lambda *args: "test")
    monkeypatch.setattr(github, "get_user_config_value", lambda *args: login)
    monkeypatch.setattr(github.github_service, "push_files", push)

    def push_to(address):
        answer = client.post(
            f"{base}/github/push-generated-files",
            headers=headers,
            json={"github_repo_url": address, "branch_name": "main"},
        )
        assert answer.status_code == 200
        return pushed

    return push_to
