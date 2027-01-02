"""What the files of a repository say, without the database and without the settings.

Nobody knows what is in the files, and reading them can take long or need much memory. So
the server starts this as a program of its own, with limits for both:

    python -m app.services.code_reader <folder>
"""

import json
import os
import sys
from pathlib import Path

from app.services.backend_choice_service import detect_apps
from app.services.secret_scanner_service import masked_env_vars, scan_text_for_secrets
from app.services.source_files import safe_read_text
from app.services.stack_detector_service import is_ignored_path

MAX_SCANNED_FILE_BYTES = 300_000
MAX_VARIABLES = 300
LONGEST_VARIABLE = 100
MAX_WARNINGS = 200
MAX_IMPORTANT_FILES = 200
LONGEST_PATH = 500
LONGEST_RESULT = 1_000_000
MEMORY_BYTES = 300 * 1024 * 1024
TOO_LARGE = 3
IMPORTANT_NAMES = {
    "package.json",
    "requirements.txt",
    "pyproject.toml",
    "Dockerfile",
    "docker-compose.yml",
    ".env",
    "vite.config.js",
    "main.py",
    "app.py",
}
IMPORTANT_PREFIXES = (".github/workflows/", "k8s/", "helm/", "terraform/", "argocd/")


class _Notes:
    """What was found in single files."""

    def __init__(self) -> None:
        self.variables: dict[Path, dict[str, str]] = {}
        self.warnings: set[str] = set()
        self.important: list[str] = []

    def add_variables(self, path: Path, rel: str, text: str) -> None:
        found, warnings = masked_env_vars(text, rel)
        room = MAX_VARIABLES - sum(len(names) for names in self.variables.values())
        names = [name for name in found if len(name) <= LONGEST_VARIABLE]
        self.variables[path] = {name: found[name] for name in names[: max(room, 0)]}
        self.warnings.update(warnings)

    def variables_without(self, left_out: frozenset[Path]) -> dict[str, str]:
        return {
            name: value
            for path, names in self.variables.items()
            if path not in left_out
            for name, value in names.items()
        }


def _read_file(root: Path, path: Path, notes: _Notes) -> None:
    if not path.is_file() or is_ignored_path(path.relative_to(root)):
        return
    size = path.stat().st_size
    if size > MAX_SCANNED_FILE_BYTES:
        return
    rel = path.relative_to(root).as_posix()
    text = safe_read_text(path)
    if (not text and size) or len(rel) > LONGEST_PATH:
        return
    _masked, found = scan_text_for_secrets(text, rel)
    notes.warnings.update(found)
    name = path.name.lower()
    if name.startswith(".env") or name.endswith(".env"):
        notes.add_variables(path, rel, text)
    if path.name in IMPORTANT_NAMES or rel.startswith(IMPORTANT_PREFIXES):
        notes.important.append(rel)


def describe_code(root: Path) -> dict:
    """One result for each backend, and what the files have in common."""
    detections = detect_apps(root)
    notes = _Notes()
    for path in root.rglob("*"):
        _read_file(root, path, notes)
    return {
        "apps": [
            {"found": app.found, "variables": notes.variables_without(app.left_out)}
            for app in detections
        ],
        "variables": notes.variables_without(frozenset()),
        "warnings": sorted(notes.warnings)[:MAX_WARNINGS],
        "important": sorted(notes.important)[:MAX_IMPORTANT_FILES],
    }


def _limit_memory() -> None:
    # The server and its other requests come first.
    os.nice(5)
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))


def main(folder: str) -> int:
    _limit_memory()
    try:
        result = json.dumps(describe_code(Path(folder)))
    except MemoryError:
        return TOO_LARGE
    if len(result) > LONGEST_RESULT:
        return TOO_LARGE
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
