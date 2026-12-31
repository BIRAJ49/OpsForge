import re
from functools import lru_cache
from pathlib import Path


# Formats that are secrets wherever they appear, including tests and docs.
HIGH_CONFIDENCE_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"gh[pousr]_\w{20,}", re.ASCII),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
# Both patterns start at a fixed word instead of the name before it, so that the time
# grows only with the length of a line.
SECRET_ASSIGNMENT = re.compile(
    r"""(?i)(?:secret|secret_?key|password|passwd|api_?key|access_?key|private_?key|token)\d*["']?"""
    r"""\s*[:=]\s*(?:(?P<quote>["'])(?P<quoted>[^"'\n]+)(?P=quote)|(?P<bare>[^"'\s,;#)]+))"""
)
CREDENTIAL_URL = re.compile(
    r"""(?i)(?<=[a-z0-9+.-])://[^\s:/@'"]+:(?P<value>[^\s@'"/]+)@"""
)
SENSITIVE_FILE_NAMES = {
    ".env",
    ".env.local",
    ".env.production",
    ".env.prod",
    ".env.development",
}
CONFIG_SUFFIXES = {
    "",
    ".cfg",
    ".conf",
    ".env",
    ".ini",
    ".json",
    ".properties",
    ".toml",
    ".yaml",
    ".yml",
}
DOC_SUFFIXES = {".md", ".rst", ".adoc"}
LOCKFILE_NAMES = {
    "package-lock.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
}
MASK = "********"
PLACEHOLDER_HINTS = (
    "replace",
    "your",
    "change",
    "example",
    "placeholder",
    "dummy",
    "sample",
    "xxx",
    "todo",
    "redacted",
    MASK,
)
PLACEHOLDER_PREFIXES = ("$", "<", "{{", "%(", "*")
NON_SECRET_VALUES = {"none", "null", "nil", "true", "false", "undefined", "required"}
MIN_SECRET_LENGTH = 6


def mask_secret_value(line: str) -> str:
    if "=" in line:
        key, _value = line.split("=", 1)
        return f"{key}={MASK}"
    if ":" in line:
        key, _value = line.split(":", 1)
        return f"{key}: {MASK}"
    return MASK


def is_placeholder_value(value: str, min_length: int = MIN_SECRET_LENGTH) -> bool:
    lowered = value.strip().strip("\"'").lower()
    return (
        len(lowered) < min_length
        or lowered in NON_SECRET_VALUES
        or lowered == "password"
        or lowered.startswith(PLACEHOLDER_PREFIXES)
        or any(hint in lowered for hint in PLACEHOLDER_HINTS)
    )


def _is_test_file(path: Path) -> bool:
    name = path.name.lower()
    return (
        any(part in {"test", "tests", "__tests__", "spec"} for part in path.parts)
        or name == "tests.py"
        or name.startswith("test_")
        or name.endswith(
            (
                "_test.py",
                ".test.js",
                ".test.ts",
                ".test.jsx",
                ".test.tsx",
                ".spec.js",
                ".spec.ts",
            )
        )
    )


def _is_sensitive_file(path: Path) -> bool:
    return path.name.lower() in SENSITIVE_FILE_NAMES or path.suffix == ".pem"


@lru_cache(maxsize=256)
def _file_rules(file_path: str) -> tuple[bool, bool]:
    """Whether named values in this file count as secrets, and whether it is configuration."""
    path = Path(file_path)
    suffix = path.suffix.lower()
    checks_names = not (
        _is_test_file(path) or suffix in DOC_SUFFIXES or path.name in LOCKFILE_NAMES
    )
    is_config = suffix in CONFIG_SUFFIXES or path.name.lower().startswith(".env")
    return checks_names, is_config


def line_has_secret(line: str, file_path: str = "") -> bool:
    if not line:
        return False
    if any(pattern.search(line) for pattern in HIGH_CONFIDENCE_PATTERNS):
        return True
    checks_names, is_config = _file_rules(file_path)
    if not checks_names:
        return False
    for match in CREDENTIAL_URL.finditer(line):
        if not is_placeholder_value(match["value"], min_length=1):
            return True
    for match in SECRET_ASSIGNMENT.finditer(line):
        if match["quote"]:
            value = match["quoted"]
        elif is_config:
            value = match["bare"]
        else:
            # In source code an unquoted value is an expression (a variable, call or type), not a secret.
            continue
        if not is_placeholder_value(value):
            return True
    return False


def scan_text_for_secrets(text: str, file_path: str = "") -> tuple[str, list[str]]:
    warnings: list[str] = []
    masked_lines: list[str] = []
    sensitive_file = _is_sensitive_file(Path(file_path))
    for line in text.splitlines():
        detected = sensitive_file or line_has_secret(line, file_path)
        if detected:
            masked_lines.append(mask_secret_value(line))
            warnings.append(
                f"Secret detected and masked in {file_path or 'project file'}"
            )
        else:
            masked_lines.append(line)
    return "\n".join(masked_lines), sorted(set(warnings))


def masked_env_vars(text: str, file_path: str) -> tuple[dict[str, str], list[str]]:
    env: dict[str, str] = {}
    warnings: list[str] = []
    sensitive_file = _is_sensitive_file(Path(file_path))
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, _value = stripped.split("=", 1)
        # Values are never kept: env files are masked even when they only hold placeholders.
        env[key.strip()] = MASK
        if sensitive_file or line_has_secret(stripped, file_path):
            warnings.append(f"Secret detected and masked in {file_path}")
    return env, sorted(set(warnings))
