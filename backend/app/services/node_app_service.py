"""How to build and start a Node app, read from its package.json and its code."""

import re
from dataclasses import dataclass
from pathlib import Path

from app.services.source_files import (
    child,
    is_plain_folder,
    is_test_path,
    read_json,
    safe_read_text,
    short_lines,
)

NODE_PORT = 3000
NEXT_BUILD_FOLDER = ".next"
NEXT_EXPORT_FOLDER = "out"
NPM_START = "npm start"
NPM_BUILD = "npm run build"
PRISMA_GENERATE = "prisma generate"
# Webpack 4 uses a hash that newer versions of Node only have as an option.
OLD_WEBPACK_BUILD = f"NODE_OPTIONS=--openssl-legacy-provider {NPM_BUILD}"
FIRST_WEBPACK_5 = 5
# Package, name in the stack, output folder and port of the development server.
STATIC_FRONTENDS = (
    ("react-scripts", "React", "build", 3000),
    ("@vue/cli-service", "Vue", "dist", 8080),
)
ANGULAR = "@angular/core"
ANGULAR_PORT = 4200
NEXT_START = "npx next start"
NEXT_BUILD = "npx next build"
INSTALL_SCRIPTS = ("preinstall", "install", "postinstall", "prepare")
ENV_FILES = (".env.example", ".env.sample", ".env.template", ".env")
CODE_SUFFIXES = {".js", ".ts", ".mjs", ".cjs"}
PRISMA_DATABASES = {
    "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL",
    "mysql": "MySQL",
    "mongodb": "MongoDB",
    "sqlite": "SQLite",
}

NEXT_EXPORT = re.compile(r"\boutput\s{0,9}:\s{0,9}[\"']export[\"']")
PRISMA_PROVIDER = re.compile(r"^\s{0,20}provider\s{0,20}=\s{0,20}\"(\w{1,20})\"", re.M)
# PORT with its default nearby: `process.env.PORT || 5000`, `get('PORT', 5000)`, `PORT = 5000`.
# A number after "host:" belongs to another service.
PORT_SETTING = re.compile(
    r"(?<![\w$])(?:(?:SERVER|APP|API|HTTP|NODE|BACKEND)_)?PORT\b"
    r"[^\n]{0,60}?(?<!\w:)\b(\d{4,5}|80)\b"
)
PORT_CONSTANT = re.compile(
    r"\b(?:const|let|var)\s{1,9}port\s{0,9}(?::\s{0,9}number\s{0,9})?=\s{0,9}(\d{2,5})\b",
    re.IGNORECASE,
)
PORT_ARGUMENT = re.compile(
    r"\.listen\(\s{0,40}(?:\{[^}]{0,80}?\bport:\s{0,9})?(\d{2,5})\b"
)
PORT_OPTION = re.compile(r"(?:\s-p|\s--port)[ =](\d{2,5})\b")
PORT_IN_ENV_FILE = re.compile(r"^PORT\s{0,9}=\s{0,9}[\"']?(\d{2,5})\b", re.M)
READS_PORT = re.compile(r"\benv\.PORT\b|[\"']PORT[\"']")
READS_PORT_IN_SHELL = re.compile(r"\$\{?PORT\b")
READS_PORT_FROM_ENV = re.compile(r"\bPORT\b[^\n]{0,200}=\s{0,9}process\.env\b")


@dataclass
class NodePackage:
    directory: Path
    dependencies: dict
    scripts: dict[str, str]
    # The file that package.json names as the program.
    main: str = ""

    def script(self, name: str) -> str:
        return self.scripts.get(name, "")

    @property
    def start_script(self) -> str:
        """Nest names the script for production start:prod; its start is for development."""
        return "start:prod" if self.script("start:prod") else "start"


@dataclass
class Port:
    number: int
    # The port that the code uses when nobody sets PORT. None when there is no such default.
    default: int | None
    # Whether the code reads PORT at all.
    reads_env: bool

    @property
    def found(self) -> bool:
        return self.default is not None or self.reads_env


def valid_port(value: str | None) -> int | None:
    number = int(value) if value else 0
    return number if 1 < number < 65536 else None


def _first_port(patterns: tuple[re.Pattern, ...], texts: list[str]) -> int | None:
    for text in texts:
        for pattern in patterns:
            match = pattern.search(text)
            port = valid_port(match.group(1)) if match else None
            if port:
                return port
    return None


def reads_port(text: str) -> bool:
    return bool(READS_PORT.search(text) or READS_PORT_FROM_ENV.search(text))


def _env_file_port(directory: Path) -> int | None:
    texts = [
        short_lines(safe_read_text(directory / name))
        for name in ENV_FILES
        if (directory / name).is_file()
    ]
    return _first_port((PORT_IN_ENV_FILE,), texts)


def find_port(package: NodePackage, sources: dict[Path, str]) -> Port:
    """The port of a server, from its start script, its code and its example settings."""
    start = " " + package.script(package.start_script)[:1000]
    code = {
        path: short_lines(text)
        for path, text in sorted(
            sources.items(), key=lambda item: (len(item[0].parts), item[0])
        )
        if not is_test_path(path.relative_to(package.directory))
    }
    listening = [text for text in code.values() if ".listen(" in text]
    default = (
        _first_port((PORT_OPTION, PORT_SETTING), [start])
        or _first_port((PORT_SETTING, PORT_CONSTANT, PORT_ARGUMENT), listening)
        or _first_port((PORT_SETTING,), list(code.values()))
    )
    reads_env = bool(READS_PORT_IN_SHELL.search(start)) or any(
        reads_port(text) for text in code.values()
    )
    wanted = _env_file_port(package.directory) if reads_env else None
    return Port(wanted or default or NODE_PORT, default, reads_env)


def next_port(package: NodePackage, sources: dict[Path, str]) -> Port:
    """Next.js uses 3000 and follows PORT, unless its start script names a port."""
    script = package.script("start")
    if script and "next start" not in script:
        return find_port(package, sources)  # The project has a server of its own.
    fixed = _first_port((PORT_OPTION,), [" " + package.script("start")[:1000]])
    if fixed:
        return Port(fixed, fixed, reads_env=False)
    return Port(
        _env_file_port(package.directory) or NODE_PORT, NODE_PORT, reads_env=True
    )


def server_sources(package: NodePackage, sources: dict[Path, str]) -> dict[Path, str]:
    """The code of a server, with the start file that express-generator writes."""
    code = {
        path: text for path, text in sources.items() if path.suffix in CODE_SUFFIXES
    }
    start_file = package.directory / "bin/www"
    if start_file.is_file():
        code[start_file] = safe_read_text(start_file)
    return code


def _is_in_repository(directory: Path, word: str) -> bool:
    name = word.removeprefix("./")
    return is_plain_folder(name) and any(
        (directory / f"{name}{end}").is_file() for end in ("", ".js", ".ts")
    )


def start_command(package: NodePackage) -> str:
    name = package.start_script
    script = package.script(name)
    if script.startswith("node "):
        return script
    if not script and _is_in_repository(package.directory, package.main):
        return f"node {package.main}"
    # Only npm finds the commands of installed packages, such as `nest`.
    return NPM_START if name == "start" else f"npm run {name}"


def next_start_command(package: NodePackage) -> str:
    return NPM_START if package.script("start") else NEXT_START


def _starts_from_source(package: NodePackage) -> bool:
    script = package.script(package.start_script)
    # Without a start script, npm runs server.js.
    words = script.split()[1:20] if script else [package.main, "server.js"]
    return any(_is_in_repository(package.directory, word) for word in words)


def _with_prisma_client(package: NodePackage, build: str) -> str:
    """The build after `prisma generate`, unless a script of the project runs that."""
    scripts = [package.script(name) for name in INSTALL_SCRIPTS]
    if build == NPM_BUILD:
        scripts.append(package.script("build"))
    if any(PRISMA_GENERATE in script for script in scripts):
        return build
    return " && ".join(filter(None, (f"npx {PRISMA_GENERATE}", build)))


def build_command(package: NodePackage, *, prisma: bool) -> str:
    """What has to run after the installation, or nothing if the code starts as it is."""
    needs_build = package.script("build") and not _starts_from_source(package)
    build = NPM_BUILD if needs_build else ""
    return _with_prisma_client(package, build) if prisma else build


def next_build_command(package: NodePackage, *, prisma: bool) -> str:
    build = NPM_BUILD if package.script("build") else NEXT_BUILD
    return _with_prisma_client(package, build) if prisma else build


def server_runtime(
    package: NodePackage, port: Port, build: str, *, prisma: bool
) -> dict:
    """The settings that only some servers need, so that the others stay without them."""
    runtime: dict = {}
    if build:
        runtime["build_command"] = build
    if any(package.script(name) for name in INSTALL_SCRIPTS):
        # These scripts run during the installation and may need the code.
        runtime["install_with_source"] = True
    if prisma:
        runtime["system_packages"] = ["openssl"]
    if port.reads_env:
        runtime["port_default"] = port.default
    return runtime


def exports_static_files(package: NodePackage) -> bool:
    """Whether Next.js writes plain files instead of being a server."""
    return any(
        NEXT_EXPORT.search(short_lines(safe_read_text(path)))
        for path in package.directory.glob("next.config.*")
    )


def static_build_command(package: NodePackage, tool: str) -> str:
    major = re.search(r"\d+", str(package.dependencies.get(tool))[:40])
    old = major is not None and int(major.group()) < FIRST_WEBPACK_5
    return OLD_WEBPACK_BUILD if old else NPM_BUILD


def angular_output_folder(directory: Path) -> str:
    """Where `ng build` puts the pages, which angular.json can change."""
    projects = child(read_json(directory / "angular.json"), "projects")
    for name, project in projects.items() if isinstance(projects, dict) else ():
        if child(project, "projectType") == "library":
            continue
        build = child(project, "architect", "build") or child(
            project, "targets", "build"
        )
        folder = _angular_project_folder(name, build)
        if is_plain_folder(folder):
            return folder
    return "dist"


def _angular_project_folder(name: str, build: object) -> str:
    output = child(build, "options", "outputPath")
    base = child(output, "base") or output or f"dist/{name}"
    if ":browser" in str(child(build, "builder")):
        return str(base).strip("/")
    pages = child(output, "browser")
    pages = "browser" if pages is None else pages
    return f"{base}/{pages}".strip("/")


def prisma_databases(schemas: list[str]) -> set[str]:
    providers = [
        provider
        for schema in schemas
        for provider in PRISMA_PROVIDER.findall(short_lines(schema))
    ]
    return {PRISMA_DATABASES[name] for name in providers if name in PRISMA_DATABASES}
