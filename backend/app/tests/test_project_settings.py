"""Project settings that can be changed after a project was created."""

import pytest

from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.tests.test_project_operations import _create_project, _token

SETTINGS = {
    "description": "Web shop",
    "deployment_type": "helm",
    "monitoring_enabled": False,
    "security_scan_enabled": False,
}


@pytest.fixture
def owner(client):
    return {"Authorization": f"Bearer {_token(client, 'owner@example.com')}"}


@pytest.fixture
def project(client, owner):
    token = owner["Authorization"].removeprefix("Bearer ")
    return _create_project(client, token, "shop")


def test_owner_changes_settings_without_touching_the_rest(client, owner, project):
    path = f"/api/projects/{project['id']}"
    changed = client.patch(path, headers=owner, json=SETTINGS).json()["data"]
    assert {key: changed[key] for key in SETTINGS} == SETTINGS
    for key in ("name", "environment", "namespace", "registry_image"):
        assert changed[key] == project[key]
    assert client.get(path, headers=owner).json()["data"] == changed
    with SessionLocal() as db:
        entry = db.query(AuditLog).filter_by(action="Project update").one()
        assert entry.resource_id == str(project["id"])


def test_another_user_cannot_change_settings(client, owner, project):
    stranger = {"Authorization": f"Bearer {_token(client, 'stranger@example.com')}"}
    path = f"/api/projects/{project['id']}"
    assert client.patch(path, headers=stranger, json=SETTINGS).status_code == 404
    assert client.get(path, headers=owner).json()["data"] == project


def test_environment_of_an_isolated_project_stays_fixed(client, owner, project):
    path = f"/api/projects/{project['id']}"
    response = client.patch(path, headers=owner, json={"environment": "prod"})
    assert response.status_code == 409
    assert client.get(path, headers=owner).json()["data"] == project
