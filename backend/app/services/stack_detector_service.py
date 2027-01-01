import hashlib
import json
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from app.services import (
    compiled_app_service,
    node_app_service,
    python_app_service,
    unsupported_stack_service,
)
from app.services.compiled_app_service import GO_LISTEN
from app.services.dev_proxy_service import find_proxy
from app.services.frontend_api_service import PUBLIC_ENV_PREFIXES, describe_variables
from app.services.node_app_service import NODE_PORT, NodePackage, valid_port
from app.services.python_app_service import PythonApp
from app.services.python_settings_service import settings_variables
from app.services.service_settings import database_parts, redis_parts
from app.services.source_files import is_plain_folder, is_test_path, safe_read_text
from app.services.workspace_service import find_workspace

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

# The kinds of backends that have a template.
NODE, PYTHON, JAVA, GO = "node", "python", "java", "go"

SETUP_PY = "setup.py"
MANAGE_PY = "manage.py"
PRISMA_SUFFIX = ".prisma"
# The files that list the packages of a Python app.
PYTHON_PACKAGE_FILES = (REQUIREMENTS_TXT, PYPROJECT_TOML, "Pipfile", SETUP_PY)
PYTHON_MANIFESTS = {*PYTHON_PACKAGE_FILES, MANAGE_PY}
PYTHON_ENTRYPOINTS = {"main.py", "app.py"}
PREFERRED_BACKEND_DIRS = ("backend", "api", "server")
SOURCE_SUFFIXES = {".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs"}
COMPILED_SUFFIXES = {".go", ".java", ".kt", PRISMA_SUFFIX}
SPRING_SETTINGS = re.compile(r"application(?:-[\w-]{1,40})?\.(?:properties|ya?ml)")
MAX_SOURCE_FILES = 400
SOURCE_FILE_LIMIT = 200_000
DEFAULT_PYTHON_VERSION = (3, 12)
DOCKERFILE_NAMES = {"Dockerfile", "Dockerfile.frontend"}
# OpsForge writes files with these names into the folder of an app,
GENERATED_NAMES = {ENV_EXAMPLE, ".dockerignore", *DOCKERFILE_NAMES}
MANIFESTS = (
    "backend-deployment",
    "frontend-deployment",
    "services",
    "postgres-redis",
    "configmap",
    "ingress-hpa",
)
# and these files into the repository.
GENERATED_PATHS = {
    COMPOSE_FILE,
    "DEPLOYMENT.md",
    ".github/workflows/ci-cd.yml",
    "argocd/application.yaml",
    "docs/deployment-plan.md",
    "docs/risk-report.md",
    "helm/Chart.yaml",
    "helm/values.yaml",
    "k8s/namespace.yaml",
    "security/trivy.yaml",
    "terraform/terraform.tfvars.example",
    *(f"k8s/{name}.yaml" for name in MANIFESTS),
    *(f"helm/templates/{name}.yaml" for name in MANIFESTS),
    *(f"terraform/{name}.tf" for name in ("main", "outputs", "providers", "variables")),
}
MAX_EXISTING_PATHS = 100
IMAGE_USER_LINE = re.compile(
    r"(?im)^[ \t]*(?:FROM|USER|RUN[ \t]+(?:useradd|adduser))[ \t][^\r\n]*"
)
EXPOSE_LINE = re.compile(
    r"(?im)^[ \t]*EXPOSE[ \t]+(?:(?P<number>\d{1,5})\b|\$\{?(?P<name>[a-z_]\w{0,60}))"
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
    r"(?:import\.meta\.env|process\.env)\.((?:VITE|REACT_APP|NEXT_PUBLIC|VUE_APP)_[A-Z0-9_]+)"
)
JAVA_ENV_PATTERN = re.compile(
    r"""System\.getenv\(\s{0,9}"([A-Z][A-Z0-9_]{0,80})"|\$\{([A-Z][A-Z0-9_]{0,80})"""
)
ENV_PATTERNS = {
    ".py": PY_ENV_PATTERN,
    ".go": re.compile(r"""os\.(?:Getenv|LookupEnv)\("([A-Z][A-Z0-9_]{0,80})"\)"""),
    PRISMA_SUFFIX: re.compile(r"""\benv\("([A-Z][A-Z0-9_]{0,80})"\)"""),
    ".java": JAVA_ENV_PATTERN,
    ".kt": JAVA_ENV_PATTERN,
    ".properties": JAVA_ENV_PATTERN,
    ".yml": JAVA_ENV_PATTERN,
    ".yaml": JAVA_ENV_PATTERN,
}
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
    "PostgreSQL": ("pg", "postgres"),
    "MySQL": ("mysql", "mysql2"),
    "MongoDB": ("mongodb", "mongoose"),
}
NODE_CACHE_PACKAGES = ("redis", "ioredis")
NODE_UI_LIBRARIES = (("vue", "Vue"), (node_app_service.ANGULAR, "Angular"))
NODE_SERVERS = {"@nestjs/core": "NestJS", "express": "Express"}
PRISMA_PACKAGES = ("prisma", "@prisma/client")
NGINX_START = "nginx -g 'daemon off;'"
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
WSGI_SETTING = re.compile(r"""WSGI_APPLICATION\s*=\s*["']([\w.]+)\.application["']""")
PYTHON_VERSION = re.compile(r"(?:python-?)?(3\.\d{1,2})")
REQUIRES_PYTHON_BOUND = re.compile(r"(>=|~=|\^|==|>|<=|<)\s*(3\.\d{1,2})")


def is_ignored_path(path: Path) -> bool:
    return any(part in IGNORED_DIRS for part in path.parts)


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


def exposed_port(dockerfile: str) -> int | None:
    """The port that the last image of a Dockerfile says it listens on."""
    image = re.split(r"(?im)^[ \t]*FROM[ \t]", dockerfile)[-1]
    exposed = EXPOSE_LINE.search(image)
    if exposed is None:
        return None
    if exposed["number"]:
        return valid_port(exposed["number"])
    value = re.search(
        rf"(?im)^[ \t]*(?:ENV|ARG)[ \t](?:[^\r\n]{{0,300}}[ \t])?{exposed['name']}[= \t]['\"]?(\d{{2,5}})\b",
        dockerfile,
    )
    return valid_port(value[1]) if value else None


def _own_dockerfiles(rels: list[str], files: list[Path]) -> dict[str, dict]:
    texts = {
        rel: safe_read_text(path)
        for rel, path in zip(rels, files)
        if path.name in DOCKERFILE_NAMES
    }
    ports = {rel: exposed_port(text) for rel, text in texts.items()}
    return {
        "dockerfiles": {rel: image_fingerprint(text) for rel, text in texts.items()},
        "dockerfile_ports": {rel: port for rel, port in ports.items() if port},
    }


@dataclass
class _Scan:
    """What detect_project has learned so far about one repository."""

    root: Path
    files: list[Path]
    by_name: dict[str, Path]
    # The kind and the folder of the backend to use. Without one, the scan picks it.
    only: tuple[str, Path] | None = None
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
    node_server: NodePackage | None = None
    next_app: NodePackage | None = None
    uses_prisma: bool = False
    # The folders of apps in a language without a template.
    languages: dict[Path, str] = field(default_factory=dict)
    # What was recognised as a frontend or a backend without having a template.
    unsupported: dict[str, str] = field(default_factory=dict)

    @property
    def frontend_dir(self) -> Path | None:
        return None if self.frontend_path is None else self.root / self.frontend_path

    def may_use(self, kind: str, directory: Path) -> bool:
        return self.only in (None, (kind, directory))


def list_files(root: Path) -> list[Path]:
    return [
        p
        for p in root.rglob("*")
        if p.is_file() and not is_ignored_path(p.relative_to(root))
    ]


def detect_project(
    root: Path,
    files: list[Path] | None = None,
    only: tuple[str, Path] | None = None,
) -> dict:
    """How to build and run a repository.

    One with several backends is read once for each: `only` names the backend to use,
    and `files` are those without the other backends.
    """
    all_files = list_files(root)
    rels = [p.relative_to(root).as_posix() for p in all_files]
    files = all_files if files is None else files
    scan = _Scan(
        root=root,
        files=files,
        by_name={p.name: p for p in files},
        only=only,
        languages=unsupported_stack_service.languages_by_folder(files),
    )

    for package_file in (p for p in files if p.name == "package.json"):
        _scan_node_package(scan, package_file)
    scan.package_managers += [
        manager for lockfile, manager in NODE_LOCKFILES if lockfile in scan.by_name
    ]

    scan.source_text = _source_text(root, files)
    _finish_node_apps(scan)

    py_files = [p for p in files if p.name in PYTHON_MANIFESTS | PYTHON_ENTRYPOINTS]
    if py_files and (only is None or only[0] == PYTHON):
        _scan_python(scan, py_files)
    for marker, (stack_name, manager) in OTHER_LANGUAGE_MARKERS.items():
        if marker in scan.by_name:
            scan.stack.append(stack_name)
            scan.package_managers.append(manager)
    _scan_java(scan)
    _scan_go(scan)

    _scan_service_urls(scan)
    if "PostgreSQL" in scan.databases:
        _set_postgres_scheme(scan)
    port = _first_configured_port(files)
    if port is not None:
        scan.ports.setdefault("detected", port)
    _note_sqlite(scan)
    if scan.frontend_dir is not None and scan.frontend_runtime:
        _describe_page(scan)

    existing = _existing_devops_files(rels)
    without_template = _without_template(scan, py_files)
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
        "without_template": without_template,
        "code_env_vars": _code_env_vars(scan),
        "committed_env_files": sorted(
            rel for rel in rels if _is_committed_env_file(Path(rel).name)
        ),
        "existing_paths": _existing_paths(rels),
        **_own_dockerfiles(rels, all_files),
        "deployment_notes": list(dict.fromkeys(scan.deployment_notes)),
        "existing_devops_files": existing,
        "missing_devops_files": _missing_devops_files(existing),
        "file_count": len(all_files),
        "total_size": sum(p.stat().st_size for p in all_files),
    }


def _existing_paths(rels: list[str]) -> list[str]:
    """The files at a path that OpsForge may write to, and the README."""
    existing = [
        rel
        for rel in rels
        if Path(rel).name in GENERATED_NAMES
        or rel in GENERATED_PATHS
        or ("/" not in rel and rel.lower().startswith("readme"))
    ]
    # With very many of them, those near the top of the repository count.
    return sorted(existing, key=lambda rel: (rel.count("/"), rel))[:MAX_EXISTING_PATHS]


def _is_source(path: Path) -> bool:
    if path.suffix in SOURCE_SUFFIXES:
        return True
    settings = SPRING_SETTINGS.fullmatch(path.name)
    return bool(path.suffix in COMPILED_SUFFIXES or settings) and not is_test_path(path)


def _note_sqlite(scan: _Scan) -> None:
    # Next.js without a backend next to it stores the data itself.
    part = "backend" if scan.backend_path is not None else "frontend"
    has_server = part == "backend" or "server_env" in scan.frontend_runtime
    if scan.databases == {"SQLite"} and has_server:
        scan.deployment_notes.append(
            f"SQLite stores data inside the {part} container, so OpsForge runs a single "
            f"{part} replica without autoscaling. Move to PostgreSQL to scale out."
        )


def _source_text(root: Path, files: list[Path]) -> dict[Path, str]:
    paths = [
        path
        for path in files
        if _is_source(path.relative_to(root))
        and path.stat().st_size <= SOURCE_FILE_LIMIT
    ]
    return {
        path: safe_read_text(path, SOURCE_FILE_LIMIT)
        for path in paths[:MAX_SOURCE_FILES]
    }


def _without_template(scan: _Scan, py_files: list[Path]) -> dict[str, str]:
    """A message for the parts of the repository that get no files."""
    found = {
        "frontend": scan.frontend_path is not None,
        "backend": scan.backend_path is not None,
    }
    names = {
        "backend": next(iter(scan.languages.values()), None),
        "frontend": None,
        **scan.unsupported,
    }
    named = {part: name for part, name in names.items() if name and not found[part]}
    scan.stack += named.values()
    if not named and not any(found.values()):
        return _nothing_to_generate(scan, py_files)
    message = unsupported_stack_service.no_template_message
    return {part: message(name) for part, name in named.items()}


def _nothing_to_generate(scan: _Scan, py_files: list[Path]) -> dict[str, str]:
    message = unsupported_stack_service.no_template_message
    if scan.node_packages:
        return {"backend": message(unsupported_stack_service.OTHER_NODE_APP)}
    if py_files:
        return {"backend": message(unsupported_stack_service.OTHER_PYTHON_APP)}
    if "index.html" in scan.by_name:
        return {"frontend": message(unsupported_stack_service.PLAIN_HTML)}
    return {"backend": unsupported_stack_service.NOTHING_FOUND}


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
    package = NodePackage(
        package_file.parent,
        deps,
        {name: text for name, text in scripts.items() if isinstance(text, str)},
        data["main"] if isinstance(data.get("main"), str) else "",
    )
    server = unsupported_stack_service.first_named(NODE_SERVERS, deps)
    _detect_node_frontend(scan, package, rel_parent)
    # Next.js with a server of its own is one app, not a frontend and a backend.
    if server and "next" not in deps and scan.may_use(NODE, package.directory):
        scan.stack.append(server)
        scan.backend_path = rel_parent
        scan.ports["backend"] = NODE_PORT
        scan.node_server = package
    elif not server:
        _note_unsupported(scan, package)
    for database, names in NODE_DATABASE_PACKAGES.items():
        if any(name in deps for name in names):
            scan.databases.add(database)
    if any(name in deps for name in NODE_CACHE_PACKAGES):
        scan.cache.add("Redis")
    if any(name in deps for name in PRISMA_PACKAGES):
        scan.uses_prisma = True


def _note_unsupported(scan: _Scan, package: NodePackage) -> None:
    for part, names in (
        ("frontend", unsupported_stack_service.NODE_FRONTENDS),
        ("backend", unsupported_stack_service.NODE_SERVERS),
    ):
        name = unsupported_stack_service.first_named(names, package.dependencies)
        if name:
            scan.unsupported.setdefault(part, name)


def _detect_node_frontend(scan: _Scan, package: NodePackage, rel_parent: str) -> None:
    deps = package.dependencies
    other = unsupported_stack_service.first_named(
        unsupported_stack_service.NODE_FRONTENDS, deps
    )
    # Laravel and Rails use Vite for the scripts of the pages that they serve themselves.
    if other or package.directory in scan.languages:
        return
    if "next" in deps:
        scan.stack.append("Next.js")
        scan.frontend_path = rel_parent
        scan.ports["frontend"] = NODE_PORT
        scan.next_app = package
    elif _is_angular_app(package):
        _use_static_frontend(
            scan,
            package,
            node_app_service.ANGULAR_PORT,
            node_app_service.angular_output_folder(package.directory),
            node_app_service.NPM_BUILD,
        )
    elif "vite" in deps or (package.directory / "vite.config.js").exists():
        scan.stack.extend(["React" if "react" in deps else "Frontend", "Vite"])
        scan.frontend_path = rel_parent
        scan.ports["frontend"] = 5173
        scan.build_commands["frontend"] = node_app_service.NPM_BUILD
        scan.start_commands["frontend"] = NGINX_START
        scan.frontend_runtime = {}
    else:
        _detect_webpack_frontend(scan, package)
    scan.stack += [label for name, label in NODE_UI_LIBRARIES if name in deps]


def _is_angular_app(package: NodePackage) -> bool:
    return node_app_service.ANGULAR in package.dependencies and (
        "@angular/cli" in package.dependencies
        or (package.directory / "angular.json").is_file()
    )


def _detect_webpack_frontend(scan: _Scan, package: NodePackage) -> None:
    for tool, label, folder, port in node_app_service.STATIC_FRONTENDS:
        if tool in package.dependencies:
            scan.stack.append(label)
            build = node_app_service.static_build_command(package, tool)
            _use_static_frontend(scan, package, port, folder, build)


def _use_static_frontend(
    scan: _Scan, package: NodePackage, port: int, folder: str, build: str
) -> None:
    if scan.frontend_path is not None:
        return  # The repository has another frontend, which is already in use.
    scan.frontend_path = _relative_dir(scan.root, package.directory)
    scan.ports["frontend"] = port
    scan.build_commands["frontend"] = build
    scan.start_commands["frontend"] = NGINX_START
    scan.frontend_runtime = {"output_dir": folder}


def _finish_node_apps(scan: _Scan) -> None:
    """Add what the code and not only package.json tells about the Node apps."""
    if scan.uses_prisma:
        schemas = [
            text
            for path, text in scan.source_text.items()
            if path.suffix == PRISMA_SUFFIX
        ]
        scan.databases |= (
            node_app_service.prisma_databases(schemas) if schemas else {"PostgreSQL"}
        )
    if scan.node_server is not None:
        _finish_node_server(scan, scan.node_server)
    if scan.next_app is not None and scan.next_app.directory == scan.frontend_dir:
        _finish_next_app(scan, scan.next_app)
    elif scan.frontend_dir is not None:
        installation = _node_installation(scan, scan.frontend_dir)
        scan.frontend_runtime = {**installation, **scan.frontend_runtime}


def _finish_node_server(scan: _Scan, package: NodePackage) -> None:
    sources = node_app_service.server_sources(package, _backend_sources(scan))
    port = node_app_service.find_port(package, sources)
    prisma = _generates_prisma_client(scan, package)
    build = node_app_service.build_command(package, prisma=prisma)
    if build:
        scan.build_commands["backend"] = build
    scan.ports["backend"] = port.number
    scan.start_commands["backend"] = node_app_service.start_command(package)
    scan.backend_runtime = {
        **_node_installation(scan, package.directory),
        "start_command": scan.start_commands["backend"],
        **node_app_service.server_runtime(package, port, build, prisma=prisma),
    }
    if not port.found:
        scan.deployment_notes.append(
            f"The port of the backend was not found, so the files use {NODE_PORT}."
        )


def _finish_next_app(scan: _Scan, package: NodePackage) -> None:
    prisma = _generates_prisma_client(scan, package)
    build = node_app_service.next_build_command(package, prisma=prisma)
    scan.build_commands["frontend"] = build
    runtime = _node_installation(scan, package.directory)
    if node_app_service.exports_static_files(package):
        scan.start_commands["frontend"] = NGINX_START
        scan.frontend_runtime = {
            **runtime,
            "output_dir": node_app_service.NEXT_EXPORT_FOLDER,
        }
        return
    sources = {
        path: text
        for path, text in scan.source_text.items()
        if path.is_relative_to(package.directory)
    }
    port = node_app_service.next_port(
        package, node_app_service.server_sources(package, sources)
    )
    names = {name for path, text in sources.items() for name in _env_names(path, text)}
    scan.ports["frontend"] = port.number
    scan.start_commands["frontend"] = node_app_service.next_start_command(package)
    scan.frontend_runtime = {
        **runtime,
        "output_dir": node_app_service.NEXT_BUILD_FOLDER,
        "server_env": _private_env_names(names),
        **node_app_service.server_runtime(package, port, "", prisma=prisma),
    }


def _generates_prisma_client(scan: _Scan, package: NodePackage) -> bool:
    return any(name in package.dependencies for name in PRISMA_PACKAGES) and any(
        path.suffix == PRISMA_SUFFIX and path.is_relative_to(package.directory)
        for path in scan.source_text
    )


def _scan_python(scan: _Scan, py_files: list[Path]) -> None:
    if scan.only is None:
        backend_dir = _python_root(scan.root, py_files)
    else:
        backend_dir = scan.only[1]
        py_files = [path for path in py_files if path.is_relative_to(backend_dir)]
    scan.dependency_text = python_dependency_text(scan.root, backend_dir)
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
            "start_command": _python_start_command(framework, backend_dir, scan),
        }
        packages = python_app_service.system_packages(scan.dependency_text)
        if packages:
            scan.backend_runtime["system_packages"] = packages
        scan.build_commands["backend"] = scan.backend_runtime["install_command"]
        scan.start_commands["backend"] = scan.backend_runtime["start_command"]
        scan.deployment_notes.extend(
            _python_app_notes(framework, scan.root, scan.python_sources)
        )
    else:
        _note_python_app(scan)
    for database, packages in PYTHON_DATABASE_PACKAGES.items():
        if any(_has_package(scan.dependency_text, name) for name in packages):
            scan.databases.add(database)
    if any(_has_package(scan.dependency_text, name) for name in PYTHON_CACHE_PACKAGES):
        scan.cache.add("Redis")


def _note_python_app(scan: _Scan) -> None:
    for package, name in unsupported_stack_service.PYTHON_APPS.items():
        if _has_package(scan.dependency_text, package):
            scan.unsupported.setdefault("backend", name)


def _python_framework(scan: _Scan, py_text: str) -> str | None:
    found = {
        "FastAPI": bool(re.search(r"fastapi|FastAPI", py_text)),
        "Flask": bool(re.search(r"flask|Flask", py_text)),
        "Django": MANAGE_PY in scan.by_name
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
            if path.name == marker and scan.may_use(JAVA, path.parent)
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
    scan.dependency_text = "\n".join(
        safe_read_text(path)
        for path in scan.files
        if path.name in JAVA_MARKERS and path.is_relative_to(directory)
    )
    scan.databases |= compiled_app_service.java_databases(scan.dependency_text)
    scan.deployment_notes.append(
        "The build has to create a JAR that runs with `java -jar`, as Spring Boot does."
    )


def _scan_go(scan: _Scan) -> None:
    modules = [
        path
        for path in scan.files
        if path.name == "go.mod" and scan.may_use(GO, path.parent)
    ]
    if not modules or scan.backend_path is not None:
        return
    module = min(modules, key=lambda path: len(path.parts))
    directory = module.parent
    commands = _go_commands(scan, directory)
    package = _go_package(commands, directory.name)
    module_text = safe_read_text(module)
    packages = [
        text
        for path, text in scan.source_text.items()
        if path.suffix == ".go"
        and path.is_relative_to(directory)
        and not GO_MAIN.search(text)
    ]
    port = compiled_app_service.go_port(commands.get(package, ""), packages)
    scan.databases |= compiled_app_service.go_databases(module_text)
    if compiled_app_service.go_uses_redis(module_text):
        scan.cache.add("Redis")
    scan.backend_path = _relative_dir(scan.root, directory)
    scan.ports["backend"] = port or GO_PORT
    scan.build_commands["backend"] = f"go build -o /app/server {package}"
    scan.start_commands["backend"] = "./server"
    scan.backend_runtime = {
        "package_manager": "go",
        "install_command": scan.build_commands["backend"],
        "start_command": scan.start_commands["backend"],
        "go_version": _go_version(module_text),
        **compiled_app_service.go_runtime(
            directory, [commands.get(package, ""), *packages], port
        ),
    }
    if len(commands) > 1:
        scan.deployment_notes.append(
            f"The repository has {len(commands)} Go programs. The image runs `{package}`; "
            "change the build command in the Dockerfile to run another one."
        )
    if port is None and "port_default" not in scan.backend_runtime:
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
    """How the backend expects the address of its database to start."""
    if "python_version" in scan.backend_runtime:
        _set_python_postgres_scheme(scan)
    elif (
        "java_version" in scan.backend_runtime
        and compiled_app_service.SPRING in scan.dependency_text
    ):
        scan.backend_runtime["database_url_scheme"] = (
            compiled_app_service.SPRING_DATABASE_SCHEME
        )


def _set_python_postgres_scheme(scan: _Scan) -> None:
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


def _describe_page(scan: _Scan) -> None:
    """Add what the page needs to be built, and how it reaches its backend."""
    sources = [
        text
        for path, text in scan.source_text.items()
        if path.is_relative_to(scan.frontend_dir)
    ]
    names = sorted(
        {name for text in sources for name in PUBLIC_ENV_PATTERN.findall(text)}
    )
    scan.frontend_runtime |= {
        "build_env": names,
        **describe_variables(scan.frontend_dir, names, sources),
        **find_proxy(scan.frontend_dir),
    }


def _relative_dir(root: Path, directory: Path) -> str:
    return directory.relative_to(root).as_posix()


def _python_root(root: Path, candidates: list[Path]) -> Path:
    manifests = [p for p in candidates if p.name in PYTHON_MANIFESTS] or candidates

    def rank(path: Path) -> tuple[bool, int, str]:
        rel = path.parent.relative_to(root)
        preferred = any(part in PREFERRED_BACKEND_DIRS for part in rel.parts)
        return (not preferred, len(rel.parts), rel.as_posix())

    chosen = min(manifests, key=rank).parent
    # The packages can be listed further out than the code, for example in the top folder.
    folders = [chosen, *chosen.parents]
    return next(
        (
            folder
            for folder in folders[: folders.index(root) + 1]
            if lists_python_packages(folder)
        ),
        chosen,
    )


def lists_python_packages(directory: Path) -> bool:
    return (
        any((directory / name).is_file() for name in PYTHON_PACKAGE_FILES)
        or python_app_service.requirements_file(directory) is not None
    )


def python_dependency_text(root: Path, backend_dir: Path) -> str:
    paths = [backend_dir / name for name in PYTHON_PACKAGE_FILES]
    if not paths[0].is_file():
        paths.append(python_app_service.requirements_file(backend_dir) or paths[0])
    return "\n".join(
        python_app_service.requirements_text(path, root)
        if path.suffix == ".txt"
        else safe_read_text(path)
        for path in paths
        if path.is_file()
    )


def _has_package(text: str, name: str) -> bool:
    return bool(
        re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE)
    )


def _python_dependencies(backend_dir: Path) -> dict:
    def has(name: str) -> bool:
        return (backend_dir / name).is_file()

    if has(REQUIREMENTS_TXT):
        return _pip_dependencies(backend_dir, backend_dir / REQUIREMENTS_TXT)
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
    requirements = python_app_service.requirements_file(backend_dir)
    # Without dependencies, pyproject.toml only holds the settings of tools.
    listed = has(PYPROJECT_TOML) and "dependencies" in safe_read_text(
        backend_dir / PYPROJECT_TOML
    )
    if requirements is not None and not listed:
        return _pip_dependencies(backend_dir, requirements)
    if has(PYPROJECT_TOML):
        return {
            "package_manager": "pyproject",
            "dependency_files": [PYPROJECT_TOML],
            "install_command": "pip install --no-cache-dir uv && uv pip install --system --no-cache -r pyproject.toml",
        }
    return {"package_manager": "pip", "dependency_files": [], "install_command": ""}


def _pip_dependencies(backend_dir: Path, requirements: Path) -> dict:
    name = requirements.relative_to(backend_dir).as_posix()
    dependencies = {
        "package_manager": "pip",
        "dependency_files": [name],
        "install_command": f"pip install --no-cache-dir -r {name}",
    }
    in_a_folder = requirements.parent != backend_dir
    if in_a_folder or python_app_service.needs_source(safe_read_text(requirements)):
        dependencies |= {"dependency_files": [], "install_with_source": True}
    return dependencies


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


def _python_start_command(framework: str, backend_dir: Path, scan: _Scan) -> str:
    has_gunicorn = _has_package(scan.dependency_text, "gunicorn")
    if framework == "FastAPI":
        return _fastapi_start_command(backend_dir, scan)
    if framework == "Django":
        return _django_start_command(backend_dir, scan, has_gunicorn)
    if framework == "Flask":
        return _flask_start_command(backend_dir, scan, has_gunicorn)
    return ""


def _django_start_command(backend_dir: Path, scan: _Scan, has_gunicorn: bool) -> str:
    sources = scan.python_sources
    manage = [
        path.parent
        for path in scan.files
        if path.name == MANAGE_PY and path.is_relative_to(backend_dir)
    ]
    folder = min(manage, key=lambda path: (len(path.parts), path), default=backend_dir)
    settings_text = next(
        (text for text in sources.values() if WSGI_SETTING.search(text)), ""
    )
    wsgi = WSGI_SETTING.search(settings_text)
    module = wsgi.group(1) if wsgi else None
    if module is None:
        wsgi_file = next(
            (
                path
                for path in sources
                if path.name == "wsgi.py" and path.is_relative_to(folder)
            ),
            None,
        )
        module = (
            python_app_service.module_name(wsgi_file, folder) if wsgi_file else None
        )
    relative = folder.relative_to(backend_dir).as_posix()
    steps = [f"cd {relative}"] if relative != "." and is_plain_folder(relative) else []
    steps.append("python manage.py migrate --noinput")
    if "STATIC_ROOT" in settings_text:
        steps.append("python manage.py collectstatic --noinput")
    if has_gunicorn and module:
        steps.append(f"gunicorn {module}:application --bind 0.0.0.0:8000")
    else:
        steps.append("python manage.py runserver 0.0.0.0:8000")
    return " && ".join(steps)


def _flask_start_command(backend_dir: Path, scan: _Scan, has_gunicorn: bool) -> str:
    app = python_app_service.find_app(
        backend_dir, scan.python_sources, scan.dependency_text, "Flask"
    ) or PythonApp(backend_dir, "app:app")
    if has_gunicorn:
        target = f"'{app.target}()'" if app.factory else app.target
        command = f"gunicorn {target} --bind 0.0.0.0:5000"
    else:
        command = f"flask --app {app.target} run --host 0.0.0.0 --port 5000"
    return python_app_service.in_folder(command, app, backend_dir)


def _fastapi_start_command(backend_dir: Path, scan: _Scan) -> str:
    app = _fastapi_app(backend_dir, scan)
    factory = " --factory" if app.factory else ""
    command = f"uvicorn {app.target}{factory} --host 0.0.0.0 --port 8000"
    return python_app_service.in_folder(command, app, backend_dir)


def _fastapi_app(backend_dir: Path, scan: _Scan) -> PythonApp:
    sources = scan.python_sources
    commands = [(UVICORN_RUN, text) for text in sources.values()]
    commands += [
        (UVICORN_CLI, safe_read_text(backend_dir / name, 20_000))
        for name in ("Procfile", "start.sh", "entrypoint.sh", "run.sh")
        if (backend_dir / name).is_file()
    ]
    for pattern, text in commands:
        match = pattern.search(text)
        if match:
            return python_app_service.app_of_command(
                backend_dir, sources, match.group(1)
            )
    default = "main:app" if (backend_dir / "main.py").is_file() else "app.main:app"
    return python_app_service.find_app(
        backend_dir, sources, scan.dependency_text, "FastAPI"
    ) or PythonApp(backend_dir, default)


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


def _backend_sources(scan: _Scan) -> dict[Path, str]:
    """The code of the backend, without a frontend in one of its folders."""
    backend_dir = scan.root / scan.backend_path
    nested_frontend = _nested_frontend(backend_dir, scan.frontend_dir)
    return {
        path: text
        for path, text in scan.source_text.items()
        if path.is_relative_to(backend_dir)
        and not (nested_frontend and path.is_relative_to(nested_frontend))
    }


def _code_env_vars(scan: _Scan) -> list[str]:
    names = set(scan.frontend_runtime.get("server_env") or [])
    if scan.backend_path is not None:
        sources = _backend_sources(scan)
        for path, text in sources.items():
            names |= _env_names(path, text)
        names |= _settings_names(scan, sources)
    return _private_env_names(names)


def _settings_names(scan: _Scan, sources: dict[Path, str]) -> set[str]:
    """What the app reads through a settings library and cannot start or be safe without."""
    texts = [
        text
        for path, text in sources.items()
        if path.suffix == ".py" and not is_test_path(path.relative_to(scan.root))
    ]
    variables = settings_variables(texts)
    names = list(variables)
    # The address of the database next to the app is known, and no default can be right.
    provided: set[str] = set()
    if "PostgreSQL" in scan.databases:
        only_database = not scan.databases & {"MySQL", "MongoDB"}
        provided |= database_parts(names, only_database=only_database).keys()
    if "Redis" in scan.cache:
        provided |= redis_parts(names).keys()
    return {name for name, needed in variables.items() if needed} | provided


def _private_env_names(names: set[str]) -> list[str]:
    return sorted(
        name
        for name in names - PLATFORM_ENV_NAMES
        if not name.startswith(PUBLIC_ENV_PREFIXES)
    )


def _nested_frontend(backend_dir: Path, frontend_dir: Path | None) -> Path | None:
    if frontend_dir is None or frontend_dir == backend_dir:
        return None
    return frontend_dir if frontend_dir.is_relative_to(backend_dir) else None


def _env_names(path: Path, text: str) -> set[str]:
    pattern = ENV_PATTERNS.get(path.suffix, NODE_ENV_PATTERN)
    names = {match[match.lastindex] for match in pattern.finditer(text)}
    if path.suffix == ".py" and "dj_database_url.config(" in text:
        names.add("DATABASE_URL")
    return names


def _is_committed_env_file(name: str) -> bool:
    lowered = name.lower()
    if not (lowered.startswith(".env") or lowered.endswith(".env")):
        return False
    return not lowered.endswith(ENV_TEMPLATE_SUFFIXES)


def _node_installation(scan: _Scan, directory: Path) -> dict:
    """How the packages of an app get installed, in its own folder or in its workspace."""
    workspace = find_workspace(scan.root, directory, scan.files)
    if workspace is None:
        return _node_runtime(directory)
    return {
        **_node_runtime(workspace.directory),
        "install_with_source": True,
        "workspace": _relative_dir(scan.root, workspace.directory),
        "workspace_builds": workspace.builds,
    }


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
