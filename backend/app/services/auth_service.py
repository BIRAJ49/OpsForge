from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.email import emit_password_changed
from app.core.security import (
    create_access_token,
    hash_password,
    new_password_hash,
    verify_password,
)
from app.core.visitor import network_of
from app.core.wrong_passwords import (
    count_wrong_password,
    forget_wrong_passwords,
    too_many_wrong_passwords,
)
from app.models.audit_log import AuditLog
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.schemas.auth import RegisterRequest, VerifyEmailRequest
from app.services.audit_service import record_audit
from app.services.email_service import (
    create_email_code,
    create_reset_link,
    use_reset_link,
    verify_email_code,
)
from app.utils.clock import as_utc
from app.utils.token import generate_refresh_token, token_digest

RESET_LINK_INVALID = "Invalid or expired reset link"
# However often it is renewed, a login needs the password again after this time.
LONGEST_LOGIN = timedelta(days=90)
# Two tabs can renew a login at the same moment, and an answer can get lost on its way.
REUSE_IS_NORMAL = timedelta(seconds=30)
LOGIN = "User login"


def create_token_pair(
    db: Session, user: User, before: RefreshToken | None = None
) -> dict:
    """A new login, or the next tokens of the one from `before`."""
    now = datetime.now(UTC)
    started = as_utc(before.login_at or before.created_at) if before else now
    renewable = timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    refresh_token = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=token_digest(refresh_token),
            family=before.family if before else str(uuid4()),
            login_at=started,
            expires_at=min(now + renewable, started + LONGEST_LOGIN),
        )
    )
    return {
        "access_token": create_access_token(user),
        "refresh_token": refresh_token,
        "token_type": "bearer",
    }


def end_logins(db: Session, user: User) -> None:
    """Nobody can renew a login of this user any more; a new one is needed."""
    db.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False))
        .values(revoked=True)
    )


def _account(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == email.lower()))


def register(db: Session, payload: RegisterRequest, later: Callable) -> User:
    """Anybody can enter any address here, so nothing counts until somebody confirms it."""
    password_hash = new_password_hash(payload.password)
    user = _account(db, payload.email)
    if user and user.is_verified:
        create_email_code(db, None, later)
        return user
    if not user:
        user = User(email=payload.email.lower(), role=UserRole.USER)
        db.add(user)
    user.name = payload.name
    user.password_hash = password_hash
    db.flush()
    create_email_code(db, user, later)
    return user


def _knows_address(db: Session, user: User | None, address: str | None) -> bool:
    """Whether this account logged in from here before."""
    logins = (
        select(AuditLog.ip_address)
        .where(AuditLog.user_id == (user.id if user else None))
        .where(AuditLog.action == LOGIN)
        .order_by(AuditLog.id.desc())
        .limit(50)
    )
    return network_of(address) in {network_of(known) for known in db.scalars(logins)}


def login(
    db: Session, email: str, password: str, address: str | None = None
) -> tuple[User, dict]:
    """Wrong passwords count per account, so that many addresses do not help to guess.

    The owner still gets in from a known place. An address without an account behaves
    the same, and so nobody learns here who has one.
    """
    user = _account(db, email)
    if too_many_wrong_passwords(email) and not _knows_address(db, user, address):
        raise HTTPException(status_code=429, detail="Rate limit exceeded")
    if not verify_password(password, user and user.password_hash):
        count_wrong_password(email)
        _record_wrong_password(db, user, address)
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User is disabled")
    if not user.is_verified:
        # Whoever registers an address sees here that it was free. That costs an email to
        # its owner each time, and without this answer nobody could finish to register.
        raise HTTPException(status_code=403, detail="Email verification required")
    return user, create_token_pair(db, user)


def _record_wrong_password(db: Session, user: User | None, address: str | None) -> None:
    record_audit(
        db,
        user_id=user.id if user else None,
        action="Wrong password",
        resource_type="user",
        resource_id=user.id if user else None,
        ip_address=address,
        status="failed",
    )
    # Saved before the answer, which undoes everything else.
    db.commit()


def _end_family(db: Session, token: RefreshToken) -> int:
    """End one login with every token that came from it, and say how many still worked."""
    same_login = RefreshToken.id == token.id
    if token.family:
        same_login = RefreshToken.family == token.family
    still_works = RefreshToken.revoked.is_(False)
    ended = db.execute(
        update(RefreshToken).where(same_login, still_works).values(revoked=True)
    )
    return ended.rowcount


def _notice_reuse(db: Session, token: RefreshToken) -> None:
    """Somebody has a token that was already exchanged, so one of two is a copy."""
    db.refresh(token)
    if not token.used_at or datetime.now(UTC) - as_utc(token.used_at) < REUSE_IS_NORMAL:
        return
    if not _end_family(db, token):
        return
    record_audit(
        db,
        user_id=token.user_id,
        action="Login ended: its token was used twice",
        resource_type="user",
        resource_id=token.user_id,
        status="failed",
    )
    db.commit()


def refresh(db: Session, refresh_token: str) -> tuple[User, dict]:
    refused = HTTPException(status_code=401, detail="Invalid refresh token")
    now = datetime.now(UTC)
    token = _saved_token(db, refresh_token)
    if not token or as_utc(token.expires_at) < now:
        raise refused
    # Only one of several requests with the same token gets a new one.
    taken = db.execute(
        update(RefreshToken)
        .where(RefreshToken.id == token.id, RefreshToken.revoked.is_(False))
        .values(revoked=True, used_at=now, family=token.family or str(uuid4()))
    )
    if not taken.rowcount:
        _notice_reuse(db, token)
        raise refused
    db.refresh(token)
    user = db.get(User, token.user_id)
    if not user or not user.is_active or not user.is_verified:
        raise refused
    return user, create_token_pair(db, user, token)


def _saved_token(db: Session, refresh_token: str) -> RefreshToken | None:
    digest = token_digest(refresh_token)
    return db.scalar(select(RefreshToken).where(RefreshToken.token_hash == digest))


def logout(db: Session, refresh_token: str) -> int | None:
    """End this login and say whose it was. The token alone is enough."""
    token = _saved_token(db, refresh_token)
    if not token or token.revoked:
        return None
    _end_family(db, token)
    return token.user_id


def _unverified(user: User | None) -> User | None:
    return user if user and not user.is_verified else None


def verify_email(db: Session, payload: VerifyEmailRequest) -> User:
    """Somebody else may have registered this address as well, with a password of their own.

    Only its owner has the code, so the password that comes with the code is the right one.
    """
    password_hash = new_password_hash(payload.password)
    user = _unverified(_account(db, payload.email))
    if not verify_email_code(db, user, payload.code):
        raise HTTPException(
            status_code=400, detail="Invalid or expired verification code"
        )
    user.password_hash = password_hash
    user.name = payload.name or user.name
    return user


def resend_verification(db: Session, email: str, later: Callable) -> None:
    create_email_code(db, _unverified(_account(db, email)), later)


def forgot_password(db: Session, email: str, later: Callable) -> None:
    user = _account(db, email)
    create_reset_link(db, user if user and user.is_active else None, later)


def reset_password(db: Session, token: str, new_password: str, later: Callable) -> User:
    password_hash = new_password_hash(new_password)
    user = use_reset_link(db, token)
    if not user:
        raise HTTPException(status_code=400, detail=RESET_LINK_INVALID)
    set_password(db, user, password_hash, later)
    return user


def set_password(db: Session, user: User, password_hash: str, later: Callable) -> None:
    """Every login ends, and the owner is told."""
    user.password_hash = password_hash
    end_logins(db, user)
    forget_wrong_passwords(user.email)
    later(emit_password_changed, user.email)


def seed_admin(db: Session) -> None:
    """The first administrator. One that exists stays as the other administrators left it."""
    if _account(db, settings.ADMIN_EMAIL):
        return
    db.add(
        User(
            name=settings.ADMIN_NAME,
            email=settings.ADMIN_EMAIL.lower(),
            password_hash=hash_password(settings.ADMIN_PASSWORD),
            role=UserRole.ADMIN,
            is_active=True,
            is_verified=True,
        )
    )


def restore_admin(db: Session) -> None:
    """Give the configured administrator all rights again."""
    seed_admin(db)
    db.flush()
    admin = _account(db, settings.ADMIN_EMAIL)
    end_logins(db, admin)
    admin.role = UserRole.ADMIN
    admin.is_verified = True
    admin.is_active = True
