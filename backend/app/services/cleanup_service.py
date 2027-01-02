"""Delete what nobody needs any more, and end what was interrupted."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.logging import log_failure
from app.models.audit_log import AuditLog
from app.models.chatbot import ChatConversation
from app.models.download import Download
from app.models.email_token import EmailToken
from app.models.guest_usage import GuestUsage
from app.models.healing_action import EXECUTING, NOT_CONFIRMED, HealingAction
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.services.account_service import remove_users
from app.services.upload_service import remove_upload_folders

# The codes of the last hour are still counted to limit how many emails are sent.
EXPIRED_KEPT = timedelta(days=1)
AUDIT_KEPT = timedelta(days=365)
# It has the address of a visitor without an account.
GUEST_KEPT = timedelta(days=30)
# The OpsMind page names this time as well.
CHATS_KEPT = timedelta(days=90)
# Whoever registered an address without confirming it may not be its owner.
UNCONFIRMED_KEPT = timedelta(days=30)
ACCOUNTS_AT_ONCE = 500
FIRST_AFTER_SECONDS = 10 * 60
EVERY_SECONDS = 24 * 60 * 60
# Longer than a healing action can take. So the first cleaning after a start ends every
# action that was interrupted when the server stopped.
ACTION_TIME = timedelta(seconds=FIRST_AFTER_SECONDS)


def clean_up(now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        for table in (RefreshToken, EmailToken, PasswordResetToken):
            db.execute(delete(table).where(table.expires_at < now - EXPIRED_KEPT))
        db.execute(delete(AuditLog).where(AuditLog.created_at < now - AUDIT_KEPT))
        db.execute(delete(GuestUsage).where(GuestUsage.updated_at < now - GUEST_KEPT))
        db.execute(
            delete(ChatConversation).where(
                ChatConversation.updated_at < now - CHATS_KEPT
            )
        )
        # The download still counts. Where it came from is no longer needed.
        db.execute(
            update(Download)
            .where(Download.created_at < now - AUDIT_KEPT)
            .values(ip_address=None, user_agent=None)
        )
        # Earlier releases kept them when their project was deleted.
        db.execute(delete(HealingAction).where(HealingAction.project_id.is_(None)))
        db.execute(
            update(HealingAction)
            .where(HealingAction.status == EXECUTING)
            .where(
                or_(
                    HealingAction.executed_at.is_(None),
                    HealingAction.executed_at < now - ACTION_TIME,
                )
            )
            .values(status=NOT_CONFIRMED)
        )
        db.commit()
        remove_users(db, _never_confirmed(db, now))
        db.commit()


def _never_confirmed(db: Session, now: datetime) -> list[User]:
    """Old accounts without a confirmed address. One with a recent code can still be confirmed."""
    has_code = select(EmailToken.id).where(EmailToken.user_id == User.id).exists()
    return list(
        db.scalars(
            select(User)
            .where(User.is_verified.is_(False), User.role == UserRole.USER)
            .where(User.created_at < now - UNCONFIRMED_KEPT)
            .where(~has_code, ~User.projects.any())
            .order_by(User.id)
            .limit(ACCOUNTS_AT_ONCE)
        )
    )


async def _clean_up_daily() -> None:
    wait = FIRST_AFTER_SECONDS
    while True:
        await asyncio.sleep(wait)
        wait = EVERY_SECONDS
        try:
            await run_in_threadpool(clean_up)
        except Exception as exc:
            log_failure("Daily clean-up failed", exc)


@asynccontextmanager
async def cleaning_up():
    """Clean up once a day for as long as the server runs."""
    # Nothing runs yet, so every folder is left from a server that stopped in between.
    await run_in_threadpool(remove_upload_folders, older_than=0)
    task = asyncio.create_task(_clean_up_daily())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
