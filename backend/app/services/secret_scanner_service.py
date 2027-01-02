import re
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path


# Formats that are secrets wherever they appear, including tests and docs.
HIGH_CONFIDENCE_PATTERNS = [
    re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}"),
    re.compile(r"(?:gh[pousr]|github_pat)_\w{20,}", re.ASCII),
    re.compile(r"glpat-[\w-]{20,}", re.ASCII),
    # Model providers, such as OpenAI, Anthropic and OpenRouter.
    re.compile(
        r"(?<![\w-])sk-(?:(?:proj|ant|or|svcacct|admin)-[\w-]{20,}|\w{32,})", re.ASCII
    ),
    # Slack, and the address that lets anybody write into a channel.
    re.compile(r"xox[abeoprs]-[\w-]{10,}", re.ASCII),
    re.compile(r"hooks\.slack\.com/services/[\w/]+", re.ASCII),
    # Stripe, Google, npm, SendGrid, Telegram and age.
    re.compile(r"[rs]k_(?:live|test)_\w{16,}", re.ASCII),
    re.compile(r"AIza[\w-]{35}", re.ASCII),
    re.compile(r"npm_[A-Za-z0-9]{36}"),
    re.compile(r"(?<![\w-])SG\.[\w-]{16,64}\.[\w-]{16,}", re.ASCII),
    re.compile(r"(?<!\d)\d{8,10}:AA[\w-]{33}", re.ASCII),
    re.compile(r"AGE-SECRET-KEY-1[0-9A-Z]{50,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]
# The last part of a name that holds a secret, such as DB_PASSWORD or JWT_SIGNING_KEY.
# A plain `pass`, `pwd` or `key` is too common: tests pass, and PWD is a folder.
SECRET_NAME = (
    r"(?:secret|secret[_-]?key(?:_base)?|password|passwd|passphrase|(?<=[_-])(?:pass|pwd)|(?<=;)pwd"
    r"|(?:api|app|access|private|signing|encryption|master|auth|jwt|hmac)[_-]?key|token)"
)
# Both patterns start at a fixed word instead of the name before it, so that the time
# grows only with the length of a line.
SECRET_ASSIGNMENT = re.compile(
    rf"""(?i){SECRET_NAME}\d*["']?"""
    r"""\s*[:=]\s*(?:(?P<quote>["'])(?P<quoted>[^"'\n]+)(?P=quote)|(?P<bare>[^"'\s,;#)]+))"""
)
CREDENTIAL_URL = re.compile(
    r"""(?i)(?<=[a-z0-9+.-])://[^\s:/@'"]*:(?P<value>[^\s@'"/]+)@"""
)
# The value that source code takes when the environment has none.
ENV_DEFAULT = re.compile(
    rf"""(?i)(?:getenv|environ\.get|config)\(\s*["']\w*?{SECRET_NAME}["']\s*,\s*"""
    r"""(?P<quote>["'])(?P<value>[^"'\n]+)(?P=quote)"""
)
# The form of Kubernetes and of cloud services: a name, and its value in the next place.
NAMED_VALUE = re.compile(
    rf"""(?i)\bname["']?\s*[:=]\s*["']?[\w.-]*?{SECRET_NAME}\d*["']?[\s,]*["']?value["']?\s*[:=]\s*"""
    r"""(?P<value>"[^"\n]+"|'[^'\n]+'|[^"'\s,}]+)"""
)
ENV_NAME = re.compile(r"(?:export\s+)?([A-Za-z_]\w*)\s*", re.ASCII)
PEM_START, PEM_END = "-----BEGIN ", "-----END "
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
    default = ENV_DEFAULT.search(line)
    if default and not is_placeholder_value(default["value"]):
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


def value_after_name(previous: str, line: str) -> int | None:
    """Where a value starts in a line, when the line before gives the name of a secret."""
    if "value" not in line.lower():
        return None
    first = len(previous) + 1
    for match in NAMED_VALUE.finditer(f"{previous}\n{line}"):
        if match.start("value") >= first:
            return match.start("value") - first
    return None


def _is_value_of_secret(previous: str, line: str, file_path: str) -> bool:
    start = value_after_name(previous, line)
    if start is None or not _file_rules(file_path)[0]:
        return False
    return not is_placeholder_value(line[start:])


def scan_text_for_secrets(text: str, file_path: str = "") -> tuple[str, list[str]]:
    warnings: list[str] = []
    masked_lines: list[str] = []
    sensitive_file = _is_sensitive_file(Path(file_path))
    previous = ""
    for line in text.splitlines():
        detected = (
            sensitive_file
            or line_has_secret(line, file_path)
            or _is_value_of_secret(previous, line, file_path)
        )
        previous = line
        if detected:
            masked_lines.append(mask_secret_value(line))
            warnings.append(
                f"Secret detected and masked in {file_path or 'project file'}"
            )
        else:
            masked_lines.append(line)
    return "\n".join(masked_lines), sorted(set(warnings))


def _end_of_value(value: str) -> str | None:
    """What a later line has to contain when this value goes on over several lines."""
    if PEM_START in value:
        return None if PEM_END in value else PEM_END
    quote = value[:1]
    return quote if quote in ("'", '"') and quote not in value[1:] else None


def _env_entries(text: str) -> Iterator[tuple[str, str]]:
    """The names of an env file with their lines. Lines inside a value are no names."""
    lines = text.splitlines()
    last = {
        end: max((at for at, line in enumerate(lines) if end in line), default=-1)
        for end in ("'", '"', PEM_END)
    }
    inside = None
    for at, line in enumerate(lines):
        if inside:
            inside = None if inside in line else inside
            continue
        name, equals, value = line.partition("=")
        known = ENV_NAME.fullmatch(name.strip())
        if not equals or not known:
            continue
        yield known[1], line
        end = _end_of_value(value.strip())
        # A quote that nobody closes belongs to this line alone.
        inside = end if end and last[end] > at else None


def masked_env_vars(text: str, file_path: str) -> tuple[dict[str, str], list[str]]:
    env: dict[str, str] = {}
    warnings: list[str] = []
    sensitive_file = _is_sensitive_file(Path(file_path))
    for name, line in _env_entries(text):
        # Values are never kept: env files are masked even when they only hold placeholders.
        env[name] = MASK
        if sensitive_file or line_has_secret(line.strip(), file_path):
            warnings.append(f"Secret detected and masked in {file_path}")
    return env, sorted(set(warnings))
