"""Per-account preferences reuse the existing user-owned integration record."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.email import email_available
from app.models.integration import Integration
from app.models.user import User
from app.schemas.user import UserOut
from app.schemas.workspace_settings import WorkspacePreferences, WorkspaceSettingsUpdate
from app.services.chatbot.inference import model_configured

PREFERENCES_PROVIDER = "workspace-preferences"


def _record(db: Session, user: User, provider: str):
    return db.scalar(
        select(Integration).where(
            Integration.owner_id == user.id,
            Integration.scope == "user",
            Integration.provider == provider,
        )
    )


def preferences(db: Session, user: User) -> WorkspacePreferences:
    row = _record(db, user, PREFERENCES_PROVIDER)
    return (
        WorkspacePreferences.model_validate(row.config)
        if row
        else WorkspacePreferences()
    )


def view(db: Session, user: User) -> dict:
    github = _record(db, user, "github")
    return {
        "profile": UserOut.model_validate(user).model_dump(mode="json"),
        "preferences": preferences(db, user).model_dump(mode="json"),
        "email_alerts": user.email_alerts,
        "github_connected": bool(
            github and github.secret_value and github.status == "configured"
        ),
        "github_oauth_available": bool(
            settings.GITHUB_OAUTH_CLIENT_ID and settings.GITHUB_OAUTH_CLIENT_SECRET
        ),
        "services": {
            "registry": "GHCR",
            "managed_kubernetes": settings.KUBERNETES_MODE != "mock",
            "opsmind_configured": settings.CHATBOT_ENABLED and model_configured(),
            "generation_ai_enabled": settings.AI_ENABLED,
            "generation_ai_external": settings.AI_ENABLED
            and settings.AI_PROVIDER.strip().lower() == "openrouter",
            "email_configured": email_available(),
        },
    }


def update(db: Session, user: User, payload: WorkspaceSettingsUpdate) -> None:
    # Serialize first writes to the unique owner/provider record with the user row.
    db.execute(select(User.id).where(User.id == user.id).with_for_update()).scalar_one()
    row = _record(db, user, PREFERENCES_PROVIDER)
    if row is None:
        row = Integration(provider=PREFERENCES_PROVIDER, scope="user", owner_id=user.id)
        db.add(row)
    row.config = payload.preferences.model_dump(mode="json")
    row.status = "configured"
    user.name = payload.name
    if payload.email_alerts is not None:
        user.email_alerts = payload.email_alerts
    db.flush()
