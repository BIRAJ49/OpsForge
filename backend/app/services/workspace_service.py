"""Node repositories with several packages that are installed together from one folder."""

from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path, PurePosixPath

from app.services.source_files import is_plain_folder, read_json, safe_read_text

PACKAGE_JSON = "package.json"
PNPM_WORKSPACE = "pnpm-workspace.yaml"
MAX_PATTERNS = 50
MAX_PACKAGES = 200


@dataclass(frozen=True)
class Workspace:
    directory: Path
    # Packages of the repository that the app needs, in the order to build them.
    builds: list[str]


def _pnpm_patterns(directory: Path) -> list[str]:
    path = directory / PNPM_WORKSPACE
    text = safe_read_text(path) if path.is_file() else ""
    listed = f"\n{text}".partition("\npackages:")[2]
    patterns = []
    for line in listed.splitlines()[1:]:
        entry = line.strip()
        if entry.startswith("-"):
            patterns.append(entry[1:].partition(" #")[0].strip(" \"'"))
        elif entry and not entry.startswith("#"):
            break
    return patterns


def _patterns(directory: Path) -> list[str]:
    declared = read_json(directory / PACKAGE_JSON).get("workspaces")
    if isinstance(declared, dict):
        declared = declared.get("packages")
    named = declared if isinstance(declared, list) else []
    patterns = [item for item in named if isinstance(item, str)]
    return [*patterns, *_pnpm_patterns(directory)][:MAX_PATTERNS]


def _matches(folder: PurePosixPath, pattern: str) -> bool:
    names = PurePosixPath(pattern).parts
    if "**" in names:
        return fnmatchcase(folder.as_posix(), "/".join(names))
    return len(names) == len(folder.parts) and all(
        map(fnmatchcase, folder.parts, names)
    )


def _is_member(folder: PurePosixPath, patterns: list[str]) -> bool:
    left_out = [item[1:] for item in patterns if item.startswith("!")]
    return any(_matches(folder, item) for item in patterns) and not any(
        _matches(folder, item) for item in left_out
    )


def find_workspace(root: Path, directory: Path, files: list[Path]) -> Workspace | None:
    """The folder from which the app in `directory` gets its packages, if it is another one."""
    for top in directory.parents:
        if not top.is_relative_to(root):
            break
        patterns = _patterns(top)
        folder = _folder(directory, top)
        if _is_member(folder, patterns) and is_plain_folder(folder.as_posix()):
            members = _members(top, patterns, files)
            return Workspace(top, _builds(top, directory, members))
    return None


def _folder(directory: Path, top: Path) -> PurePosixPath:
    return PurePosixPath(directory.relative_to(top).as_posix())


def _members(top: Path, patterns: list[str], files: list[Path]) -> dict[str, Path]:
    folders = [
        path.parent
        for path in files
        if path.name == PACKAGE_JSON
        and path.is_relative_to(top)
        and _is_member(_folder(path.parent, top), patterns)
    ]
    names = {
        str(read_json(folder / PACKAGE_JSON).get("name")): folder
        for folder in folders[:MAX_PACKAGES]
    }
    return {name: folder for name, folder in names.items() if name != "None"}


def _needed(package: dict, members: dict[str, Path]) -> list[Path]:
    """The folders of the packages that another package of the repository asks for."""
    fields = [package.get(field) for field in ("dependencies", "devDependencies")]
    names = [name for field in fields if isinstance(field, dict) for name in field]
    return [members[name] for name in names if name in members]


def _has_build(package: dict) -> bool:
    scripts = package.get("scripts")
    return isinstance(scripts, dict) and "build" in scripts


def _builds(top: Path, app: Path, members: dict[str, Path]) -> list[str]:
    """What an app needs comes before the app, and what that needs comes even earlier."""
    order: list[Path] = []
    seen = {app}

    def visit(directory: Path) -> None:
        package = read_json(directory / PACKAGE_JSON)
        for needed in _needed(package, members):
            if needed not in seen:
                seen.add(needed)
                visit(needed)
        if directory != app and _has_build(package):
            order.append(directory)

    visit(app)
    folders = [_folder(directory, top).as_posix() for directory in order]
    return [folder for folder in folders if is_plain_folder(folder)]
