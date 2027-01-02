import pytest
from sqlalchemy import select

from app import restore_admin
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.services.auth_service import seed_admin

EMAIL = "member@example.com"
LOGIN = "/api/auth/login"
REFRESH = "/api/auth/refresh"


@pytest.fixture
def member():
    phrase = "-".join(["member", "example", "login"])
    with SessionLocal() as db:
        user = User(
            name="Member",
            email=EMAIL,
            password_hash=hash_password(phrase),
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return user.id, {"email": EMAIL, "password": phrase}


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def test_enabled_account_needs_a_new_login(client, admin_token, member):
    user_id, credentials = member
    admin = _bearer(admin_token)
    before = client.post(LOGIN, json=credentials).json()["data"]
    old_login = {"refresh_token": before["refresh_token"]}
    client.patch(f"/api/admin/users/{user_id}/disable", headers=admin)
    assert client.post(LOGIN, json=credentials).status_code == 403
    with SessionLocal() as db:
        token = select(RefreshToken).where(RefreshToken.user_id == user_id)
        assert db.scalar(token).revoked is True

    enabled = client.patch(f"/api/admin/users/{user_id}/enable", headers=admin)

    assert enabled.status_code == 200
    assert enabled.json()["data"]["is_active"] is True
    assert client.post(REFRESH, json=old_login).status_code == 401
    assert client.post(LOGIN, json=credentials).status_code == 200
    with SessionLocal() as db:
        log = db.scalar(select(AuditLog).where(AuditLog.action == "User enable"))
        assert log.resource_id in (user_id, str(user_id))


def test_enabling_an_active_account_keeps_its_login(client, admin_token, member):
    user_id, credentials = member
    login = client.post(LOGIN, json=credentials).json()["data"]
    path = f"/api/admin/users/{user_id}/enable"
    assert client.patch(path, headers=_bearer(admin_token)).status_code == 200
    kept = {"refresh_token": login["refresh_token"]}
    assert client.post(REFRESH, json=kept).status_code == 200


def test_only_admins_enable_accounts(client, member):
    user_id, credentials = member
    token = client.post(LOGIN, json=credentials).json()["data"]["access_token"]
    path = f"/api/admin/users/{user_id}/enable"
    assert client.patch(path).status_code == 401
    assert client.patch(path, headers=_bearer(token)).status_code == 403


def test_admin_changes_a_role(client, admin_token, member):
    user_id, _ = member
    changed = client.patch(
        f"/api/admin/users/{user_id}/role",
        headers=_bearer(admin_token),
        json={"role": "ADMIN"},
    )
    assert changed.status_code == 200
    assert changed.json()["data"]["role"] == "ADMIN"
    with SessionLocal() as db:
        assert db.get(User, user_id).role.value == "ADMIN"
        newest = select(AuditLog.action).order_by(AuditLog.id.desc())
        assert db.scalar(newest) == "Role change from USER to ADMIN"


def test_admin_cannot_change_the_own_role(client, admin_token):
    admin = _bearer(admin_token)
    own_id = client.get("/api/auth/me", headers=admin).json()["data"]["id"]
    path = f"/api/admin/users/{own_id}/role"
    refused = client.patch(path, headers=admin, json={"role": "USER"})
    assert refused.status_code == 400
    assert client.get("/api/admin/users", headers=admin).status_code == 200


def _first_admin(db):
    return db.scalar(select(User).where(User.role == UserRole.ADMIN))


def test_a_start_leaves_a_disabled_admin_disabled(client, admin_token):
    with SessionLocal() as db:
        admin = _first_admin(db)
        admin.is_active, admin.name = False, "Former Admin"
        db.commit()
        seed_admin(db)
        db.commit()
        assert (admin.is_active, admin.name) == (False, "Former Admin")
    assert client.get("/api/auth/me", headers=_bearer(admin_token)).status_code == 401


def test_the_command_brings_the_admin_back(client, admin_token, capsys):
    with SessionLocal() as db:
        admin = _first_admin(db)
        admin.is_active, admin.role = False, UserRole.USER
        db.commit()

    restore_admin.main()

    with SessionLocal() as db:
        assert _first_admin(db).is_active is True
        assert set(db.scalars(select(RefreshToken.revoked))) == {True}
    assert "all rights again" in capsys.readouterr().out


def test_admin_cannot_disable_the_own_account(client, admin_token):
    admin = _bearer(admin_token)
    own_id = client.get("/api/auth/me", headers=admin).json()["data"]["id"]
    refused = client.patch(f"/api/admin/users/{own_id}/disable", headers=admin)
    assert refused.status_code == 400
    assert client.get("/api/auth/me", headers=admin).status_code == 200


@pytest.mark.parametrize("action", ["role", "disable", "enable"])
def test_unknown_accounts_are_not_found(client, admin_token, action):
    answer = client.patch(
        f"/api/admin/users/999999/{action}",
        headers=_bearer(admin_token),
        json={"role": "USER"},
    )
    assert answer.status_code == 404


def test_admin_lists_show_projects_and_accounts(client, admin_token, member):
    admin = _bearer(admin_token)
    client.post(
        "/api/projects",
        headers=admin,
        json={
            "name": "shop",
            "app_type": "backend",
            "deployment_type": "docker",
            "environment": "dev",
        },
    )

    def load(name):
        answer = client.get(f"/api/admin/{name}", headers=admin)
        assert answer.status_code == 200
        return answer.json()["data"]

    assert [project["name"] for project in load("projects")] == ["shop"]
    assert load("deployments") == []
    assert load("incidents") == []
    assert load("audit-logs")
    assert load("system-health")["api"] == "healthy"
    assert load("settings")["secrets"] == "masked"
    stats = load("stats")
    assert (stats["total_users"], stats["active_users"]) == (2, 2)
    assert stats["most_used_project_types"] == [{"type": "docker", "count": 1}]
    usage = load("system-usage")
    assert usage["guest_generations"] == 0
    assert usage["suspicious_usage"][0]["project_name"] == "shop"
