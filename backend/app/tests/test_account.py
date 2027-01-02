"""Changing the own password and deleting the own account."""

import jwt
import pytest
from sqlalchemy import event, select

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.security import create_access_token, decode_token, password_mark
from app.models.audit_log import AuditLog
from app.models.deployment import Deployment
from app.models.healing_action import HealingAction
from app.models.integration import Integration
from app.models.project import Project
from app.models.user import User
from app.tests.test_admin_accounts import EMAIL, LOGIN, REFRESH, _bearer, member
from app.tests.test_chatbot_foundation import make_file, make_project, token_for

__all__ = ["member"]
CHANGE = "/api/users/me/password"
DELETE = "/api/users/me/delete"
NEW = "-".join(["another", "example", "login"])


@pytest.fixture
def foreign_keys():
    """SQLite only checks references when it is told to; PostgreSQL always does."""

    if engine.dialect.name != "sqlite":
        yield
        return

    def turn_on(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    engine.dispose()
    event.listen(engine, "connect", turn_on)
    yield
    event.remove(engine, "connect", turn_on)
    engine.dispose()


def _login(client, credentials):
    return client.post(LOGIN, json=credentials).json()["data"]


def _refresh(client, tokens):
    payload = {"refresh_token": tokens["refresh_token"]}
    return client.post(REFRESH, json=payload).status_code


def _reads(client, tokens):
    """The answer to a page that needs a login, without renewing it."""
    headers = _bearer(tokens["access_token"])
    return client.get("/api/users/me", headers=headers).status_code


def test_new_password_ends_other_logins(client, member):
    _, credentials = member
    other, here = _login(client, credentials), _login(client, credentials)
    response = client.post(
        CHANGE,
        json={"current_password": credentials["password"], "new_password": NEW},
        headers=_bearer(here["access_token"]),
    )
    assert response.status_code == 200
    changed = response.json()["data"]
    assert changed["user"]["email"] == EMAIL

    logins = (other, here, changed)
    assert [_reads(client, tokens) for tokens in logins] == [401, 401, 200]
    assert [_refresh(client, tokens) for tokens in logins] == [401, 401, 200]
    assert client.post(LOGIN, json=credentials).status_code == 401
    assert _login(client, {"email": EMAIL, "password": NEW})


def test_a_login_only_counts_for_the_password_it_was_made_with(client, member):
    user_id, _ = member
    with SessionLocal() as db:
        payload = decode_token(create_access_token(db.get(User, user_id)))
    other = payload | {"password": password_mark("another")}
    unknown = {name: payload[name] for name in payload if name != "password"}
    found = [
        _reads(client, {"access_token": jwt.encode(claims, settings.JWT_SECRET_KEY)})
        for claims in (payload, other, unknown)
    ]
    assert found == [200, 401, 401]


def test_wrong_password_changes_nothing(client, member):
    user_id, credentials = member
    headers = _bearer(_login(client, credentials)["access_token"])
    payloads = {
        CHANGE: {"current_password": NEW, "new_password": NEW},
        DELETE: {"password": NEW},
    }
    for path, payload in payloads.items():
        response = client.post(path, json=payload, headers=headers)
        assert response.status_code == 400
        assert response.json()["error_code"] == "WRONG_PASSWORD"
        assert client.post(path, json=payload).status_code == 401
    assert _login(client, credentials)["user"]["id"] == user_id


def test_deleted_account_leaves_nothing_personal(client, member, foreign_keys):
    user_id, credentials = member
    headers = _bearer(_login(client, credentials)["access_token"])
    for typed in (EMAIL, EMAIL.upper()):
        client.post("/api/auth/forgot-password", json={"email": typed})
    project = make_project(client, headers, "Shop")
    make_file(project, "README.md", "text")
    other = make_project(client, token_for(client, "other@example.com"), "Other")
    with SessionLocal() as db:
        db.add(Integration(provider="github", scope="user", owner_id=user_id))
        # Releases before this one saved the address as it was typed.
        db.add(AuditLog(action="Earlier", resource_id=EMAIL.upper(), ip_address="::1"))
        db.add(HealingAction(project_id=project, action_type="create incident"))
        db.add(
            Deployment(
                project_id=other,
                image_name="shop",
                image_tag="1",
                environment="dev",
                namespace="other",
                deployed_by=user_id,
            )
        )
        db.commit()

    payload = {"password": credentials["password"]}
    assert client.post(DELETE, json=payload, headers=headers).status_code == 200

    assert client.get("/api/users/me", headers=headers).status_code == 401
    assert client.post(LOGIN, json=credentials).status_code == 401
    with SessionLocal() as db:
        assert db.get(User, user_id) is None
        assert db.get(Project, project) is None
        assert db.get(Project, other) is not None
        assert db.scalar(select(Deployment)).deployed_by is None
        assert db.scalar(select(Integration)) is None
        logs = db.scalars(select(AuditLog)).all()
        assert "Account deletion" in {log.action for log in logs}
        assert EMAIL not in {str(log.resource_id).lower() for log in logs}
        assert {log.ip_address for log in logs if log.action == "Earlier"} == {None}
        assert db.scalar(select(HealingAction)) is None
        assert user_id not in {log.user_id for log in logs}


def test_admin_account_stays(client, admin_token):
    response = client.post(DELETE, json={"password": NEW}, headers=_bearer(admin_token))
    assert response.status_code == 400
    assert response.json()["error_code"] == "ADMIN_ACCOUNT"


def test_a_deleted_project_takes_its_healing_actions_along(client, member):
    _, credentials = member
    headers = _bearer(_login(client, credentials)["access_token"])
    gone, kept = (make_project(client, headers, name) for name in ("Gone", "Kept"))
    with SessionLocal() as db:
        for project in (gone, kept):
            db.add(HealingAction(project_id=project, action_type="create incident"))
        db.commit()
    assert client.delete(f"/api/projects/{gone}", headers=headers).status_code == 200
    with SessionLocal() as db:
        assert db.scalars(select(HealingAction.project_id)).all() == [kept]
