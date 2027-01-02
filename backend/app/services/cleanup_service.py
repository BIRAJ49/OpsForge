"""Delete what nobody needs any more: expired logins and codes, and old entries."""

import asyncio
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import delete

from app.core.database import SessionLocal
from app.core.logging import log_failure
from app.models.audit_log import AuditLog
from app.models.email_token import EmailToken
from app.models.guest_usage import GuestUsage
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken

# The codes of the last hour are still counted to limit how many emails are sent.
EXPIRED_KEPT = timedelta(days=1)
AUDIT_KEPT = timedelta(days=365)
# It has the address of a visitor without an account.
GUEST_KEPT = timedelta(days=30)
FIRST_AFTER_SECONDS = 10 * 60
EVERY_SECONDS = 24 * 60 * 60


def clean_up(now: datetime | None = None) -> None:
    now = now or datetime.now(UTC)
    with SessionLocal() as db:
        for table in (RefreshToken, EmailToken, PasswordResetToken):
            db.execute(delete(table).where(table.expires_at < now - EXPIRED_KEPT))
        db.execute(delete(AuditLog).where(AuditLog.created_at < now - AUDIT_KEPT))
        db.execute(delete(GuestUsage).where(GuestUsage.updated_at < now - GUEST_KEPT))
        db.commit()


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
    task = asyncio.create_task(_clean_up_daily())
    try:
        yield
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
