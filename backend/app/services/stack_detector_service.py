import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

COMPOSE_FILE = "docker-compose.yml"
ENV_EXAMPLE = ".env.example"
HELM_CHART = "Helm chart"
SECURITY_SCAN_CONFIG = "Security scan configuration"
REQUIREMENTS_TXT = "requirements.txt"
PYPROJECT_TOML = "pyproject.toml"
POETRY_LOCK = "poetry.lock"
UV_LOCK = "uv.lock"
PACKAGE_LOCK = "package-lock.json"
YARN_LOCK = "yarn.lock"
PNPM_LOCK = "pnpm-lock.yaml"

IGNORED_DIRS = {
    ".git",
    "node_modules",
    "venv",
    ".venv",
    "__pycache__",
    "dist",
    "build",
    ".next",
    "target",
    "vendor",
    "coverage",
    ".terraform",
}
DEVOPS_MARKERS = {
    "Dockerfile": "Dockerfile",
    COMPOSE_FILE: COMPOSE_FILE,
    "docker-compose.yaml": COMPOSE_FILE,
    "Chart.yaml": HELM_CHART,
    "values.yaml": HELM_CHART,
    ENV_EXAMPLE: ENV_EXAMPLE,
    "trivy.yaml": SECURITY_SCAN_CONFIG,
    ".trivyignore": SECURITY_SCAN_CONFIG,
}
NODE_STACK_PACKAGES = {
    "@angular/core",
    "@nestjs/core",
    "express",
    "next",
    "react",
    "react-dom",
    "vite",
    "vue",
}

PYTHON_MANIFESTS = {
    REQUIREMENTS_TXT,
    PYPROJECT_TOML,
    "Pipfile",
    "setup.py",
    "manage.py",
}
PYTHON_ENTRYPOINTS = {"main.py", "app.py"}
PREFERRED_BACKEND_DIRS = ("backend", "api", "server")
PREFERRED_APP_MODULES = ("main", "app", "api", "server", "asgi")
SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
MAX_SOURCE_FILES = 400
SOURCE_FILE_LIMIT = 200_000
DEFAULT_PYTHON_VERSION = (3, 12)
PRESERVED_FILE_NAMES = {ENV_EXAMPLE, ".dockerignore"}
DOCKERFILE_NAMES = {"Dockerfile", "Dockerfile.frontend"}
IMAGE_USER_LINE = re.compile(
    r"(?im)^[ \t]*(?:FROM|USER|RUN[ \t]+(?:useradd|adduser))[ \t][^\r\n]*"
)
ENV_TEMPLATE_SUFFIXES = (".example", ".sample", ".template", ".dist")
PLATFORM_ENV_NAMES = {
    "CI",
    "HOME",
    "HOST",
    "HOSTNAME",
    "NODE_ENV",
    "PATH",
    "PORT",
    "PWD",
    "TZ",
}

PY_ENV_PATTERN = re.compile(
    r"""os\.(?:getenv|environ\.get)\(\s*["']([A-Z][A-Z0-9_]*)["']"""
    r"""|os\.environ\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]"""
)
NODE_ENV_PATTERN = re.compile(
    r"""process\.env\.([A-Z][A-Z0-9_]*)"""
    r"""|process\.env\[\s*["']([A-Z][A-Z0-9_]*)["']\s*\]"""
)
PUBLIC_ENV_PATTERN = re.compile(
    r"(?:import\.meta\.env|process\.env)\.((?:VITE|REACT_APP|NEXT_PUBLIC)_[A-Z0-9_]+)"
)
DATABASE_URL_PATTERNS = {
    "PostgreSQL": re.compile(
        r"postgres(?:ql)?(?:\+\w+)?://|django\.db\.backends\.postgresql"
    ),
    "MySQL": re.compile(r"mysql(?:\+\w+)?://|django\.db\.backends\.mysql"),
    "MongoDB": re.compile(r"mongodb(?:\+srv)?://"),
    "SQLite": re.compile(r"sqlite(?:\+\w+)?:///|django\.db\.backends\.sqlite3"),
}
REDIS_URL_PATTERN = re.compile(r"rediss?://")
PYTHON_DATABASE_PACKAGES = {
    "PostgreSQL": (
        "psycopg",
        "psycopg-binary",
        "psycopg2",
        "psycopg2-binary",
        "asyncpg",
        "pg8000",
    ),
    "MySQL": ("pymysql", "mysqlclient", "aiomysql", "mysql-connector-python"),
    "MongoDB": ("pymongo", "motor", "mongoengine"),
    "SQLite": ("aiosqlite",),
}
PYTHON_CACHE_PACKAGES = ("redis", "django-redis", "aioredis")
PYTHON_FRAMEWORK_PORTS = (("FastAPI", 8000), ("Flask", 5000), ("Django", 8000))
PYTHON_LOCKFILES = ((REQUIREMENTS_TXT, "pip"), (POETRY_LOCK, "poetry"), (UV_LOCK, "uv"))
NODE_LOCKFILES = ((PACKAGE_LOCK, "npm"), (YARN_LOCK, "yarn"), (PNPM_LOCK, "pnpm"))
NODE_DATABASE_PACKAGES = {
    "PostgreSQL": ("pg", "postgres", "prisma"),
    "MySQL": ("mysql", "mysql2"),
    "MongoDB": ("mongodb", "mongoose"),
}
NODE_CACHE_PACKAGES = ("redis", "ioredis")
NODE_UI_LIBRARIES = (("vue", "Vue"), ("@angular/core", "Angular"))
OTHER_LANGUAGE_MARKERS = {
    "go.mod": ("Go", "go modules"),
    "pom.xml": ("Java Maven", "maven"),
    "build.gradle": ("Java Gradle", "gradle"),
    "build.gradle.kts": ("Java Gradle", "gradle"),
}
JAVA_MARKERS = ("pom.xml", "build.gradle", "build.gradle.kts")
JAVA_PORT = 8080
# The versions with long-term support, which have images for building and running.
JAVA_VERSIONS = (8, 11, 17, 21, 25)
JAVA_VERSION = re.compile(
    r"<(?:java\.version|maven\.compiler\.(?:release|source)|release)>\s*(?:1\.)?(\d+)"
    r"|JavaLanguageVersion\.of\(\s*(\d+)"
    r"|jvmToolchain\(\s*(\d+)"
    r"|sourceCompatibility\s*=\s*(?:JavaVersion\.VERSION_)?[\"']?(?:1[._])?(\d+)"
)
GO_PORT = 8080
GO_VERSION = re.compile(r"^go\s+1\.(\d+)", re.M)
OLDEST_GO_MINOR = 23
GO_PACKAGE = re.compile(r"[\w./-]+", re.ASCII)
GO_MAIN = re.compile(r"^package main\b", re.M)
GO_MAIN_FUNCTION = re.compile(r"^func main\(\)", re.M)
# Listening on ":8080", and reading PORT with a default like that.
GO_LISTEN = re.compile(r"""["'`](?:0\.0\.0\.0)?:(\d{4,5})["'`]""")
PREFERRED_GO_COMMANDS = ("server", "api", "web", "app", "main")
SERVER_PORT = re.compile(
    r"^[ \t]*server\.port\s*[=:]\s*(?:\$\{\w+:)?(\d{2,5})"
    r"|^server:[ \t\r]*\n(?:[ \t\r].*\n|\n)*?[ \t]+port:\s*(?:\$\{\w+:)?(\d{2,5})",
    re.M,
)
# Folder prefix, required file suffixes (empty for any), and the DevOps file it counts as.
DEVOPS_PATH_RULES = (
    ((".github/workflows/",), (), "GitHub Actions workflow"),
    (("k8s/",), (".yaml", ".yml"), "Kubernetes manifests"),
    (("helm/", "charts/"), (), HELM_CHART),
    (("argocd/",), (), "Argo CD application"),
    (("terraform/",), (".tf",), "Terraform"),
)
PROJECT_TYPES = {
    (True, True): "fullstack",
    (True, False): "frontend",
    (False, True): "backend",
    (False, False): "unknown",
}

UVICORN_RUN = re.compile(r"""uvicorn\.run\(\s*["']([\w.]+:\w+)["']""")
UVICORN_CLI = re.compile(r"\buvicorn\s+([\w.]+:\w+)")
FASTAPI_ASSIGN = re.compile(r"^(\w+)\s*(?::[^=\n]+)?=\s*FastAPI\(", re.M)
FLASK_ASSIGN = re.compile(r"^(\w+)\s*(?::[^=\n]+)?=\s*Flask\(", re.M)
WSGI_SETTING = re.compile(r"""WSGI_APPLICATION\s*=\s*["']([\w.]+)\.application["']""")
PYTHON_VERSION = re.compile(r"(?:python-?)?(3\.\d{1,2})")
REQUIRES_PYTHON_BOUND = re.compile(r"(>=|~=|\^|==|>|<=|<)\s*(3\.\d{1,2})")


def is_ignored_path(path: Path) -> bool:
    return any(part in IGNORED_DIRS for part in path.parts)


def safe_read_text(path: Path, limit: int = 300_000) -> str:
    if path.stat().st_size > limit:
        return ""
    try:
        return path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return ""


def image_fingerprint(dockerfile: str) -> str:
    """Identify the last base image of a Dockerfile and the user it runs as.

    Only a digest is kept, because Dockerfile lines can hold private values.
    """
    lines = [" ".join(line.split()) for line in IMAGE_USER_LINE.findall(dockerfile)]
    last_stage = max(
        (index for index, line in enumerate(lines) if line.upper().startswith("FROM ")),
        default=0,
    )
    return hashlib.sha256("\n".join(lines[last_stage:]).encode()).hexdigest()


@dataclass
class _Scan:
    """What detect_project has learned so far about one repository."""

    root: Path
    files: list[Path]
    by_name: dict[str, Path]
    stack: list[str] = field(default_factory=list)
    package_managers: list[str] = field(default_factory=list)
    frontend_path: str | None = None
    backend_path: str | None = None
    build_commands: dict[str, str] = field(default_factory=dict)
    start_commands: dict[str, str] = field(default_factory=dict)
    ports: dict[str, int] = field(default_factory=dict)
    databases: set[str] = field(default_factory=set)
    cache: set[str] = field(default_factory=set)
    node_packages: dict[str, dict] = field(default_factory=dict)
    backend_runtime: dict = field(default_factory=dict)
    frontend_runtime: dict = field(default_factory=dict)
    deployment_notes: list[str] = field(default_factory=list)
    dependency_text: str = ""
    python_sources: dict[Path, str] = field(default_factory=dict)
    source_text: dict[Path, str] = field(default_factory=dict)

    @property
    def frontend_dir(self) -> Path | None:
        return None if self.frontend_path is None else self.root / self.frontend_path


def detect_project(root: Path) -> dict:
    files = [
        p
        for p in root.rglob("*")
        if p.is_file() and not is_ignored_path(p.relative_to(root))
    ]
    rels = [p.relative_to(root).as_posix() for p in files]
    scan = _Scan(root=root, files=files, by_name={p.name: p for p in files})

    for package_file in (p for p in files if p.name == "package.json"):
        _scan_node_package(scan, package_file)
    scan.package_managers += [
        manager for lockfile, manager in NODE_LOCKFILES if lockfile in scan.by_name
    ]

    source_files = [
        p
        for p in files
        if p.suffix in SOURCE_SUFFIXES and p.stat().st_size <= SOURCE_FILE_LIMIT
    ][:MAX_SOURCE_FILES]
    scan.source_text = {p: safe_read_text(p, SOURCE_FILE_LIMIT) for p in source_files}

    py_files = [p for p in files if p.name in PYTHON_MANIFESTS | PYTHON_ENTRYPOINTS]
    if py_files:
        _scan_python(scan, py_files)
    for marker, (stack_name, manager) in OTHER_LANGUAGE_MARKERS.items():
        if marker in scan.by_name:
            scan.stack.append(stack_name)
            scan.package_managers.append(manager)
    _scan_java(scan)
    _scan_go(scan)

    _scan_service_urls(scan)
    if (
        py_files
        and scan.backend_runtime.get("python_version")
        and "PostgreSQL" in scan.databases
    ):
        _set_postgres_scheme(scan)
    port = _first_configured_port(files)
    if port is not None:
        scan.ports.setdefault("detected", port)
    if scan.databases == {"SQLite"} and scan.backend_path is not None:
        scan.deployment_notes.append(
            "SQLite stores data inside the backend container, so OpsForge runs a single "
            "backend replica without autoscaling. Move to PostgreSQL to scale out."
        )
    if scan.frontend_dir is not None and scan.frontend_runtime:
        scan.frontend_runtime["build_env"] = _frontend_build_env(scan)

    existing = _existing_devops_files(rels)
    return {
        "detected_project_type": PROJECT_TYPES[
            (scan.frontend_path is not None, scan.backend_path is not None)
        ],
        "detected_stack": list(dict.fromkeys(scan.stack)) or ["Unknown"],
        "frontend_path": scan.frontend_path,
        "backend_path": scan.backend_path,
        "package_manager": " + ".join(dict.fromkeys(scan.package_managers)) or None,
        "build_commands": scan.build_commands,
        "start_commands": scan.start_commands,
        "detected_ports": scan.ports,
        "detected_databases": sorted(scan.databases),
        "detected_cache": sorted(scan.cache),
        "node_packages": scan.node_packages,
        "backend_runtime": scan.backend_runtime,
        "frontend_runtime": scan.frontend_runtime,
        "code_env_vars": _code_env_vars(
            root, scan.backend_path, scan.frontend_dir, scan.source_text
        ),
        "committed_env_files": sorted(
            rel for rel in rels if _is_committed_env_file(Path(rel).name)
        ),
        "existing_paths": sorted(
            rel
            for rel in rels
            if Path(rel).name in PRESERVED_FILE_NAMES
            or ("/" not in rel and rel.lower().startswith("readme"))
        )[:100],
        "dockerfiles": {
            rel: image_fingerprint(safe_read_text(path))
            for rel, path in zip(rels, files)
            if path.name in DOCKERFILE_NAMES
        },
        "deployment_notes": list(dict.fromkeys(scan.deployment_notes)),
        "existing_devops_files": existing,
        "missing_devops_files": _missing_devops_files(existing),
        "file_count": len(files),
        "total_size": sum(p.stat().st_size for p in files),
    }


def _package_json(path: Path) -> dict | None:
    try:
        data = json.loads(safe_read_text(path) or "{}")
    except json.JSONDecodeError:
        # Unreadable manifests still mark the folder, for example through vite.config.js.
        return {}
    return data if isinstance(data, dict) else None


def _scan_node_package(scan: _Scan, package_file: Path) -> None:
    data = _package_json(package_file)
    if data is None:
        return
    rel_parent = package_file.parent.relative_to(scan.root).as_posix()
    deps = {
        name: version
        for field_name in ("dependencies", "devDependencies")
        if isinstance(data.get(field_name), dict)
        for name, version in data[field_name].items()
    }
    scripts = data.get("scripts", {})
    if not isinstance(scripts, dict):
        scripts = {}
    scan.node_packages[rel_parent] = {
        "scripts": sorted(
            name for name in scripts if re.fullmatch(r"[\w:-]{1,64}", name, re.ASCII)
        ),
        "versions": {
            name: version
            for name, version in sorted(deps.items())
            if name in NODE_STACK_PACKAGES
            and isinstance(version, str)
            and re.fullmatch(r"[0-9A-Za-z.^~<>=*|+ -]{1,64}", version)
        },
    }
    _detect_node_frontend(scan, package_file, rel_parent, deps)
    if "express" in deps or "@nestjs/core" in deps:
        scan.stack.append("Express" if "express" in deps else "NestJS")
        scan.backend_path = rel_parent
        scan.ports["backend"] = 3000
        scan.start_commands["backend"] = scripts.get("start", "npm start")
        scan.backend_runtime = {
            **_node_runtime(package_file.parent),
            "start_command": scan.start_commands["backend"],
        }
    for database, names in NODE_DATABASE_PACKAGES.items():
        if any(name in deps for name in names):
            scan.databases.add(database)
    if any(name in deps for name in NODE_CACHE_PACKAGES):
        scan.cache.add("Redis")


def _detect_node_frontend(
    scan: _Scan, package_file: Path, rel_parent: str, deps: dict
) -> None:
    if "vite" in deps or (package_file.parent / "vite.config.js").exists():
        scan.stack.extend(["React" if "react" in deps else "Frontend", "Vite"])
        scan.frontend_path = rel_parent
        scan.ports["frontend"] = 5173
        scan.build_commands["frontend"] = "npm run build"
        scan.start_commands["frontend"] = "nginx -g 'daemon off;'"
        scan.frontend_runtime = _node_runtime(package_file.parent)
    if "next" in deps:
        scan.stack.append("Next.js")
        scan.frontend_path = rel_parent
        scan.ports["frontend"] = 3000
        scan.frontend_runtime = _node_runtime(package_file.parent)
    scan.stack += [label for name, label in NODE_UI_LIBRARIES if name in deps]


def _scan_python(scan: _Scan, py_files: list[Path]) -> None:
    backend_dir = _python_root(scan.root, py_files)
    scan.dependency_text = _python_dependency_text(backend_dir)
    py_text = scan.dependency_text + "\n".join(safe_read_text(p) for p in py_files[:12])
    scan.package_managers.append(
        next(
            (manager for name, manager in PYTHON_LOCKFILES if name in scan.by_name),
            "python",
        )
    )
    scan.python_sources = {
        path: text
        for path, text in scan.source_text.items()
        if path.suffix == ".py" and path.is_relative_to(backend_dir)
    }
    framework = _python_framework(scan, py_text)
    if framework:
        scan.backend_path = _relative_dir(scan.root, backend_dir)
        scan.backend_runtime = {
            **_python_dependencies(backend_dir),
            "python_version": _python_version(scan.root, backend_dir),
            "start_command": _python_start_command(
                framework, backend_dir, scan.python_sources, scan.dependency_text
            ),
        }
        scan.build_commands["backend"] = scan.backend_runtime["install_command"]
        scan.start_commands["backend"] = scan.backend_runtime["start_command"]
        scan.deployment_notes.extend(
            _python_app_notes(framework, scan.root, scan.python_sources)
        )
    for database, packages in PYTHON_DATABASE_PACKAGES.items():
        if any(_has_package(scan.dependency_text, name) for name in packages):
            scan.databases.add(database)
    if any(_has_package(scan.dependency_text, name) for name in PYTHON_CACHE_PACKAGES):
        scan.cache.add("Redis")


def _python_framework(scan: _Scan, py_text: str) -> str | None:
    found = {
        "FastAPI": bool(re.search(r"fastapi|FastAPI", py_text)),
        "Flask": bool(re.search(r"flask|Flask", py_text)),
        "Django": "manage.py" in scan.by_name
        or bool(re.search(r"django", py_text, re.I)),
    }
    framework = None
    # Every match is listed in the stack; the first decides the start command,
    # and the last decides the port, as the checks always have.
    for name, port in PYTHON_FRAMEWORK_PORTS:
        if found[name]:
            scan.stack.append(name)
            framework = framework or name
            scan.ports["backend"] = port
    return framework


def _scan_java(scan: _Scan) -> None:
    build_file = next(
        (
            path
            for marker in JAVA_MARKERS
            for path in sorted(scan.files, key=lambda path: len(path.parts))
            if path.name == marker
        ),
        None,
    )
    if build_file is None or scan.backend_path is not None:
        return
    directory = build_file.parent
    if build_file.name == "pom.xml":
        manager, command = "maven", "mvn -B package -DskipTests"
    else:
        manager = "gradle"
        # The wrapper brings the right Gradle version, but its JAR is often not committed.
        wrapper = directory / "gradle/wrapper/gradle-wrapper.jar"
        has_wrapper = (directory / "gradlew").is_file() and wrapper.is_file()
        command = f"{'sh ./gradlew' if has_wrapper else 'gradle'} build -x test"
    scan.backend_path = _relative_dir(scan.root, directory)
    scan.ports["backend"] = _java_port(directory)
    scan.build_commands["backend"] = command
    scan.start_commands["backend"] = "java -jar app.jar"
    scan.backend_runtime = {
        "package_manager": manager,
        "install_command": command,
        "start_command": scan.start_commands["backend"],
        "java_version": _java_version(safe_read_text(build_file)),
    }
    scan.deployment_notes.append(
        "The build has to create a JAR that runs with `java -jar`, as Spring Boot does."
    )


def _scan_go(scan: _Scan) -> None:
    modules = [path for path in scan.files if path.name == "go.mod"]
    if not modules or scan.backend_path is not None:
        return
    module = min(modules, key=lambda path: len(path.parts))
    directory = module.parent
    commands = _go_commands(scan, directory)
    package = _go_package(commands, directory.name)
    source = commands.get(package, "")
    port = GO_LISTEN.search(source)
    scan.backend_path = _relative_dir(scan.root, directory)
    scan.ports["backend"] = int(port.group(1)) if port else GO_PORT
    scan.build_commands["backend"] = f"go build -o /app/server {package}"
    scan.start_commands["backend"] = "./server"
    scan.backend_runtime = {
        "package_manager": "go",
        "install_command": scan.build_commands["backend"],
        "start_command": scan.start_commands["backend"],
        "go_version": _go_version(safe_read_text(module)),
    }
    if len(commands) > 1:
        scan.deployment_notes.append(
            f"The repository has {len(commands)} Go programs. The image runs `{package}`; "
            "change the build command in the Dockerfile to run another one."
        )
    if port is None:
        scan.deployment_notes.append(
            f"The port of the Go program was not found, so the files use {GO_PORT}."
        )


def _go_commands(scan: _Scan, directory: Path) -> dict[str, str]:
    """The packages that build a program, with their source code."""
    sources: dict[str, list[str]] = {}
    for path in sorted(scan.files):
        if (
            path.suffix == ".go"
            and not path.name.endswith("_test.go")
            and path.is_relative_to(directory)
        ):
            text = safe_read_text(path, SOURCE_FILE_LIMIT)
            if GO_MAIN.search(text):
                folder = path.parent.relative_to(directory).as_posix()
                package = "." if folder == "." else f"./{folder}"
                # The name becomes part of a command in the Dockerfile.
                if GO_PACKAGE.fullmatch(package):
                    sources.setdefault(package, []).append(text)
    programs = {package: "\n".join(texts) for package, texts in sources.items()}
    return {
        package: text
        for package, text in programs.items()
        if GO_MAIN_FUNCTION.search(text)
    }


def _go_package(commands: dict[str, str], module: str) -> str:
    """The program to run: the one at the top, or the one that looks like the server."""
    names = (module, *PREFERRED_GO_COMMANDS)

    def rank(package: str) -> tuple:
        name = package.rsplit("/", 1)[-1]
        return (
            package != ".",
            not GO_LISTEN.search(commands[package]),
            names.index(name) if name in names else len(names),
            package,
        )

    return min(commands, key=rank, default=".")


def _go_version(module: str) -> str:
    """The official images do not download a newer Go, so theirs has to be new enough."""
    match = GO_VERSION.search(module)
    return (
        f"1.{max(int(match.group(1)), OLDEST_GO_MINOR) if match else OLDEST_GO_MINOR}"
    )


def _java_version(build_file: str) -> int:
    """The version the project asks for, or the next one that has an image."""
    match = JAVA_VERSION.search(build_file)
    wanted = int(next(filter(None, match.groups()))) if match else 21
    return next((v for v in JAVA_VERSIONS if v >= wanted), JAVA_VERSIONS[-1])


def _java_port(directory: Path) -> int:
    for name in ("application.properties", "application.yml", "application.yaml"):
        path = directory / "src/main/resources" / name
        match = SERVER_PORT.search(safe_read_text(path)) if path.is_file() else None
        if match:
            return int(match.group(1) or match.group(2))
    return JAVA_PORT


def _scan_service_urls(scan: _Scan) -> None:
    for text in scan.source_text.values():
        for database, pattern in DATABASE_URL_PATTERNS.items():
            if pattern.search(text):
                scan.databases.add(database)
        if REDIS_URL_PATTERN.search(text):
            scan.cache.add("Redis")


def _set_postgres_scheme(scan: _Scan) -> None:
    scheme = _postgres_url_scheme(scan.dependency_text, scan.python_sources)
    scan.backend_runtime["database_url_scheme"] = scheme
    if scheme == "postgresql" and any(
        "create_async_engine" in text for text in scan.python_sources.values()
    ):
        scan.deployment_notes.append(
            "The app uses async SQLAlchemy but has no async PostgreSQL driver; "
            "add asyncpg to its dependencies before using PostgreSQL."
        )


def _first_configured_port(files: list[Path]) -> int | None:
    full_text = "\n".join(safe_read_text(p, 80_000) for p in files[:80])
    for match in re.finditer(r"(?i)port\s*[:=]\s*['\"]?(\d{2,5})", full_text):
        value = int(match.group(1))
        if 1 < value < 65536:
            return value
    return None


def _frontend_build_env(scan: _Scan) -> list[str]:
    return sorted(
        {
            name
            for path, text in scan.source_text.items()
            if path.is_relative_to(scan.frontend_dir)
            for name in PUBLIC_ENV_PATTERN.findall(text)
        }
    )


def _relative_dir(root: Path, directory: Path) -> str:
    return directory.relative_to(root).as_posix()


def _python_root(root: Path, candidates: list[Path]) -> Path:
    manifests = [p for p in candidates if p.name in PYTHON_MANIFESTS] or candidates

    def rank(path: Path) -> tuple[bool, int, str]:
        rel = path.parent.relative_to(root)
        preferred = any(part in PREFERRED_BACKEND_DIRS for part in rel.parts)
        return (not preferred, len(rel.parts), rel.as_posix())

    return min(manifests, key=rank).parent


def _python_dependency_text(backend_dir: Path) -> str:
    return "\n".join(
        safe_read_text(backend_dir / name)
        for name in (REQUIREMENTS_TXT, PYPROJECT_TOML, "Pipfile", "setup.py")
        if (backend_dir / name).is_file()
    )


def _has_package(text: str, name: str) -> bool:
    return bool(
        re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE)
    )


def _python_dependencies(backend_dir: Path) -> dict:
    def has(name: str) -> bool:
        return (backend_dir / name).is_file()

    if has(REQUIREMENTS_TXT):
        return {
            "package_manager": "pip",
            "dependency_files": [REQUIREMENTS_TXT],
            "install_command": "pip install --no-cache-dir -r requirements.txt",
        }
    if has(PYPROJECT_TOML) and has(UV_LOCK):
        return {
            "package_manager": "uv",
            "dependency_files": [PYPROJECT_TOML, UV_LOCK],
            "install_command": "pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-install-project",
        }
    if has(PYPROJECT_TOML) and has(POETRY_LOCK):
        return {
            "package_manager": "poetry",
            "dependency_files": [PYPROJECT_TOML, POETRY_LOCK],
            "install_command": "pip install --no-cache-dir poetry && poetry config virtualenvs.create false && poetry install --only main --no-root --no-interaction",
        }
    if has("Pipfile"):
        locked = has("Pipfile.lock")
        return {
            "package_manager": "pipenv",
            "dependency_files": ["Pipfile", "Pipfile.lock"] if locked else ["Pipfile"],
            "install_command": "pip install --no-cache-dir pipenv && pipenv install --system"
            + (" --deploy" if locked else ""),
        }
    if has(PYPROJECT_TOML):
        return {
            "package_manager": "pyproject",
            "dependency_files": [PYPROJECT_TOML],
            "install_command": "pip install --no-cache-dir uv && uv pip install --system --no-cache -r pyproject.toml",
        }
    return {"package_manager": "pip", "dependency_files": [], "install_command": ""}


def _python_version(root: Path, backend_dir: Path) -> str:
    pinned = _pinned_python_version(root, backend_dir)
    if pinned:
        return pinned
    requirement = _pyproject_python_requirement(backend_dir / PYPROJECT_TOML)
    if requirement:
        return _version_for_requirement(requirement)
    return _format_version(DEFAULT_PYTHON_VERSION)


def _pinned_python_version(root: Path, backend_dir: Path) -> str | None:
    for directory in dict.fromkeys((backend_dir, root)):
        for name in (".python-version", "runtime.txt"):
            path = directory / name
            match = path.is_file() and PYTHON_VERSION.search(
                safe_read_text(path, 1_000)
            )
            if match and _version_tuple(match.group(1)):
                return match.group(1)
    return None


def _pyproject_python_requirement(pyproject: Path) -> str | None:
    if not pyproject.is_file():
        return None
    try:
        data = tomllib.loads(safe_read_text(pyproject))
    except tomllib.TOMLDecodeError:
        return None
    poetry = (data.get("tool") or {}).get("poetry", {}).get("dependencies", {})
    requirement = (data.get("project") or {}).get("requires-python") or poetry.get(
        "python"
    )
    return requirement if isinstance(requirement, str) else None


def _format_version(version: tuple[int, int]) -> str:
    return f"{version[0]}.{version[1]}"


def _version_tuple(value: str) -> tuple[int, int] | None:
    major, _, minor = value.partition(".")
    if major == "3" and minor.isdigit() and 8 <= int(minor) <= 20:
        return (3, int(minor))
    return None


def _version_for_requirement(requirement: str) -> str:
    exact, lower, highest = _requirement_bounds(requirement)
    if exact:
        return _format_version(exact)
    chosen = max(lower or DEFAULT_PYTHON_VERSION, DEFAULT_PYTHON_VERSION)
    if highest and chosen > highest:
        chosen = max(highest, lower) if lower else highest
    return _format_version(chosen)


def _requirement_bounds(requirement: str) -> tuple:
    """Return the first exact version, the highest lower bound and the upper bound."""
    lower = highest = None
    for operator, value in REQUIRES_PYTHON_BOUND.findall(requirement):
        version = _version_tuple(value)
        if version is None:
            continue
        if operator == "==":
            return version, None, None
        if operator == "<":
            highest = (3, version[1] - 1)
        elif operator == "<=":
            highest = version
        else:
            lower = max(lower, version) if lower else version
    return None, lower, highest


def _module_name(path: Path, base: Path) -> str | None:
    parts = list(path.relative_to(base).with_suffix("").parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    if not parts or not all(part.isidentifier() for part in parts):
        return None
    return ".".join(parts)


def _is_test_path(path: Path) -> bool:
    return (
        any(part in {"test", "tests"} for part in path.parts)
        or path.name.startswith("test_")
        or path.name.endswith("_test.py")
    )


def _ranked_app_files(backend_dir: Path, sources: dict[Path, str]) -> list[Path]:
    return sorted(
        (path for path in sources if not _is_test_path(path)),
        key=lambda path: (
            path.stem not in PREFERRED_APP_MODULES,
            len(path.relative_to(backend_dir).parts),
            path.as_posix(),
        ),
    )


def _python_start_command(
    framework: str, backend_dir: Path, sources: dict[Path, str], dependency_text: str
) -> str:
    has_gunicorn = _has_package(dependency_text, "gunicorn")
    if framework == "FastAPI":
        target = _fastapi_target(backend_dir, sources)
        return f"uvicorn {target} --host 0.0.0.0 --port 8000"
    if framework == "Django":
        return _django_start_command(backend_dir, sources, has_gunicorn)
    if framework == "Flask":
        return _flask_start_command(backend_dir, sources, has_gunicorn)
    return ""


def _django_start_command(
    backend_dir: Path, sources: dict[Path, str], has_gunicorn: bool
) -> str:
    settings_text = next(
        (text for text in sources.values() if WSGI_SETTING.search(text)), ""
    )
    wsgi = WSGI_SETTING.search(settings_text)
    module = wsgi.group(1) if wsgi else None
    if module is None:
        wsgi_file = next((path for path in sources if path.name == "wsgi.py"), None)
        module = _module_name(wsgi_file, backend_dir) if wsgi_file else None
    steps = ["python manage.py migrate --noinput"]
    if "STATIC_ROOT" in settings_text:
        steps.append("python manage.py collectstatic --noinput")
    if has_gunicorn and module:
        steps.append(f"gunicorn {module}:application --bind 0.0.0.0:8000")
    else:
        steps.append("python manage.py runserver 0.0.0.0:8000")
    return " && ".join(steps)


def _flask_start_command(
    backend_dir: Path, sources: dict[Path, str], has_gunicorn: bool
) -> str:
    target = next(
        (
            f"{module}:{match.group(1)}"
            for path in _ranked_app_files(backend_dir, sources)
            if (match := FLASK_ASSIGN.search(sources[path]))
            and (module := _module_name(path, backend_dir))
        ),
        "app:app",
    )
    if has_gunicorn:
        return f"gunicorn {target} --bind 0.0.0.0:5000"
    return f"flask --app {target} run --host 0.0.0.0 --port 5000"


def _fastapi_target(backend_dir: Path, sources: dict[Path, str]) -> str:
    for text in sources.values():
        match = UVICORN_RUN.search(text)
        if match:
            return match.group(1)
    for name in ("Procfile", "start.sh", "entrypoint.sh", "run.sh"):
        path = backend_dir / name
        if path.is_file():
            match = UVICORN_CLI.search(safe_read_text(path, 20_000))
            if match:
                return match.group(1)
    for path in _ranked_app_files(backend_dir, sources):
        match = FASTAPI_ASSIGN.search(sources[path])
        module = _module_name(path, backend_dir) if match else None
        if module:
            return f"{module}:{match.group(1)}"
    return "main:app" if (backend_dir / "main.py").is_file() else "app.main:app"


def _postgres_url_scheme(dependency_text: str, sources: dict[Path, str]) -> str:
    if _has_package(dependency_text, "asyncpg"):
        return "postgresql+asyncpg"
    psycopg3 = _has_package(dependency_text, "psycopg") or _has_package(
        dependency_text, "psycopg-binary"
    )
    uses_sqlalchemy = any(
        "create_engine" in text or "create_async_engine" in text
        for text in sources.values()
    )
    if psycopg3 and uses_sqlalchemy:
        return "postgresql+psycopg"
    return "postgresql"


def _python_app_notes(
    framework: str, root: Path, sources: dict[Path, str]
) -> list[str]:
    notes = []
    for path, text in sources.items():
        rel = path.relative_to(root).as_posix()
        if framework == "Django" and "INSTALLED_APPS" in text:
            notes += _django_settings_notes(rel, text)
        notes += _cors_notes(rel, text)
    return notes


def _django_settings_notes(rel: str, text: str) -> list[str]:
    notes = []
    if re.search(r"^DEBUG\s*=\s*True\b", text, re.M):
        notes.append(
            f"DEBUG is hard-coded to True in {rel}; read it from the environment before deploying."
        )
    if re.search(r"""^SECRET_KEY\s*=\s*["']""", text, re.M):
        notes.append(
            f"SECRET_KEY is hard-coded in {rel}; move it to an environment variable and rotate it."
        )
    hosts = re.search(r"^ALLOWED_HOSTS\s*=\s*\[([^\[\]]*)\]", text, re.M)
    if hosts and not re.search(r"\*|os\.|env", hosts.group(1)):
        notes.append(
            f"ALLOWED_HOSTS is a fixed list in {rel}; add your Ingress host or read it from the environment."
        )
    return notes


def _cors_notes(rel: str, text: str) -> list[str]:
    origins = re.search(r"allow_origins\s*=\s*\[([^\[\]]*)\]", text)
    values = re.findall(r"""["']([^"']+)["']""", origins.group(1)) if origins else []
    if values and "*" not in values:
        return [
            f"CORS in {rel} only allows {', '.join(values)}; add your deployed frontend origin."
        ]
    return []


def _code_env_vars(
    root: Path,
    backend_path: str | None,
    frontend_dir: Path | None,
    source_text: dict[Path, str],
) -> list[str]:
    if backend_path is None:
        return []
    backend_dir = root / backend_path
    nested_frontend = _nested_frontend(backend_dir, frontend_dir)
    names: set[str] = set()
    for path, text in source_text.items():
        in_backend = path.is_relative_to(backend_dir)
        if in_backend and not (
            nested_frontend and path.is_relative_to(nested_frontend)
        ):
            names.update(_env_names(path, text))
    return sorted(
        name
        for name in names - PLATFORM_ENV_NAMES
        if not name.startswith(("VITE_", "REACT_APP_", "NEXT_PUBLIC_"))
    )


def _nested_frontend(backend_dir: Path, frontend_dir: Path | None) -> Path | None:
    if frontend_dir is None or frontend_dir == backend_dir:
        return None
    return frontend_dir if frontend_dir.is_relative_to(backend_dir) else None


def _env_names(path: Path, text: str) -> set[str]:
    pattern = PY_ENV_PATTERN if path.suffix == ".py" else NODE_ENV_PATTERN
    names = {name for groups in pattern.findall(text) for name in groups if name}
    if path.suffix == ".py" and "dj_database_url.config(" in text:
        names.add("DATABASE_URL")
    return names


def _is_committed_env_file(name: str) -> bool:
    lowered = name.lower()
    if not (lowered.startswith(".env") or lowered.endswith(".env")):
        return False
    return not lowered.endswith(ENV_TEMPLATE_SUFFIXES)


def _node_runtime(directory: Path) -> dict:
    if (directory / PNPM_LOCK).is_file():
        return {
            "package_manager": "pnpm",
            "lockfile": PNPM_LOCK,
            "install_command": "pnpm install --frozen-lockfile",
        }
    if (directory / YARN_LOCK).is_file():
        return {
            "package_manager": "yarn",
            "lockfile": YARN_LOCK,
            "install_command": "yarn install --frozen-lockfile",
        }
    if (directory / PACKAGE_LOCK).is_file():
        return {
            "package_manager": "npm",
            "lockfile": PACKAGE_LOCK,
            "install_command": "npm ci",
        }
    return {
        "package_manager": "npm",
        "lockfile": None,
        "install_command": "npm install",
    }


def _existing_devops_files(rels: list[str]) -> list[str]:
    existing = {
        DEVOPS_MARKERS[Path(rel).name]
        for rel in rels
        if Path(rel).name in DEVOPS_MARKERS
    }
    existing.update(
        label
        for rel in rels
        for prefixes, suffixes, label in DEVOPS_PATH_RULES
        if rel.startswith(prefixes) and (not suffixes or rel.endswith(suffixes))
    )
    return sorted(existing)


def _missing_devops_files(existing: list[str]) -> list[str]:
    desired = [
        "Dockerfile",
        COMPOSE_FILE,
        "GitHub Actions workflow",
        "Kubernetes manifests",
        HELM_CHART,
        "Argo CD application",
        "Terraform",
        ENV_EXAMPLE,
        "README deployment guide",
        SECURITY_SCAN_CONFIG,
    ]
    return [item for item in desired if item not in existing]
