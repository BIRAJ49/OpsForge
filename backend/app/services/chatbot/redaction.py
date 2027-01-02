"""Pure secret-screening helpers shared by runtime and offline tooling."""

import re

from app.core.telemetry import public_telemetry
from app.services.secret_scanner_service import (
    CREDENTIAL_URL,
    HIGH_CONFIDENCE_PATTERNS,
    NAMED_VALUE,
    SECRET_ASSIGNMENT,
    value_after_name,
)

REDACTED = "[REDACTED]"
_BEARER = re.compile(r"(?i)\b(?:Bearer|Basic)\s+[^\s,;\"']+")
# The first group reads each word once, so a long one cannot be tried from every position.
_JWT = re.compile(r"(?<![\w-])(?>[\w-]*?\beyJ[\w-]+)\.[\w-]+\.[\w-]+\b", re.ASCII)
_PEM_START = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
_PEM_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")
# A password right behind the option -p, and one behind the user name of curl.
_MYSQL_PASSWORD = re.compile(
    r"(\b(?:mysql|mysqldump|mariadb)\b[^\n|;&]{0,200}?\s-p)(?!\d+:\d)\S+"
)
_CURL_PASSWORD = re.compile(
    r"(\bcurl\b[^\n|;&]{0,200}?\s(?:-u ?|--user[ =])[^\s:]+:)\S+"
)
_SECRET_STRUCTURE = re.compile(
    r"(?im)(?:^[^\S\n]*|[,{]\s*)['\"]?(?:kind['\"]?\s*:\s*['\"]?Secret\b|stringData\s*:|"
    r"(?:[\w.-]*(?:password|secret|token|private[_-]?key|api[_-]?key))\s*:\s*[|>])"
)


def _redact_private_keys(value: str) -> str:
    """Remove every private key. One without an end reaches to the end of the text."""
    parts = []
    position = 0
    while start := _PEM_START.search(value, position):
        parts += [value[position : start.start()], REDACTED]
        end = _PEM_END.search(value, start.end())
        position = end.end() if end else len(value)
    return "".join([*parts, value[position:]])


def redact(value: str) -> str:
    """Best-effort defense; arbitrary secrets cannot be perfectly detected."""
    value = _redact_private_keys(value)
    for pattern in HIGH_CONFIDENCE_PATTERNS:
        value = pattern.sub(REDACTED, value)
    value = _BEARER.sub(REDACTED, value)
    value = _JWT.sub(REDACTED, value)
    value = CREDENTIAL_URL.sub(REDACTED, value)
    value = SECRET_ASSIGNMENT.sub(REDACTED, value)
    value = NAMED_VALUE.sub(REDACTED, value)
    value = _MYSQL_PASSWORD.sub(rf"\1{REDACTED}", value)
    value = _CURL_PASSWORD.sub(rf"\1{REDACTED}", value)
    return value


_KEY_BODY = re.compile(r"\s*[A-Za-z0-9+/=]+\s*")

# Values that only have a name in front of them, not a recognizable form.
_NAMED_SECRET = re.compile(
    r"(?i)\b(?:(?:proxy-)?auth(?:orization)?|(?:set-)?cookie|client-key-data)"
    r"[\"']?\s*[:=].*"
)
_SENSITIVE_NAME = re.compile(
    r"(?i)(?:^\.env)|secret|credential|kubeconfig|id_rsa|dockerconfig"
    r"|(?:\.(?:pem|key|p12|pfx)$)"
)


def is_sensitive_file(name: str, content: str) -> bool:
    """Whether a file mostly exists to hold secrets, so that none of it should be read."""
    return bool(_SENSITIVE_NAME.search(name) or _SECRET_STRUCTURE.search(content))


def _mask_cut_key(lines: list[str]) -> None:
    """Hide the lines above the end of a key whose beginning is missing."""
    index = len(lines) - 1
    while index >= 0 and _KEY_BODY.fullmatch(lines[index]):
        lines[index] = REDACTED
        index -= 1


def mask_private_keys(lines: list[str]) -> list[str]:
    """Remove every line of a private key, because one alone does not look like it."""
    masked = []
    inside_key = False
    for line in lines:
        ends = bool(_PEM_END.search(line))
        if ends and not inside_key:
            _mask_cut_key(masked)
        private_key_line = inside_key or ends or bool(_PEM_START.search(line))
        inside_key = private_key_line and not ends
        masked.append(REDACTED if private_key_line else line)
    return masked


def mask_named_values(lines: list[str]) -> list[str]:
    """Remove a value when only the line before tells that it is a secret."""
    masked = []
    for previous, line in zip(["", *lines], lines):
        start = value_after_name(previous, line)
        masked.append(line if start is None else f"{line[:start]}{REDACTED}")
    return masked


def redact_line(line: str) -> str:
    """Best-effort redaction that leaves the rest of the line readable."""
    return _NAMED_SECRET.sub(REDACTED, redact(line))


def redact_log_messages(messages: list[str]) -> list[str]:
    """Best-effort whole-message redaction, including timestamp-separated PEM blocks."""
    sanitized = []
    for message, masked in zip(
        messages, mask_named_values(mask_private_keys(messages))
    ):
        sensitive = (
            masked != message
            or public_telemetry(message) != message
            or redact(message) != message
        )
        sanitized.append(REDACTED if sensitive else message)
    return sanitized
