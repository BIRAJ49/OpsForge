"""Encrypt integration secrets before they are written to the database."""

import base64

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import Text
from sqlalchemy.types import TypeDecorator

from app.core.config import settings
from app.core.logging import log_failure

PREFIX = "enc:v1:"


def _cipher() -> Fernet:
    # The key is derived, so it never equals JWT_SECRET_KEY and never sits in the database.
    derivation = HKDF(
        algorithm=SHA256(),
        length=32,
        salt=None,
        info=b"opsforge integration secrets v1",
    )
    key = derivation.derive(settings.JWT_SECRET_KEY.encode())
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt(value: str) -> str:
    return PREFIX + _cipher().encrypt(value.encode()).decode()


def decrypt(stored: str) -> str | None:
    if not stored.startswith(PREFIX):
        # Written by an earlier release while the update was rolling out.
        return stored
    try:
        return _cipher().decrypt(stored.removeprefix(PREFIX)).decode()
    except InvalidToken as exc:
        # JWT_SECRET_KEY has changed. Without a secret the account has to be connected again.
        log_failure("Integration secret could not be decrypted", exc)
        return None


class EncryptedText(TypeDecorator):
    """Text that is readable in the application but not in the database."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return None if value is None else encrypt(value)

    def process_result_value(self, value, dialect):
        return None if value is None else decrypt(value)
