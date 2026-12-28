"""A registered project, its repository, and what Argo CD reports about both."""

from unittest.mock import AsyncMock

import httpx

from app.api.routes import deployments, healing, incidents
from app.core.database import SessionLocal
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
        self.application = {
            "registered": True,
            "single_source": True,
            "target_revision": "main",
            "path": "k8s",
        }
        self.sync_to(self.repository.branches["main"])
        connection = httpx.AsyncClient
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **options: connection(
                transport=httpx.MockTransport(self.repository), **options
            ),
        )
        monkeypatch.setattr(git, "proposal_context", self.status)
        monkeypatch.setattr(
            argocd_service, "status", AsyncMock(side_effect=self.status)
        )
        for routes in (deployments, healing, incidents):
            monkeypatch.setattr(routes, "get_user_secret", lambda *_: self.token)
        monkeypatch.setattr(deployments, "get_user_config_value", lambda *_: OWNER)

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
