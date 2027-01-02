import secrets
import string
from hashlib import sha256


def generate_code(length: int = 6) -> str:
    return "".join(secrets.choice(string.digits) for _ in range(length))


def generate_link_token() -> str:
    return secrets.token_urlsafe(32)


def generate_refresh_token() -> str:
    return secrets.token_urlsafe(48)


def token_digest(token: str) -> str:
    """What is saved of a long random token. Nobody can find the token from it."""
    return sha256(token.encode()).hexdigest()
