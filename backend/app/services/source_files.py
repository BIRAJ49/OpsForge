"""Read the files of a repository that somebody uploaded, within limits."""

import json
import re
from pathlib import Path

LONGEST_LINE = 400
FOLDER = re.compile(r"[\w@.-]+(?:/[\w@.-]+)*", re.ASCII)


def safe_read_text(path: Path, limit: int = 300_000) -> str:
    if path.stat().st_size > limit:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def short_lines(text: str) -> str:
    """The text for a search that would take very long on one endless line."""
    return "\n".join(line[:LONGEST_LINE] for line in text.splitlines())


def read_json(path: Path) -> dict:
    try:
        data = json.loads(safe_read_text(path))
    except (json.JSONDecodeError, OSError):
        return {}
    return data if isinstance(data, dict) else {}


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
