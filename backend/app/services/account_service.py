"""What people can do with their own account."""

from collections.abc import Callable, Sequence

from fastapi import HTTPException
from sqlalchemy import delete, func, update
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
from app.models.project import Project
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.schemas.user import OwnAccount, UserOut
from app.services.argocd_service import can_deploy, require_unregistered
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


def own_account(db: Session, user: User) -> dict:
    """The account with what this server can do for it."""
    account = UserOut.model_validate(user).model_dump()
    return OwnAccount(**account, can_deploy=can_deploy(db, user.id)).model_dump()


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
        forget_healing(db, project)
    remove_users(db, [user])


def forget_healing(db: Session, project: Project) -> None:
    """Healing actions hold texts of the owner, so they go together with the project."""
    db.execute(delete(HealingAction).where(HealingAction.project_id == project.id))


def remove_users(db: Session, users: Sequence[User]) -> None:
    """Delete accounts with everything that is theirs, and take them out of the audit log."""
    ids = [user.id for user in users]
    for column in MENTIONS:
        db.execute(update(column.class_).where(column.in_(ids)).values({column: None}))
    # Somebody may have typed the address with capital letters.
    named = func.lower(AuditLog.resource_id).in_([user.email.lower() for user in users])
    db.execute(
        update(AuditLog)
        .where(AuditLog.user_id.in_(ids) | named)
        .values(user_id=None, ip_address=None, user_agent=None)
    )
    db.execute(update(AuditLog).where(named).values(resource_id=None))
    for column in OWN_RECORDS:
        db.execute(delete(column.class_).where(column.in_(ids)))
    for user in users:
        db.delete(user)
