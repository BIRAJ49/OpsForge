from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import create_access_token, hash_password, verify_password
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.schemas.auth import RegisterRequest, VerifyEmailRequest
from app.services.email_service import (
    create_email_code,
    create_reset_code,
    verify_email_code,
    verify_reset_code,
)
from app.utils.token import generate_refresh_token

RESET_CODE_INVALID = "Invalid or expired reset code"


def _hash_token(token: str) -> str:
    return sha256(token.encode()).hexdigest()


def create_token_pair(db: Session, user: User) -> dict:
    access_token = create_access_token(str(user.id), user.role.value)
    refresh_token = generate_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=_hash_token(refresh_token),
            expires_at=datetime.now(UTC)
            + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        )
    )
    return {
        "access_token": access_token,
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
    password_hash = hash_password(payload.password)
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


def login(db: Session, email: str, password: str) -> tuple[User, dict]:
    user = _account(db, email)
    if not verify_password(password, user and user.password_hash):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if not user.is_active:
        raise HTTPException(status_code=403, detail="User is disabled")
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Email verification required")
    return user, create_token_pair(db, user)


def refresh(db: Session, refresh_token: str) -> tuple[User, dict]:
    token = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == _hash_token(refresh_token),
            RefreshToken.revoked.is_(False),
        )
    )
    if not token or token.expires_at.replace(tzinfo=UTC) < datetime.now(UTC):
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    user = db.get(User, token.user_id)
    if not user or not user.is_active or not user.is_verified:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    token.revoked = True
    return user, create_token_pair(db, user)


def logout(db: Session, refresh_token: str) -> None:
    token = db.scalar(
        select(RefreshToken).where(
            RefreshToken.token_hash == _hash_token(refresh_token)
        )
    )
    if token:
        token.revoked = True


def _unverified(user: User | None) -> User | None:
    return user if user and not user.is_verified else None


def verify_email(db: Session, payload: VerifyEmailRequest) -> User:
    """Somebody else may have registered this address as well, with a password of their own.

    Only its owner has the code, so the password that comes with the code is the right one.
    """
    password_hash = hash_password(payload.password)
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
    create_reset_code(db, user if user and user.is_active else None, later)


def reset_password(db: Session, email: str, code: str, new_password: str) -> User:
    user = _account(db, email)
    reset_token = verify_reset_code(db, user, code)
    if not reset_token:
        raise HTTPException(status_code=400, detail=RESET_CODE_INVALID)
    reset_token.used = True
    user.password_hash = hash_password(new_password)
    end_logins(db, user)
    return user


def verify_password_reset_code(db: Session, email: str, code: str) -> User:
    user = _account(db, email)
    if not verify_reset_code(db, user, code):
        raise HTTPException(status_code=400, detail=RESET_CODE_INVALID)
    return user


def seed_admin(db: Session) -> None:
    admin = _account(db, settings.ADMIN_EMAIL)
    if admin:
        admin.name = settings.ADMIN_NAME
        if admin.role != UserRole.ADMIN:
            admin.role = UserRole.ADMIN
        admin.is_verified = True
        admin.is_active = True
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
