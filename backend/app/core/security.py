import hmac
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import jwt
from fastapi import HTTPException
from jwt import PyJWTError
from passlib.context import CryptContext

from app.core.common_passwords import COMMON_PASSWORDS
from app.core.config import settings

if TYPE_CHECKING:
    from app.models.user import User

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def new_password_hash(password: str) -> str:
    """For a password that somebody just chose."""
    if password.lower() in COMMON_PASSWORDS:
        raise HTTPException(400, "Password is too common")
    return hash_password(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    """Without a hash the answer is no, and it takes as long as with one."""
    if password_hash is None:
        return pwd_context.dummy_verify()
    return pwd_context.verify(password, password_hash)


def password_mark(password_hash: str) -> str:
    """Changes with the password, and tells nothing about it."""
    key = settings.JWT_SECRET_KEY.encode()
    return hmac.new(key, password_hash.encode(), "sha256").hexdigest()[:32]


def create_access_token(user: "User", expires_delta: timedelta | None = None) -> str:
    expires = datetime.now(UTC) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload: dict[str, Any] = {
        "sub": str(user.id),
        "role": user.role.value,
        "password": password_mark(user.password_hash),
        "exp": expires,
        "type": "access",
    }
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def made_with_current_password(payload: dict[str, Any], user: "User") -> bool:
    """A new password ends every login from before it."""
    mark = str(payload.get("password"))
    return hmac.compare_digest(mark, password_mark(user.password_hash))


def decode_token(token: str) -> dict[str, Any] | None:
    try:
        return jwt.decode(
            token, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except PyJWTError:
        return None
