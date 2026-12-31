from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.user import User


def test_registration_email_verification_login_refresh(client, monkeypatch):
    monkeypatch.setattr("app.services.email_service.generate_code", lambda: "123456")
    register = client.post(
        "/api/auth/register",
        json={
            "name": "Dev User",
            "email": "dev@example.com",
            "password": "password-123",
        },
    )
    assert register.status_code == 202

    repeat_register = client.post(
        "/api/auth/register",
        json={
            "name": "Dev User",
            "email": "dev@example.com",
            "password": "new-password-123",
        },
    )
    assert repeat_register.status_code == 202

    blocked_login = client.post(
        "/api/auth/login", json={"email": "dev@example.com", "password": "password-123"}
    )
    assert blocked_login.status_code == 401

    blocked_login = client.post(
        "/api/auth/login",
        json={"email": "dev@example.com", "password": "new-password-123"},
    )
    assert blocked_login.status_code == 403

    verify = client.post(
        "/api/auth/verify-email",
        json={
            "email": "dev@example.com",
            "code": "123456",
            "password": "-".join(["new", "password", "123"]),
        },
    )
    assert verify.status_code == 200

    login = client.post(
        "/api/auth/login",
        json={"email": "dev@example.com", "password": "new-password-123"},
    )
    assert login.status_code == 200
    duplicate = client.post(
        "/api/auth/register",
        json={
            "name": "Other",
            "email": "dev@example.com",
            "password": "different-password",
        },
    )
    assert duplicate.status_code == register.status_code
    assert duplicate.json() == register.json()
    refresh_token = login.json()["data"]["refresh_token"]

    refresh = client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert refresh.status_code == 200


def _verified_user_token(client):
    client.post(
        "/api/auth/register",
        json={
            "name": "Owner One",
            "email": "owner@example.com",
            "password": "password-123",
        },
    )
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "owner@example.com"))
        user.is_verified = True
        db.commit()
    login = client.post(
        "/api/auth/login",
        json={"email": "owner@example.com", "password": "password-123"},
    )
    return login.json()["data"]["access_token"]


def test_project_creation_file_generation_and_ownership(client):
    owner_token = _verified_user_token(client)
    create = client.post(
        "/api/projects",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={
            "name": "Payments API",
            "app_type": "fullstack",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    )
    assert create.status_code == 201
    project_id = create.json()["data"]["id"]

    generate = client.post(
        f"/api/projects/{project_id}/generate",
        headers={"Authorization": f"Bearer {owner_token}"},
    )
    assert generate.status_code == 200
    assert len(generate.json()["data"]) >= 30

    other_token = None
    client.post(
        "/api/auth/register",
        json={
            "name": "Other User",
            "email": "other@example.com",
            "password": "password-123",
        },
    )
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "other@example.com"))
        user.is_verified = True
        db.commit()
    other_login = client.post(
        "/api/auth/login",
        json={"email": "other@example.com", "password": "password-123"},
    )
    other_token = other_login.json()["data"]["access_token"]

    forbidden = client.get(
        f"/api/projects/{project_id}",
        headers={"Authorization": f"Bearer {other_token}"},
    )
    assert forbidden.status_code == 404


def test_admin_only_route_protection(client, admin_token):
    user_token = _verified_user_token(client)
    denied = client.get(
        "/api/admin/users", headers={"Authorization": f"Bearer {user_token}"}
    )
    assert denied.status_code == 403

    allowed = client.get(
        "/api/admin/users", headers={"Authorization": f"Bearer {admin_token}"}
    )
    assert allowed.status_code == 200


def test_rule_based_incident_analysis(client):
    token = _verified_user_token(client)
    project = client.post(
        "/api/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": "Backend API",
            "app_type": "backend",
            "deployment_type": "kubernetes",
            "environment": "dev",
        },
    ).json()["data"]
    incident = client.post(
        "/api/incidents",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "project_id": project["id"],
            "title": "Backend pod CrashLoopBackOff",
            "severity": "high",
            "affected_service": "backend",
            "source": "kubernetes",
            "evidence": "CrashLoopBackOff readiness probe failed",
        },
    ).json()["data"]
    analysis = client.post(
        f"/api/incidents/{incident['id']}/analyze",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert analysis.status_code == 200
    assert "crashing" in analysis.json()["data"]["root_cause"].lower()


def test_missing_and_foreign_healing_actions_are_indistinguishable(client, admin_token):
    from app.models.healing_action import HealingAction

    owner_token = _verified_user_token(client)
    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    with SessionLocal() as db:
        admin = db.scalar(select(User).where(User.role == "ADMIN"))
        action = HealingAction(action_type="restart", requested_by=admin.id)
        db.add(action)
        db.commit()
        action_id = action.id
    denied = client.post(
        f"/api/healing/actions/{action_id}/execute", headers=owner_headers
    )
    absent = client.post("/api/healing/actions/999999/execute", headers=owner_headers)
    assert denied.status_code == absent.status_code == 404
    assert denied.json() == absent.json()
    assert (
        client.post(
            "/api/healing/actions/999999/approve", headers=admin_headers
        ).status_code
        == 404
    )


def test_foreign_incident_is_not_disclosed(client, admin_token):
    user_token = _verified_user_token(client)
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    user_headers = {"Authorization": f"Bearer {user_token}"}
    project = client.post(
        "/api/projects",
        headers=admin_headers,
        json={
            "name": "Private Project",
            "app_type": "backend",
            "deployment_type": "kubernetes",
            "environment": "dev",
        },
    ).json()["data"]
    incident = client.post(
        "/api/incidents",
        headers=admin_headers,
        json={
            "project_id": project["id"],
            "title": "Private incident",
            "severity": "high",
            "source": "kubernetes",
            "affected_service": "backend",
        },
    ).json()["data"]
    denied = client.get(f"/api/incidents/{incident['id']}", headers=user_headers)
    absent = client.get("/api/incidents/999999", headers=user_headers)
    assert denied.status_code == absent.status_code == 404
    assert denied.json() == absent.json()


def test_authorized_healing_workflow(client, admin_token, monkeypatch):
    from app.services import healing_service

    monkeypatch.setattr(
        healing_service, "verify_project_namespace", lambda project: project.namespace
    )
    monkeypatch.setattr(
        healing_service.kubernetes_service,
        "pod_logs",
        lambda *args: {"status": "live", "logs": ["evidence"]},
    )
    user_token = _verified_user_token(client)
    user_headers = {"Authorization": f"Bearer {user_token}"}
    admin_headers = {"Authorization": f"Bearer {admin_token}"}
    project = client.post(
        "/api/projects",
        headers=user_headers,
        json={
            "name": "Healing Project",
            "app_type": "backend",
            "deployment_type": "kubernetes",
            "environment": "dev",
        },
    ).json()["data"]
    created = client.post(
        "/api/healing/actions",
        headers=user_headers,
        json={
            "project_id": project["id"],
            "action_type": "collect logs",
            "parameters": {"pod_name": "test-pod"},
        },
    )
    assert created.status_code == 201
    action_id = created.json()["data"]["id"]
    response = client.get("/api/healing/actions", headers=user_headers)
    assert any(item["id"] == action_id for item in response.json()["data"])
    assert (
        client.post(
            f"/api/healing/actions/{action_id}/approve", headers=user_headers
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"/api/healing/actions/{action_id}/approve", headers=admin_headers
        ).status_code
        == 200
    )
    executed = client.post(
        f"/api/healing/actions/{action_id}/execute", headers=user_headers
    )
    assert executed.status_code == 200
    assert executed.json()["data"]["status"] == "executed"
    assert client.get("/api/incidents", headers=user_headers).status_code == 200
