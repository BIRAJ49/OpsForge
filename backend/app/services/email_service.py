"""Codes that are sent by email: one to verify an address, one to reset a password."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.email import emit_email_code
from app.core.security import hash_password, verify_password
from app.models.email_token import EmailToken
from app.models.emailed_code import EmailedCode
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.utils.token import generate_code

CODE_LIFETIME = timedelta(minutes=15)
CODES_PER_HOUR = 5
# Enough for some typing mistakes. Resetting a password checks the right code twice.
TRIES_PER_CODE = 8


def _send_code(
    db: Session, user: User, model: type[EmailedCode], purpose: str
) -> str | None:
    """Send a new code, or nothing when this account got enough of them already."""
    now = datetime.now(UTC)
    recent = db.scalar(
        select(func.count(model.id)).where(
            model.user_id == user.id, model.created_at > now - timedelta(hours=1)
        )
    )
    if recent >= CODES_PER_HOUR:
        return None
    code = generate_code()
    db.add(
        model(
            user_id=user.id,
            code_hash=hash_password(code),
            expires_at=now + CODE_LIFETIME,
        )
    )
    emit_email_code(user.email, purpose, code)
    return code


def _newest_code(
    db: Session, user: User, model: type[EmailedCode], code: str
) -> EmailedCode | None:
    """The code that was sent last, if this is it. A new code replaces the ones before."""
    token = db.scalar(
        select(model).where(model.user_id == user.id).order_by(model.id.desc()).limit(1)
    )
    if not token:
        return None
    counted = db.execute(
        update(model)
        .where(
            model.id == token.id,
            model.used.is_(False),
            model.expires_at > datetime.now(UTC),
            model.attempts < TRIES_PER_CODE,
        )
        .values(attempts=model.attempts + 1)
        .execution_options(synchronize_session=False)
    )
    # Saved before the answer, because a wrong code undoes everything else.
    db.commit()
    if not counted.rowcount or not verify_password(code, token.code_hash):
        return None
    return token


def create_email_code(db: Session, user: User) -> str | None:
    return _send_code(db, user, EmailToken, "verification")


def verify_email_code(db: Session, user: User, code: str) -> bool:
    token = _newest_code(db, user, EmailToken, code)
    if not token:
        return False
    token.used = True
    user.is_verified = True
    return True


def create_reset_code(db: Session, user: User) -> str | None:
    return _send_code(db, user, PasswordResetToken, "password-reset")


def verify_reset_code(db: Session, user: User, code: str) -> PasswordResetToken | None:
    return _newest_code(db, user, PasswordResetToken, code)
