"""Follow image, scale and rollback changes from pull request to verified rollout."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.routes import deployments as routes
from app.api.routes import gitops as gitops_routes
from app.core.database import SessionLocal
from app.models.deployment import Deployment
from app.models.project import Project
from app.services import argocd_service
from app.services import gitops_lifecycle_service as git
from app.tests.github_repository import OWNER, URL, GitHubRepository
from app.tests.test_gitops_proposals import FILES
from app.tests.test_project_operations import _create_project, _token

SCALE = {"confirmed": True, "workload": "shop-backend", "replicas": 5}


class Workspace:
    """One registered project, its repository, and what Argo CD reports for it."""

    def __init__(self, client, monkeypatch):
        self.client = client
        self.repository = GitHubRepository(FILES)
        self.token = "token"
        self.headers = {
            "Authorization": f"Bearer {_token(client, 'tracking@example.com')}"
        }
        self.project = _create_project(
            client, self.headers["Authorization"].removeprefix("Bearer "), "shop"
        )["id"]
        self.link(URL)
        self.application = {"registered": True, "single_source": True}
        self.sync_to(self.repository.branches["main"])
        connection = httpx.AsyncClient
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **options: connection(
                transport=httpx.MockTransport(self.repository), **options
            ),
        )
        source = {"target_revision": "main", "path": "k8s"}
        monkeypatch.setattr(git, "proposal_context", AsyncMock(return_value=source))
        monkeypatch.setattr(
            argocd_service, "status", AsyncMock(side_effect=self.status)
        )
        monkeypatch.setattr(routes, "get_user_secret", lambda *_: self.token)
        monkeypatch.setattr(routes, "get_user_config_value", lambda *_: OWNER)

    def link(self, url):
        with SessionLocal() as db:
            db.get(Project, self.project).github_repo_url = url
            db.commit()

    async def status(self, _):
        return self.application

    def sync_to(self, revision, health="Healthy"):
        self.application.update(
            current_revision=revision,
            last_synced_revision=revision,
            sync_status="Synced",
            health_status=health,
        )

    def deploy(self, payload):
        return self.client.post(
            f"/api/projects/{self.project}/deploy", headers=self.headers, json=payload
        )

    def propose(self, payload=None):
        response = self.deploy(payload or SCALE)
        assert response.status_code == 201, response.text
        return response.json()["data"]

    def refresh(self, deployment, status=200):
        response = self.client.post(
            f"/api/deployments/{deployment['id']}/refresh", headers=self.headers
        )
        assert response.status_code == status, response.text
        return response.json()["data"] if status == 200 else response.json()


@pytest.fixture
def workspace(client, monkeypatch):
    return Workspace(client, monkeypatch)


def test_scale_is_followed_from_pull_request_to_healthy_rollout(workspace):
    row = workspace.propose()
    assert row["status"] == "pull_request_created"
    assert row["change_summary"] == "scale shop-backend to 5"
    assert row["pull_request_url"] == f"{URL}/pull/1"
    assert (row["replicas"], row["image_tag"]) == (5, "Git-managed")
    assert row["git_revision"] is row["deployed_at"] is None
    operations = workspace.client.get(
        f"/api/projects/{workspace.project}/gitops/operations",
        headers=workspace.headers,
    ).json()["data"]
    assert operations[0]["kind"] == "scale proposal"
    assert operations[0]["pull_request_url"] == row["pull_request_url"]

    assert workspace.refresh(row)["status"] == "pull_request_created"
    merged = workspace.repository.merge(1)
    waiting = workspace.refresh(row)
    assert (waiting["status"], waiting["git_revision"]) == ("awaiting_sync", merged)
    workspace.sync_to(merged, health="Progressing")
    assert workspace.refresh(row)["status"] == "progressing"
    workspace.sync_to(merged)
    verified = workspace.refresh(row)
    assert verified["status"] == "healthy"
    assert verified["deployed_at"]
    workspace.sync_to(workspace.repository.push({"README.md": "later"}))
    assert workspace.refresh(row)["status"] == "healthy"


def test_image_tag_is_proposed_and_can_be_closed(workspace):
    row = workspace.propose({"confirmed": True, "image_tag": "v2"})
    assert (row["image_tag"], row["change_summary"]) == ("v2", "deploy image tag v2")
    branch = workspace.repository.pulls[1]["head"]
    backend = workspace.repository.files(branch)["k8s/backend-deployment.yaml"]
    assert "ghcr.io/example/shop-backend:v2" in backend
    workspace.repository.pulls[1]["state"] = "closed"
    assert workspace.refresh(row)["status"] == "closed"
    workspace.repository.requests.clear()
    assert workspace.refresh(row)["status"] == "closed"
    assert not workspace.repository.requests


def test_later_and_unrelated_commits_are_told_apart(workspace):
    first, second = workspace.propose(), workspace.propose()
    workspace.repository.merge(1)
    workspace.sync_to(workspace.repository.push({"README.md": "later"}))
    assert workspace.refresh(first)["status"] == "superseded"
    workspace.repository.merge(2)
    workspace.sync_to(workspace.repository.commit({"k8s/a.yaml": "{}"}, []))
    assert workspace.refresh(second)["status"] == "not_confirmed"


def test_follow_up_needs_the_same_repository_and_a_github_connection(workspace):
    row = workspace.propose()
    workspace.token = None
    refused = workspace.refresh(row, status=409)
    assert refused["error_code"] == "GITHUB_CONNECTION_REQUIRED"
    workspace.token = "token"
    workspace.link("https://github.com/example/other")
    refused = workspace.refresh(row, status=409)
    assert refused["error_code"] == "GITHUB_REPO_CHANGED"
    workspace.link(URL)
    merged = workspace.repository.merge(1)
    workspace.refresh(row)
    workspace.token = None
    assert workspace.refresh(row)["status"] == "not_confirmed"
    workspace.sync_to(merged)
    assert workspace.refresh(row)["status"] == "healthy"


@pytest.mark.parametrize(
    "payload",
    [
        {**SCALE, "image_tag": "v2"},
        {"confirmed": True, "replicas": 3},
        {"confirmed": True, "workload": "shop-backend"},
        {**SCALE, "workload": "Shop Backend"},
        {**SCALE, "replicas": 51},
    ],
)
def test_unclear_changes_are_rejected_before_github(workspace, payload):
    assert workspace.deploy(payload).status_code == 422
    assert not workspace.repository.requests


def test_refused_and_unconfirmed_changes_leave_no_deployment(workspace, monkeypatch):
    refused = workspace.deploy({**SCALE, "workload": "unknown"})
    assert refused.status_code == 409
    assert refused.json()["error_code"] == "WORKLOAD_NOT_IN_GIT"
    monkeypatch.setattr(
        git, "proposal_context", AsyncMock(side_effect=HTTPException(502, "private"))
    )
    offline = workspace.deploy(SCALE)
    assert offline.status_code == 502
    assert "private" not in offline.text
    operations = workspace.client.get(
        f"/api/projects/{workspace.project}/gitops/operations",
        headers=workspace.headers,
    ).json()["data"]
    assert [row["status"] for row in operations] == ["not_confirmed", "rejected"]
    with SessionLocal() as db:
        assert db.scalar(select(Deployment)) is None


def test_changes_and_follow_up_stay_with_the_owner(workspace):
    row = workspace.propose()
    outsider = {
        "Authorization": f"Bearer {_token(workspace.client, 'outsider@example.com')}"
    }
    for path, payload in (
        (f"/api/projects/{workspace.project}/deploy", SCALE),
        (f"/api/deployments/{row['id']}/refresh", None),
    ):
        response = workspace.client.post(path, headers=outsider, json=payload)
        assert response.status_code == 404
    assert len(workspace.repository.pulls) == 1


def test_rollback_pull_request_becomes_a_followed_deployment(workspace, monkeypatch):
    proposal = {
        "status": "pull_request_created",
        "summary": "restore k8s/ from aaaaaaaaaaaa",
        "commit": "b" * 40,
        "pull_request_url": f"{URL}/pull/9",
    }
    monkeypatch.setattr(
        gitops_routes.gitops_lifecycle_service,
        "rollback",
        AsyncMock(return_value=proposal),
    )
    response = workspace.client.post(
        f"/api/projects/{workspace.project}/gitops/rollback",
        headers=workspace.headers,
        json={
            "revision": "a" * 40,
            "expected_head": "c" * 40,
            "expected_path": "k8s",
            "expected_repo": URL,
            "expected_branch": "main",
            "confirmed": True,
        },
    )
    assert response.status_code == 200
    rows = workspace.client.get(
        f"/api/projects/{workspace.project}/deployments", headers=workspace.headers
    ).json()["data"]
    assert [(row["change_summary"], row["status"]) for row in rows] == [
        ("restore k8s/ from aaaaaaaaaaaa", "pull_request_created")
    ]


@pytest.mark.asyncio
async def test_records_without_an_upstream_request_are_left_alone(monkeypatch):
    status = AsyncMock()
    monkeypatch.setattr(argocd_service, "status", status)
    legacy = SimpleNamespace(
        status="requested", pull_request_url=None, git_revision=None
    )
    await routes.deployment_service.refresh(None, legacy, "token")
    assert legacy.status == "requested"
    status.assert_not_awaited()
