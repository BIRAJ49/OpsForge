"""The pages only offer a deployment where the server can do one."""

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.gitops_operation import GitOpsOperation
from app.tests.test_project_operations import _create_project, _token


@pytest.fixture
def owner(client):
    return _token(client, "owner@example.com")


def _register(project_id, status="synced"):
    with SessionLocal() as db:
        operation = GitOpsOperation(
            project_id=project_id, kind="registration", status=status
        )
        db.add(operation)
        db.commit()


def _get(client, token, path):
    headers = {"Authorization": f"Bearer {token}"}
    return client.get(f"/api{path}", headers=headers).json()["data"]


def _answers(client, token, project_id):
    """What the pages are told: about the only project, and for the menu."""
    [project] = _get(client, token, "/projects")
    target = _get(client, token, f"/projects/{project_id}/github/push-target")
    dashboard = _get(client, token, "/users/dashboard")
    account = _get(client, token, "/users/me")
    return [answer["can_deploy"] for answer in (project, target, dashboard, account)]


def test_nothing_can_be_deployed_while_it_is_switched_off(client, owner):
    project_id = _create_project(client, owner, "shop")["id"]

    assert _answers(client, owner, project_id) == [False] * 4


def test_every_project_can_be_deployed_once_it_is_switched_on(
    client, owner, monkeypatch
):
    monkeypatch.setattr(settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", True)
    project_id = _create_project(client, owner, "shop")["id"]

    assert _answers(client, owner, project_id) == [True] * 4


@pytest.mark.parametrize(
    "status, expected",
    [
        ("synced", True),
        ("rejected", False),
        ("not_confirmed", False),
        ("requested", False),
    ],
)
def test_a_project_from_before_can_still_be_deployed(client, owner, status, expected):
    project_id = _create_project(client, owner, "shop")["id"]
    _register(project_id, status)

    assert _answers(client, owner, project_id) == [expected] * 4


def test_each_project_is_answered_on_its_own(client, owner):
    _create_project(client, owner, "blog")
    _register(_create_project(client, owner, "shop")["id"])

    projects = _get(client, owner, "/projects")

    assert {project["name"]: project["can_deploy"] for project in projects} == {
        "blog": False,
        "shop": True,
    }


def test_the_projects_of_others_do_not_count(client, owner):
    _register(_create_project(client, owner, "shop")["id"])
    other = _token(client, "other@example.com")

    assert _get(client, other, "/users/me")["can_deploy"] is False


@pytest.mark.parametrize("registered", [True, False])
def test_every_answer_about_the_account_says_it(client, owner, registered):
    if registered:
        _register(_create_project(client, owner, "shop")["id"])

    account = _get(client, owner, "/auth/me")
    settings_page = _get(client, owner, "/users/me/settings")

    assert account["can_deploy"] is registered
    assert settings_page["profile"]["can_deploy"] is registered


@pytest.mark.parametrize("switched_on", [True, False])
def test_the_dashboard_of_a_new_account(client, owner, monkeypatch, switched_on):
    monkeypatch.setattr(settings, "PROJECT_NAMESPACE_PROVISIONING_ENABLED", switched_on)

    assert _get(client, owner, "/users/dashboard")["can_deploy"] is switched_on
