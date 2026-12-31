"""Redact whole telemetry lines that may contain credentials before returning them."""

import re

SENSITIVE = re.compile(
    r"authorization|set-cookie|cookie:|bearer\s+|(?:password|secret|token|api[_-]?key|"
    r"database_url|redis_url|aws_access_key_id|aws_secret_access_key|code)[\x22\x27\s]*[:=]|"
    r"\w://[^/\s:]+:[^/\s]+@|-----BEGIN [\w ]*PRIVATE KEY",
    re.IGNORECASE,
)


def public_telemetry(text: str) -> str:
    return "\n".join(
        "[REDACTED]" if SENSITIVE.search(line) else line for line in text.split("\n")
    )
