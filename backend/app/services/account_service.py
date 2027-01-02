"""What people can do with their own account."""

from collections.abc import Callable

from fastapi import HTTPException
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.core.security import new_password_hash, verify_password
from app.models.audit_log import AuditLog
from app.models.chatbot import ChatConversation
from app.models.deployment import Deployment
from app.models.download import Download
from app.models.email_token import EmailToken
from app.models.healing_action import HealingAction
from app.models.incident import Incident
from app.models.integration import Integration
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.services.argocd_service import require_unregistered
from app.services.auth_service import create_token_pair, set_password

OWN_RECORDS = (
    RefreshToken.user_id,
    EmailToken.user_id,
    PasswordResetToken.user_id,
    Download.user_id,
    ChatConversation.owner_id,
    Integration.owner_id,
)
# These can belong to the projects of others, so only the name of the person goes.
MENTIONS = (
    Deployment.deployed_by,
    HealingAction.requested_by,
    HealingAction.approved_by,
    Incident.resolved_by,
)


def _check_password(user: User, password: str) -> None:
    # Not a 401: the login itself is fine.
    if not verify_password(password, user.password_hash):
        raise HTTPException(400, "Current password is wrong")


def change_password(
    db: Session, user: User, current: str, new: str, later: Callable
) -> dict:
    """Set the password, end every login and return a new one for this browser."""
    _check_password(user, current)
    set_password(db, user, new_password_hash(new), later)
    return create_token_pair(db, user)


def delete_account(db: Session, user: User, password: str) -> None:
    """Delete the account with its projects. The audit log keeps what happened, not who."""
    if user.role == UserRole.ADMIN:
        raise HTTPException(400, "Admins cannot delete their own account")
    _check_password(user, password)
    for project in user.projects:
        require_unregistered(db, project)
    for column in MENTIONS:
        db.execute(
            update(column.class_).where(column == user.id).values({column: None})
        )
    db.execute(
        update(AuditLog)
        .where((AuditLog.user_id == user.id) | (AuditLog.resource_id == user.email))
        .values(user_id=None, ip_address=None, user_agent=None)
    )
    db.execute(
        update(AuditLog)
        .where(AuditLog.resource_id == user.email)
        .values(resource_id=None)
    )
    for column in OWN_RECORDS:
        db.execute(delete(column.class_).where(column == user.id))
    db.delete(user)
