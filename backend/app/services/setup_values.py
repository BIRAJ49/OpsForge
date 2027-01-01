"""Values of a project's setup as they may stand in a generated file.

People type them, and folder and variable names also come from repositories of others. A line
break or a special character could end the value and add something else to the file.
"""

import re

from app.services.source_files import is_plain_folder

LINE_BREAKS = re.compile(r"[\x00-\x1f\x7f\x85\u2028\u2029]+")
FOLDER = re.compile(r"[\w.(][\w.@+() /-]*")
VARIABLE = re.compile(r"[\w.-]+", re.ASCII)
PARTS = ("frontend", "backend")
VARIABLE_LISTS = (
    "environment_variables",
    "build_env",
    "build_env_given",
    "server_env",
)
WHOLE_REPOSITORY = "."
# They come from the repository and go into the commands of a Dockerfile.
WORKSPACE = "workspace"
WORKSPACE_BUILDS = "workspace_builds"


def clean_folder(value: str) -> str:
    """The folder from the top of the repository, or all of it if this is not one."""
    names = str(value).strip().replace("\\", "/").split("/")
    folder = "/".join(name for name in names if name not in {"", "."})
    if ".." in names or not FOLDER.fullmatch(folder):
        return WHOLE_REPOSITORY
    return folder


def _one_line(value):
    if isinstance(value, str):
        return LINE_BREAKS.sub(" ", value)
    if isinstance(value, list):
        return [_one_line(item) if isinstance(item, str) else item for item in value]
    return value


def _clean_values(values: dict) -> dict:
    cleaned = {key: _one_line(value) for key, value in values.items()}
    for key in VARIABLE_LISTS:
        if cleaned.get(key):
            names = [str(name) for name in cleaned[key]]
            cleaned[key] = [name for name in names if VARIABLE.fullmatch(name)]
    if cleaned.get(WORKSPACE):
        cleaned[WORKSPACE] = clean_folder(cleaned[WORKSPACE])
    if cleaned.get(WORKSPACE_BUILDS):
        folders = cleaned[WORKSPACE_BUILDS]
        cleaned[WORKSPACE_BUILDS] = [name for name in folders if is_plain_folder(name)]
    return cleaned


def clean_setup(setup: dict) -> dict:
    """The setup without anything that could leave its place in a file."""
    cleaned = _clean_values(setup)
    for part in PARTS:
        if cleaned.get(part):
            cleaned[part] = _clean_values(cleaned[part])
    return cleaned


def setup_problem(setup: dict) -> str | None:
    """The error code for something typed that no generated file could contain."""
    folders = [str((setup.get(part) or {}).get("root") or "") for part in PARTS]
    for folder in folders:
        if clean_folder(folder) == WHOLE_REPOSITORY and folder.strip("./\\ "):
            return "SETUP_FOLDER_INVALID"
    names = setup.get("environment_variables") or []
    if not all(VARIABLE.fullmatch(str(name)) for name in names):
        return "SETUP_VARIABLE_INVALID"
    return None
