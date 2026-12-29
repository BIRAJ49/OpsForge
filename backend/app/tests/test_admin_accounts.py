import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.audit_log import AuditLog
from app.models.user import User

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


def test_only_admins_enable_accounts(client, admin_token, member):
    user_id, credentials = member
    token = client.post(LOGIN, json=credentials).json()["data"]["access_token"]
    path = f"/api/admin/users/{user_id}/enable"
    assert client.patch(path).status_code == 401
    assert client.patch(path, headers=_bearer(token)).status_code == 403
    missing = client.patch(
        "/api/admin/users/999999/enable", headers=_bearer(admin_token)
    )
    assert missing.status_code == 404
