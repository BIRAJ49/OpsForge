"""Registering a project with Argo CD, and deleting it while its application still runs."""

import httpx
import pytest
from fastapi import HTTPException

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.gitops_operation import GitOpsOperation
from app.models.project import Project
from app.models.user import User
from app.services import argocd_service
from app.services import gitops_lifecycle_service as git
from app.tests.github_repository import NAME, OWNER, URL
from app.tests.test_admin_accounts import LOGIN, _bearer, member
from app.tests.test_project_operations import _create_project

__all__ = ["member"]
REPOSITORY = f"/repos/{OWNER}/{NAME}"


@pytest.fixture
def owned(client, member):
    """The project of a member, with what it takes to delete it."""
    _, credentials = member
    token = client.post(LOGIN, json=credentials).json()["data"]["access_token"]
    project = _create_project(client, token, "shop")
    with SessionLocal() as db:
        db.get(Project, project["id"]).github_repo_url = URL
        db.commit()
    return project, _bearer(token), {"password": credentials["password"]}


def _registered(project, status):
    with SessionLocal() as db:
        db.add(
            GitOpsOperation(
                project_id=project["id"], kind="registration", status=status
            )
        )
        db.commit()


def _delete(client, owned, whole_account=False):
    project, headers, confirmation = owned
    if whole_account:
        path = "/api/users/me/delete"
        return client.post(path, headers=headers, json=confirmation)
    return client.delete(f"/api/projects/{project['id']}", headers=headers)


def _cluster(monkeypatch, answer):
    """Argo CD's applications, or the reason why they cannot be read."""
    asked = []

    def read(name):
        asked.append(name)
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(argocd_service, "_get_application_from_kubernetes", read)
    return asked


@pytest.mark.parametrize("whole_account", [False, True])
@pytest.mark.parametrize("status", ["created", "updated", "not_confirmed", "requested"])
def test_a_running_application_keeps_its_project(
    client, owned, monkeypatch, status, whole_account
):
    project = owned[0]
    _registered(project, status)
    asked = _cluster(monkeypatch, {"registered": True})

    refused = _delete(client, owned, whole_account)

    assert (refused.status_code, refused.json()["error_code"]) == (
        409,
        "APPLICATION_REGISTERED",
    )
    assert asked == [project["namespace"]]
    with SessionLocal() as db:
        assert db.get(Project, project["id"]) is not None

    # An operator removed the application.
    _cluster(monkeypatch, None)
    assert _delete(client, owned, whole_account).status_code == 200
    with SessionLocal() as db:
        assert db.get(Project, project["id"]) is None
        assert (db.query(User).filter_by(name="Member").count() == 0) is whole_account


@pytest.mark.parametrize("status", [None, "rejected"])
def test_a_project_that_was_never_registered_does_not_need_the_cluster(
    client, owned, monkeypatch, status
):
    if status:
        _registered(owned[0], status)
    asked = _cluster(monkeypatch, HTTPException(503, "GitOps unavailable"))
    monkeypatch.setattr(settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", True)
    assert _delete(client, owned).status_code == 200
    assert asked == []


@pytest.mark.parametrize(("deploys", "answer"), [(True, 503), (False, 200)])
def test_an_unreachable_cluster_only_matters_where_projects_are_deployed(
    client, owned, monkeypatch, deploys, answer
):
    _registered(owned[0], "created")
    _cluster(monkeypatch, HTTPException(503, "GitOps unavailable"))
    monkeypatch.setattr(settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", deploys)
    assert _delete(client, owned).status_code == answer


@pytest.mark.parametrize(
    ("repository", "branch", "code"),
    [
        (200, 404, "GITHUB_DEPLOYMENT_BRANCH_MISSING"),
        # A repository without any commit.
        (200, 409, "GITHUB_DEPLOYMENT_BRANCH_MISSING"),
        (200, 403, "GITHUB_ACCESS_REJECTED"),
        (404, 404, "GITHUB_ACCESS_REJECTED"),
    ],
)
def test_a_missing_branch_is_told_apart_from_missing_access(
    client, owned, monkeypatch, repository, branch, code
):
    answers = {
        REPOSITORY: httpx.Response(repository, json={"private": False}),
        f"{REPOSITORY}/git/ref/heads/main": httpx.Response(branch, json={}),
    }
    transport = httpx.MockTransport(lambda request: answers[request.url.path])
    connection = httpx.AsyncClient
    monkeypatch.setattr(
        git.httpx, "AsyncClient", lambda **_: connection(transport=transport)
    )
    monkeypatch.setattr("app.api.routes.gitops.get_user_secret", lambda *_: "test")
    project, headers, _ = owned

    refused = client.post(
        f"/api/projects/{project['id']}/gitops/application", headers=headers
    )

    assert (refused.status_code, refused.json()["error_code"]) == (409, code)
    named = f"the branch {settings.GITHUB_DEFAULT_BRANCH}" in refused.json()["message"]
    assert named is code.endswith("BRANCH_MISSING")
