"""What is sent by email: a code to verify an address, a link to reset a password.

Every answer takes as long without an account as with one, so that nobody can find out who
has an account. That is why the email itself is sent `later`, after the answer.
"""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.email import emit_email_code, emit_reset_link
from app.core.security import hash_password, verify_password
from app.models.email_token import EmailToken
from app.models.emailed_code import EmailedCode
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.utils.token import generate_code, generate_link_token, token_digest

CODE_LIFETIME = timedelta(minutes=15)
CODES_PER_HOUR = 5
# Enough for some typing mistakes.
TRIES_PER_CODE = 8
# Anybody can ask for the link of somebody else. When the links of an hour are used up, one
# of them still works, so that this does not keep the owner out.
LINK_LIFETIME = timedelta(hours=1)
LINKS_PER_HOUR = 3


def _sent_this_hour(db: Session, user: User | None, model: type[EmailedCode]) -> int:
    return db.scalar(
        select(func.count(model.id)).where(
            model.user_id == (user.id if user else None),
            model.created_at > datetime.now(UTC) - timedelta(hours=1),
        )
    )


def _newest_code(db: Session, user: User | None, code: str) -> EmailToken | None:
    """The code that was sent last, if this is it. A new code replaces the ones before."""
    newest = select(EmailToken).order_by(EmailToken.id.desc()).limit(1)
    token = user and db.scalar(newest.where(EmailToken.user_id == user.id))
    code_hash = token.code_hash if token and _count_try(db, token.id) else None
    return token if verify_password(code, code_hash) else None


def _count_try(db: Session, token_id: int) -> bool:
    """Whether this code can still be tried. If so, that was one of its tries."""
    counted = db.execute(
        update(EmailToken)
        .where(
            EmailToken.id == token_id,
            EmailToken.used.is_(False),
            EmailToken.expires_at > datetime.now(UTC),
            EmailToken.attempts < TRIES_PER_CODE,
        )
        .values(attempts=EmailToken.attempts + 1)
        .execution_options(synchronize_session=False)
    )
    # Saved before the answer, because a wrong code undoes everything else.
    db.commit()
    return bool(counted.rowcount)


def create_email_code(db: Session, user: User | None, later: Callable) -> None:
    """Send a new code, or nothing when this account got enough of them already."""
    code = generate_code()
    code_hash = hash_password(code)
    if _sent_this_hour(db, user, EmailToken) >= CODES_PER_HOUR or user is None:
        return
    expires_at = datetime.now(UTC) + CODE_LIFETIME
    db.add(EmailToken(user_id=user.id, code_hash=code_hash, expires_at=expires_at))
    later(emit_email_code, user.email, code)


def verify_email_code(db: Session, user: User | None, code: str) -> bool:
    token = _newest_code(db, user, code)
    if not token:
        return False
    token.used = True
    user.is_verified = True
    return True


def create_reset_link(db: Session, user: User | None, later: Callable) -> None:
    """Send a new link, or nothing when this account got enough of them already."""
    token = generate_link_token()
    if _sent_this_hour(db, user, PasswordResetToken) >= LINKS_PER_HOUR or user is None:
        return
    db.add(
        PasswordResetToken(
            user_id=user.id,
            code_hash=token_digest(token),
            expires_at=datetime.now(UTC) + LINK_LIFETIME,
        )
    )
    later(emit_reset_link, user.email, token)


def use_reset_link(db: Session, token: str) -> User | None:
    """The owner of this link. It works once, and ends the other links of the account."""
    link = select(PasswordResetToken.user_id).where(
        PasswordResetToken.code_hash == token_digest(token),
        PasswordResetToken.used.is_(False),
        PasswordResetToken.expires_at > datetime.now(UTC),
    )
    user = db.get(User, db.scalar(link) or 0)
    if not user or not user.is_active:
        return None
    ended = db.execute(
        update(PasswordResetToken)
        .where(
            PasswordResetToken.user_id == user.id, PasswordResetToken.used.is_(False)
        )
        .values(used=True)
    )
    # Nothing is left to end when another request with this link was faster.
    return user if ended.rowcount else None
