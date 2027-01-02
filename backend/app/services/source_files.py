"""Read the files of a repository that somebody uploaded, within limits."""

import json
import re
import tomllib
from pathlib import Path

LONGEST_LINE = 400
FOLDER = re.compile(r"[\w@.-]+(?:/[\w@.-]+)*", re.ASCII)
# Python reads JSON with one call inside the other, and the stack of a thread is small.
DEEPEST_JSON = 100
JSON_PIECE = re.compile(r'"(?:[^"\\]|\\.)*+(?:"|(?:\\?\Z))|[\[\]{}]', re.DOTALL)
# Half of a character and NUL. No database can save them.
UNSAVABLE = re.compile(r"\\u(?:0000|[dD][89a-fA-F])")
TOML_NUL = re.compile(r"\\(?:u0000|U00000000)")
# Python keeps every beginning of such a key, so one long key fills the memory.
TOML_NAME = r"""(?:[\w-]++|"(?:[^"\\\n]|\\.)*+"|'[^'\n]*+')"""
LONG_TOML_KEY = re.compile(
    rf"(?<![\w\\-]){TOML_NAME}(?:[ \t]*+\.[ \t]*+{TOML_NAME}){{20}}", re.ASCII
)


def safe_read_text(path: Path, limit: int = 300_000) -> str:
    if path.stat().st_size > limit:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore").replace("\0", "")
    except OSError:
        return ""


def short_lines(text: str) -> str:
    """The text for a search that would take very long on one endless line."""
    return "\n".join(line[:LONGEST_LINE] for line in text.splitlines())


def _is_too_deep(text: str) -> bool:
    depth = 0
    for piece in JSON_PIECE.finditer(text):
        if piece[0] in ("[", "{"):
            depth += 1
        elif piece[0] in ("]", "}"):
            depth -= 1
        if depth > DEEPEST_JSON:
            return True
    return False


def parse_json(text: str) -> object:
    """What is in a JSON file of a repository. ValueError when it cannot be used."""
    if _is_too_deep(text):
        raise ValueError("JSON is nested too deeply")
    data = json.loads(text)
    if UNSAVABLE.search(text):
        again = json.dumps(data, ensure_ascii=False)
        # This fails for half of a character, and not for an emoji.
        again.encode()
        # Two backslashes are one in the text, so they do not start a NUL.
        if r"\u0000" in again.replace(r"\\", ""):
            raise ValueError("JSON contains NUL")
    return data


def read_json(path: Path) -> dict:
    try:
        data = parse_json(safe_read_text(path))
    except (ValueError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


def read_toml(path: Path) -> dict:
    text = safe_read_text(path)
    if LONG_TOML_KEY.search(text) or TOML_NUL.search(text):
        return {}
    try:
        return tomllib.loads(text)
    except (ValueError, RecursionError):
        return {}


def child(data: object, *names: str) -> object:
    """A value deep inside a JSON file, or None when the file looks different."""
    for name in names:
        if not isinstance(data, dict):
            return None
        data = data.get(name)
    return data


def is_plain_folder(value: object) -> bool:
    """Whether a folder name from a repository can go into a command as it is."""
    return (
        isinstance(value, str)
        and FOLDER.fullmatch(value) is not None
        and ".." not in value.split("/")
        and not value.startswith("-")
    )


def is_test_path(path: Path) -> bool:
    return (
        any(part in {"test", "tests", "__tests__"} for part in path.parts)
        or path.name.startswith("test_")
        or path.stem.endswith(("_test", ".test", ".spec"))
    )
