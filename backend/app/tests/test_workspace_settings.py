from app.core.config import settings
from app.core.database import SessionLocal
from app.models.integration import Integration
from app.models.user import User
from app.services.workspace_settings_service import PREFERENCES_PROVIDER
from app.tests.test_chatbot_foundation import token_for
from sqlalchemy import select

PATH = "/api/users/me/settings"


def test_settings_are_private_persisted_and_validated(client, monkeypatch):
    owner = token_for(client, "settings-owner@example.com")
    other = token_for(client, "settings-other@example.com")
    monkeypatch.setattr(settings, "GITHUB_OAUTH_CLIENT_ID", "client")
    monkeypatch.setattr(settings, "GITHUB_OAUTH_CLIENT_SECRET", "internal-oauth-secret")
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(
        settings, "CHATBOT_MODEL_BASE_URL", "https://private-model.invalid"
    )
    monkeypatch.setattr(settings, "CHATBOT_MODEL_NAME", "private-model")
    initial = client.get(PATH, headers=owner)
    assert initial.status_code == 200
    assert initial.headers["Cache-Control"] == "no-store"
    data = initial.json()["data"]
    assert data["preferences"]["default_environment"] == "dev"
    assert data["github_connected"] is False
    assert data["email_alerts"] is True
    assert data["services"]["email_configured"] is False
    assert data["github_oauth_available"] is True
    assert data["services"]["opsmind_configured"] is True
    assert "internal-oauth-secret" not in initial.text
    assert "private-model" not in initial.text
    new = {
        "name": " Updated name ",
        "preferences": {
            "workspace_name": "Personal DevOps",
            "default_environment": "prod",
            "default_aws_region": "eu-north-1",
        },
    }
    saved = client.put(PATH, headers=owner, json=new)
    assert saved.status_code == 200
    assert saved.json()["data"]["profile"]["name"] == "Updated name"
    assert (
        client.get(PATH, headers=owner).json()["data"]["preferences"]
        == new["preferences"]
    )
    assert (
        client.get(PATH, headers=other).json()["data"]["preferences"]["workspace_name"]
        == "My workspace"
    )
    assert (
        client.get("/api/auth/me", headers=owner).json()["data"]["name"]
        == "Updated name"
    )
    assert (
        client.put(PATH, headers=owner, json={**new, "role": "ADMIN"}).status_code
        == 422
    )
    assert (
        client.put(
            PATH,
            headers=owner,
            json={
                **new,
                "preferences": {**new["preferences"], "default_aws_region": "bad"},
            },
        ).status_code
        == 422
    )
    assert (
        client.put(
            PATH,
            headers=owner,
            json={
                **new,
                "preferences": {**new["preferences"], "token": "do-not-store"},
            },
        ).status_code
        == 422
    )
    assert client.put(PATH, headers=owner, json={**new, "name": " "}).status_code == 422
    assert client.get(PATH).status_code == 401
    assert client.put(PATH, json=new).status_code == 401
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "settings-owner@example.com"))
        row = db.scalar(
            select(Integration).where(
                Integration.owner_id == user.id,
                Integration.provider == PREFERENCES_PROVIDER,
            )
        )
        assert row.config == new["preferences"]
        assert row.secret_value is None
        db.add(
            Integration(
                owner_id=user.id,
                provider="github",
                scope="user",
                status="configured",
                secret_value="private-test-token",
            )
        )
        db.commit()
    connected = client.get(PATH, headers=owner).json()["data"]
    assert connected["github_connected"] is True
    assert "private-test-token" not in str(connected)
    assert (
        client.delete("/api/integrations/github/user", headers=owner).status_code == 200
    )
    assert client.get(PATH, headers=owner).json()["data"]["github_connected"] is False
    # Update the same preferences row, not a duplicate.
    assert (
        client.put(
            PATH, headers=owner, json={**new, "name": "Another name"}
        ).status_code
        == 200
    )
    with SessionLocal() as db:
        rows = db.scalars(
            select(Integration).where(Integration.provider == PREFERENCES_PROVIDER)
        ).all()
        assert len(rows) == 1
