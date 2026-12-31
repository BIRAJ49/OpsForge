"""Where a Python app has to be started from, and what its packages need."""

import re
import sys
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.services.source_files import (
    is_plain_folder,
    is_test_path,
    safe_read_text,
    short_lines,
)

REQUIREMENTS_TXT = "requirements.txt"
REQUIREMENTS_FOLDER = "requirements"
REQUIREMENTS_FILES = ("production.txt", "prod.txt", "base.txt")
MAX_REQUIREMENTS_FILES = 10
SOURCE_FOLDER = "src"
PREFERRED_APP_MODULES = ("main", "app", "api", "server", "asgi")
COMPILER = "build-essential"
# pip compiles these packages, because they have no ready-made version for Linux.
COMPILED_PACKAGES = (
    (re.compile(r"(?<![\w-])psycopg2(?![\w-])", re.I), (COMPILER, "libpq-dev")),
    (re.compile(r"(?<![\w-])psycopg\[c\]", re.I), (COMPILER, "libpq-dev")),
    (
        re.compile(r"(?<![\w-])mysqlclient(?![\w-])", re.I),
        (COMPILER, "default-libmysqlclient-dev", "pkg-config"),
    ),
)
INCLUDED_FILE = re.compile(
    r"^(?:-r|--requirement|-c|--constraint)[ =]\s{0,9}(\S{1,200})", re.M
)
NEEDS_SOURCE = re.compile(
    r"^(?:-r|--requirement|-c|--constraint|-e|--editable|\.)(?:[ =/\[]|$)", re.M
)
# A function that builds the app, but not one for Celery or for a command line.
FACTORY = r"(?:create|make|build|get|init)_(?!celery|cli)(?:\w{1,20}_)?(?:app|application|api)"
FACTORY_RESULT = re.compile(
    rf"^(\w{{1,40}})\s{{0,9}}=\s{{0,9}}(?:\w{{1,40}}\.)?{FACTORY}\(", re.M
)
FACTORY_FUNCTION = re.compile(rf"^def ({FACTORY})\(([^)]{{0,300}})\)", re.M)
LOCAL_IMPORT = re.compile(r"^(?:from|import)[ \t]{1,9}(\w{1,80})", re.M)
RELATIVE_IMPORT = re.compile(r"^from[ \t]{1,9}\.", re.M)
PROJECT_NAME = re.compile(r"^name[ \t]{0,9}=.{0,200}$", re.M)
PACKAGE_NAME = re.compile(r"[\w-]{1,100}")


@dataclass
class PythonApp:
    # The folder that the imports of the app start from.
    folder: Path
    # Module and name, such as `app.main:app`.
    target: str
    # Whether the name is a function that returns the app.
    factory: bool = False


def requirements_file(directory: Path) -> Path | None:
    """The file in a requirements folder that lists what the running app needs."""
    names = [directory / REQUIREMENTS_FOLDER / name for name in REQUIREMENTS_FILES]
    return next((path for path in names if path.is_file()), None)


def requirements_text(path: Path, root: Path) -> str:
    """The packages in a requirements file and in the files that it includes."""
    base = root.resolve()
    texts: list[str] = []
    seen: set[Path] = set()
    waiting = [path]
    while waiting and len(seen) < MAX_REQUIREMENTS_FILES:
        current = waiting.pop(0).resolve()
        if current in seen or not current.is_relative_to(base) or not current.is_file():
            continue
        seen.add(current)
        text = safe_read_text(current)
        texts.append(text)
        names = INCLUDED_FILE.findall(short_lines(text))
        waiting += [current.parent / name for name in names]
    return "\n".join(texts)


def needs_source(requirements: str) -> bool:
    """Whether the list names other files, which then have to be in the image first."""
    return bool(NEEDS_SOURCE.search(short_lines(requirements)))


def system_packages(dependency_text: str) -> list[str]:
    return sorted(
        {
            package
            for pattern, packages in COMPILED_PACKAGES
            if pattern.search(dependency_text)
            for package in packages
        }
    )


def module_name(path: Path, base: Path) -> str | None:
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(part.isidentifier() for part in parts):
        return None
    return ".".join(parts)


def ranked_app_files(outer: Path, sources: dict[Path, str]) -> list[Path]:
    return sorted(
        (path for path in sources if not is_test_path(path)),
        key=lambda path: (
            path.stem not in PREFERRED_APP_MODULES,
            len(path.relative_to(outer).parts),
            path.as_posix(),
        ),
    )


def app_of_command(outer: Path, sources: dict[Path, str], target: str) -> PythonApp:
    """The app that a command in the repository starts, with the folder it belongs to."""
    name = target.split(":")[0].replace(".", "/")
    folders = [
        Path(*path.parts[: -len(Path(end).parts)])
        for path in sources
        for end in (f"{name}.py", f"{name}/__init__.py")
        if f"/{path.relative_to(outer).as_posix()}".endswith(f"/{end}")
    ]
    folder = min(folders, key=lambda path: (len(path.parts), path), default=outer)
    return PythonApp(folder, target)


def find_app(
    outer: Path, sources: dict[Path, str], dependency_text: str, app_class: str
) -> PythonApp | None:
    """The app object, or else the function that creates it."""
    assigned = re.compile(
        rf"^(\w{{1,80}})\s{{0,9}}(?::[^=\n]{{1,200}})?=\s{{0,9}}{app_class}\(", re.M
    )
    searches: tuple[tuple[Callable[[str], str | None], bool], ...] = (
        (lambda text: _first_group(assigned, text), False),
        (lambda text: _first_group(FACTORY_RESULT, text), False),
        (lambda text: _factory_function(text, app_class), True),
    )
    paths = ranked_app_files(outer, sources)
    for search, factory in searches:
        for path in paths:
            name = search(sources[path])
            place = _place(path, outer, sources, dependency_text) if name else None
            if place:
                return PythonApp(place[0], f"{place[1]}:{name}", factory)
    return None


def _first_group(pattern: re.Pattern, text: str) -> str | None:
    match = pattern.search(text)
    return match.group(1) if match else None


def _factory_function(text: str, app_class: str) -> str | None:
    """A function like `create_app()` that works without arguments."""
    if f"{app_class}(" not in text:
        return None
    for name, parameters in FACTORY_FUNCTION.findall(text):
        if all("=" in part or not part.strip() for part in parameters.split(",")):
            return name
    return None


def _place(
    path: Path, outer: Path, sources: dict[Path, str], dependency_text: str
) -> tuple[Path, str] | None:
    """The folder to import the file from, and its module name there."""
    for folder in (_import_folder(path, outer, sources, dependency_text), outer):
        module = module_name(path, folder)
        if module:
            return folder, module
    return None


def _import_folder(
    path: Path, outer: Path, sources: dict[Path, str], dependency_text: str
) -> Path:
    """The outermost folder that has what the files around `path` import."""
    inner = path.parent
    folders = [inner, *inner.parents]
    folders = folders[: folders.index(outer) + 1]
    if RELATIVE_IMPORT.search(sources[path]) and inner != outer:
        # Relative imports only work inside a package, so its own folder is not the start.
        folders.remove(inner)
    names = {
        name
        for source, text in sources.items()
        if source.is_relative_to(inner) and not is_test_path(source.relative_to(outer))
        for name in LOCAL_IMPORT.findall(text)
    } - sys.stdlib_module_names
    # A folder with the name of an installed package would hide that package.
    unlisted = names - _listed_packages(dependency_text)
    for folder in reversed(folders):
        trusted = folder in (outer, outer / SOURCE_FOLDER)
        if any(_has_module(folder, name) for name in (names if trusted else unlisted)):
            return folder
    return outer


def _has_module(folder: Path, name: str) -> bool:
    return (folder / name).is_dir() or (folder / f"{name}.py").is_file()


def _listed_packages(dependency_text: str) -> set[str]:
    text = PROJECT_NAME.sub("", dependency_text).lower()
    return {name.replace("-", "_") for name in PACKAGE_NAME.findall(text)}


def in_folder(command: str, app: PythonApp, outer: Path) -> str:
    """The command as somebody would type it for an app in that folder."""
    folder = app.folder.relative_to(outer).as_posix()
    if folder == "." or not is_plain_folder(folder):
        return command
    if app.folder.name == SOURCE_FOLDER:
        return f"PYTHONPATH={folder} {command}"
    return f"cd {folder} && {command}"
