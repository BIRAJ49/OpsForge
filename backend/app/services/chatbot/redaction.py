"""Pure secret-screening helpers shared by runtime and offline tooling."""

import re

from app.services.secret_scanner_service import (
    CREDENTIAL_URL,
    HIGH_CONFIDENCE_PATTERNS,
    SECRET_ASSIGNMENT,
)

REDACTED = "[REDACTED]"
_BEARER = re.compile(r"(?i)\b(?:Bearer|Basic)\s+[^\s,;\"']+")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b")
_PEM = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"
)
_UNTERMINATED_PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*")
_SECRET_STRUCTURE = re.compile(
    r"(?im)(?:^\s*|[,{]\s*)['\"]?(?:kind['\"]?\s*:\s*['\"]?Secret\b|stringData\s*:|"
    r"(?:[\w.-]*(?:password|secret|token|private[_-]?key|api[_-]?key))\s*:\s*[|>])"
)


def redact(value: str) -> str:
    """Best-effort defense; arbitrary secrets cannot be perfectly detected."""
    value = _PEM.sub(REDACTED, value)
    value = _UNTERMINATED_PEM.sub(REDACTED, value)
    for pattern in HIGH_CONFIDENCE_PATTERNS:
        value = pattern.sub(REDACTED, value)
    value = _BEARER.sub(REDACTED, value)
    value = _JWT.sub(REDACTED, value)
    value = CREDENTIAL_URL.sub(REDACTED, value)
    value = SECRET_ASSIGNMENT.sub(REDACTED, value)
    return value
