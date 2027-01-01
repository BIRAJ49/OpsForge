"""The public variables of a page: which of them hold the address of its backend."""

import re
from pathlib import Path

from app.services.source_files import safe_read_text

PUBLIC_ENV_PREFIXES = ("VITE_", "REACT_APP_", "NEXT_PUBLIC_", "VUE_APP_")
API_WORDS = ("API", "BACKEND", "SERVER")
ADDRESS_ENDINGS = (
    "URL",
    "URI",
    "BASE",
    "HOST",
    "ORIGIN",
    "ROOT",
    "ENDPOINT",
    "ADDRESS",
)
# An address as well, although the name has none of these endings.
BARE_API_NAMES = {
    "API",
    "APP_API",
    "BASE_API",
    "APP_BASE_API",
    "BACKEND",
    "BACKEND_API",
}
# The build of a page reads its values from these files.
BUILD_ENV_FILES = (".env", ".env.production")
EXAMPLE_ENV_FILES = (".env.development", ".env", ".env.example", ".env.sample")
ENV_LINE = re.compile(r"^(?:export )?([A-Z][A-Z0-9_]{0,99})=(.{1,300})$", re.MULTILINE)
CODE_DEFAULT = re.compile(
    r"\.env\.([A-Z][A-Z0-9_]{0,99})\s{0,9}(?:\|\||\?\?)\s{0,9}(['\"`])([^'\"`\n]{1,300})\2"
)
ADDRESS = re.compile(r"(?:https?:)?(//[^/\s?#]{1,200})?(/[\w./~-]*)?", re.ASCII)
PATH = re.compile(r"/[\w./~-]*", re.ASCII)
LOCAL_NAMES = {"127.0.0.1", "0.0.0.0", "[::1]"}


def is_api_address(name: str) -> bool:
    """Whether a public variable holds the address of the backend, and not a key."""
    for prefix in PUBLIC_ENV_PREFIXES:
        name = name.removeprefix(prefix)
    return name in BARE_API_NAMES or (
        name.endswith(ADDRESS_ENDINGS) and any(word in name for word in API_WORDS)
    )


def is_local(host: str | None) -> bool:
    """Whether `//host:port` is this computer, or the name of a container."""
    address = (host or "").removeprefix("//")
    name = address if address.startswith("[") else address.partition(":")[0]
    return name.partition("]:")[0] in LOCAL_NAMES or "." not in name


def describe_variables(directory: Path, names: list[str], sources: list[str]) -> dict:
    """The variables that have a value already, and the path behind each address."""
    given = {name for name, _ in _env_values(directory, BUILD_ENV_FILES)}
    values = _env_values(directory, EXAMPLE_ENV_FILES) + [
        (name, text)
        for source in sources
        for name, _, text in CODE_DEFAULT.findall(source)
    ]
    found = {
        "build_env_given": sorted(given & set(names)),
        "build_addresses": _addresses(
            [(name, text) for name, text in values if name in names]
        ),
    }
    return {key: value for key, value in found.items() if value}


def _env_values(directory: Path, files: tuple[str, ...]) -> list[tuple[str, str]]:
    return [
        value
        for name in files
        if (directory / name).is_file()
        for value in ENV_LINE.findall(safe_read_text(directory / name))
    ]


def _addresses(values: list[tuple[str, str]]) -> dict[str, dict]:
    """A page can expect more than the server, as in `http://localhost:5000/api`."""
    local: dict[str, dict] = {}
    remote: dict[str, dict] = {}
    for name, text in values:
        host, path = ADDRESS.match(text.strip().strip("'\"")).groups()
        if path and is_api_address(name):
            known = local if is_local(host) else remote
            known.setdefault(name, {"path": path, "relative": host is None})
    return remote | local


def build_address(name: str, server: str, profile: dict, *, proxied: bool) -> str:
    """What the page is built with, so that it finds the backend at this address."""
    known = (profile.get("build_addresses") or {}).get(name) or {}
    path = str(known.get("path") or "")
    if not PATH.fullmatch(path):
        return server
    return path if known.get("relative") and proxied else f"{server}{path}"
