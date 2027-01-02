"""Integration secrets can be read by the application, but not in the database."""

import importlib.util
import secrets
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import column, insert, select, table, text

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.core.encryption import PREFIX
from app.models.user import User
from app.services import workspace_settings_service
from app.services.integration_service import (
    get_user_secret,
    get_user_status,
    upsert_user_integration,
)
from app.tests.test_chatbot_foundation import token_for
from app.utils.masking import mask_secret

OWNER = "secret-owner@example.com"
MIGRATION = Path(__file__).parents[2] / "alembic/versions/0012_encrypted_secrets.py"
COLUMNS = ("provider", "scope", "owner_id", "status", "secret_value")
raw_integrations = table("integrations", *(column(name) for name in COLUMNS))


@pytest.fixture
def github_token():
    return f"token-{secrets.token_hex(16)}"


@pytest.fixture
def owner(client):
    return token_for(client, OWNER)


def stored_secrets() -> list[str | None]:
    with engine.connect() as connection:
        rows = connection.execute(
            text("SELECT secret_value FROM integrations ORDER BY id")
        )
        return [row.secret_value for row in rows]


def connect_github(email: str, token: str | None, config: dict | None = None) -> dict:
    """What the way back from GitHub saves, without asking GitHub."""
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        upsert_user_integration(db, "github", token, config, user)
        db.commit()
        return get_user_status(db, "github", user)


def readable_secret() -> str | None:
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == OWNER))
        return get_user_secret(db, "github", user)


def store_as_earlier_release(*values):
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id).where(User.email == OWNER))
        for provider, value in zip(("github", "preferences"), values):
            db.execute(
                insert(raw_integrations).values(
                    provider=provider,
                    scope="user",
                    owner_id=user_id,
                    status="configured",
                    secret_value=value,
                )
            )
        db.commit()


def migrate(step: str):
    spec = importlib.util.spec_from_file_location("encrypted_secrets", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            getattr(migration, step)()


def test_a_user_token_is_encrypted_but_usable(owner, github_token):
    connected = connect_github(OWNER, github_token, {"login": "owner"})
    assert connected["token"] == mask_secret(github_token)
    [stored] = stored_secrets()
    assert stored.startswith(PREFIX)
    assert github_token not in stored
    assert readable_secret() == github_token


def test_a_platform_password_is_encrypted_too(client, admin_token, github_token):
    connected = client.post(
        "/api/integrations/ghcr/connect",
        headers={"Authorization": f"Bearer {admin_token}"},
        json={"username": "registry", "password": github_token},
    )
    assert connected.json()["data"]["token"] == mask_secret(github_token)
    [stored] = stored_secrets()
    assert stored.startswith(PREFIX)
    assert github_token not in stored


def test_a_changed_key_asks_for_a_new_connection(
    owner, github_token, monkeypatch, caplog
):
    connect_github(OWNER, github_token)
    monkeypatch.setattr(settings, "JWT_SECRET_KEY", secrets.token_hex(32))
    assert readable_secret() is None
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == OWNER))
        assert workspace_settings_service.view(db, user)["github_connected"] is False
    assert "Integration secret could not be decrypted" in caplog.text
    assert github_token not in caplog.text


def test_the_migration_encrypts_what_earlier_releases_stored(owner, github_token):
    store_as_earlier_release(github_token, None)
    assert readable_secret() == github_token

    migrate("upgrade")
    encrypted, empty = stored_secrets()
    assert encrypted.startswith(PREFIX)
    assert github_token not in encrypted
    assert empty is None
    assert readable_secret() == github_token

    migrate("upgrade")
    assert stored_secrets() == [encrypted, None]

    migrate("downgrade")
    assert stored_secrets() == [github_token, None]
