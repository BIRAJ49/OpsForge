"""Repositories with more than one backend.

The generated files are for one of them. Each gets a setup of its own, so that somebody can
use another one without uploading the repository again.
"""

import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import islice
from pathlib import Path

from app.services.compiled_app_service import SPRING
from app.services.source_files import is_test_path, read_json, safe_read_text
from app.services.stack_detector_service import (
    GO,
    GO_MAIN_FUNCTION,
    JAVA,
    JAVA_MARKERS,
    MANAGE_PY,
    MAX_SOURCE_FILES,
    NODE,
    NODE_SERVERS,
    PREFERRED_BACKEND_DIRS,
    PYTHON,
    PYTHON_MANIFESTS,
    SOURCE_FILE_LIMIT,
    detect_project,
    list_files,
    lists_python_packages,
    python_dependency_text,
)
from app.services.workspace_service import PACKAGE_JSON

MAX_BACKENDS = 8
# An app in one of these folders is there to be read, or helps with the work on another one.
HELPER_FOLDERS = {
    "demo",
    "demos",
    "docs",
    "e2e",
    "example",
    "examples",
    "fixtures",
    "mock",
    "mocks",
    "sample",
    "samples",
    "scripts",
    "tools",
}
PYTHON_FRAMEWORK = re.compile(r"(?<![\w-])(?:fastapi|flask|django)", re.IGNORECASE)
PYTHON_APP = re.compile(r"\b(?:FastAPI|Flask)\(")
NODE_SUFFIXES = {".js", ".ts", ".mjs", ".cjs"}
GO_SERVES = re.compile(r"\bListenAndServe|\.(?:Run|Listen|Start|Serve)\(")


@dataclass(frozen=True)
class Backend:
    kind: str
    directory: Path


@dataclass(frozen=True)
class Detection:
    found: dict
    # The files that belong to another backend of the repository.
    left_out: frozenset[Path] = frozenset()


def detect_apps(root: Path) -> list[Detection]:
    """One result for each backend of a repository. The first is the one to start with."""
    first = detect_project(root)
    used = None if first["backend_path"] is None else root / first["backend_path"]
    page = None if first["frontend_path"] is None else root / first["frontend_path"]
    files = list_files(root)
    backends = _find_backends(root, files, used, page)
    if not backends or [backend.directory for backend in backends] == [used]:
        return [Detection(first)]
    folders = {backend.directory for backend in backends}
    return [
        _detect_one(root, files, backend, folders, page)
        for backend in backends[:MAX_BACKENDS]
    ]


def _detect_one(
    root: Path,
    files: list[Path],
    backend: Backend,
    folders: set[Path],
    page: Path | None,
) -> Detection:
    kept = {backend.directory, page}
    owners = _by_owner(files, folders | {page})
    left_out = frozenset(
        path for folder in folders - kept for path in owners.get(folder, ())
    )
    own = [path for path in files if path not in left_out]
    only = (backend.kind, backend.directory)
    return Detection(detect_project(root, own, only), left_out)


def _by_owner(files: list[Path], folders: set[Path | None]) -> dict[Path, list[Path]]:
    """The files of each folder, without those of another one inside it."""
    owned = defaultdict(list)
    for path in files:
        owner = next((folder for folder in path.parents if folder in folders), None)
        if owner is not None:
            owned[owner].append(path)
    return owned


def _find_backends(
    root: Path, files: list[Path], used: Path | None, page: Path | None
) -> list[Backend]:
    """The backends with everything they need, the one that OpsForge suggests first."""
    possible = [
        backend
        for backend in _with_framework(root, files)
        # A page with a server of its own is the frontend.
        if backend.directory in (used, root) or backend.directory != page
    ]
    if [backend.directory for backend in possible] == [used]:
        return possible
    owned = _by_owner(files, {backend.directory for backend in possible})
    backends = [
        backend
        for backend in possible
        if _is_server(backend, owned.get(backend.directory, []))
    ]
    kinds = {backend.kind for backend in backends if backend.directory == used}

    def rank(backend: Backend) -> tuple:
        folder = backend.directory.relative_to(root)
        # Pages talk to the gateway, and the gateway talks to the other services.
        preferred = "gateway" in folder.name or any(
            part in PREFERRED_BACKEND_DIRS for part in folder.parts
        )
        other_kind = bool(kinds) and backend.kind not in kinds
        return other_kind, not preferred, len(folder.parts), folder.as_posix()

    return sorted(backends, key=rank)


def _with_framework(root: Path, files: list[Path]) -> list[Backend]:
    """The folders that install a framework OpsForge has a template for."""
    named = defaultdict(set)
    for path in files:
        folder = path.parent.relative_to(root)
        if not HELPER_FOLDERS & set(folder.parts) and not is_test_path(folder):
            named[path.name].add(path.parent)
    found = {
        Backend(NODE, folder)
        for folder in named[PACKAGE_JSON]
        if _depends_on_server(folder)
    }
    python = {folder for name in PYTHON_MANIFESTS for folder in named[name]}
    found |= {
        Backend(PYTHON, folder)
        for folder in python
        if lists_python_packages(folder)
        and PYTHON_FRAMEWORK.search(python_dependency_text(root, folder))
    }
    java = {folder for name in JAVA_MARKERS for folder in named[name]}
    # The build in the outermost folder includes the modules inside it.
    found |= {
        Backend(JAVA, folder) for folder in java if not java & set(folder.parents)
    }
    found |= {Backend(GO, folder) for folder in named["go.mod"]}
    return list(found)


def _depends_on_server(folder: Path) -> bool:
    dependencies = read_json(folder / PACKAGE_JSON).get("dependencies")
    if not isinstance(dependencies, dict) or "next" in dependencies:
        return False
    return any(name in dependencies for name in NODE_SERVERS)


def _is_server(backend: Backend, files: list[Path]) -> bool:
    """Whether this is a program of its own and not a package that others use."""
    if backend.kind == NODE:
        scripts = read_json(backend.directory / PACKAGE_JSON).get("scripts")
        starts = isinstance(scripts, dict) and "start" in scripts
        return starts or any(".listen(" in text for text in _code(files, NODE_SUFFIXES))
    if backend.kind == PYTHON:
        return any(path.name == MANAGE_PY for path in files) or any(
            PYTHON_APP.search(text) for text in _code(files, {".py"})
        )
    if backend.kind == JAVA:
        builds = [path for path in files if path.name in JAVA_MARKERS]
        return any(SPRING in safe_read_text(path) for path in builds)
    code = "\n".join(_code(files, {".go"}))
    return bool(GO_MAIN_FUNCTION.search(code) and GO_SERVES.search(code))


def _code(files: list[Path], suffixes: set[str]) -> Iterable[str]:
    paths = (path for path in files if path.suffix in suffixes)
    for path in islice(paths, MAX_SOURCE_FILES):
        if not is_test_path(path.relative_to(path.parents[1])):
            yield safe_read_text(path, SOURCE_FILE_LIMIT)
