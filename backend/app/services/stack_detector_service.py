import json
import re
import tomllib
from pathlib import Path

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
    "docker-compose.yml": "docker-compose.yml",
    "docker-compose.yaml": "docker-compose.yml",
    "Chart.yaml": "Helm chart",
    "values.yaml": "Helm chart",
    ".env.example": ".env.example",
    "trivy.yaml": "Security scan configuration",
    ".trivyignore": "Security scan configuration",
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
    "requirements.txt",
    "pyproject.toml",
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
PRESERVED_FILE_NAMES = {".env.example", ".dockerignore"}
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


def detect_project(root: Path) -> dict:
    files = [
        p
        for p in root.rglob("*")
        if p.is_file() and not is_ignored_path(p.relative_to(root))
    ]
    rels = [p.relative_to(root).as_posix() for p in files]
    by_name = {p.name: p for p in files}
    stack: list[str] = []
    package_managers: list[str] = []
    frontend_path = None
    backend_path = None
    build_commands: dict[str, str] = {}
    start_commands: dict[str, str] = {}
    ports: dict[str, int] = {}
    databases: set[str] = set()
    cache: set[str] = set()
    node_packages: dict[str, dict] = {}
    backend_runtime: dict = {}
    frontend_runtime: dict = {}
    deployment_notes: list[str] = []
    dependency_text = ""
    python_sources: dict[Path, str] = {}

    package_files = [p for p in files if p.name == "package.json"]
    for package_file in package_files:
        rel_parent = package_file.parent.relative_to(root).as_posix()
        data = {}
        try:
            data = json.loads(safe_read_text(package_file) or "{}")
        except json.JSONDecodeError:
            data = {}
        if not isinstance(data, dict):
            continue
        deps = {
            name: version
            for field in ("dependencies", "devDependencies")
            if isinstance(data.get(field), dict)
            for name, version in data[field].items()
        }
        scripts = data.get("scripts", {})
        if not isinstance(scripts, dict):
            scripts = {}
        node_packages[rel_parent] = {
            "scripts": sorted(
                name
                for name in scripts
                if re.fullmatch(r"[\w:-]{1,64}", name, re.ASCII)
            ),
            "versions": {
                name: version
                for name, version in sorted(deps.items())
                if name in NODE_STACK_PACKAGES
                and isinstance(version, str)
                and re.fullmatch(r"[0-9A-Za-z.^~<>=*|+ -]{1,64}", version)
            },
        }
        if "vite" in deps or (package_file.parent / "vite.config.js").exists():
            stack.extend(["React" if "react" in deps else "Frontend", "Vite"])
            frontend_path = rel_parent
            ports["frontend"] = 5173
            build_commands["frontend"] = "npm run build"
            start_commands["frontend"] = "nginx -g 'daemon off;'"
            frontend_runtime = _node_runtime(package_file.parent)
        if "next" in deps:
            stack.append("Next.js")
            frontend_path = rel_parent
            ports["frontend"] = 3000
            frontend_runtime = _node_runtime(package_file.parent)
        if "vue" in deps:
            stack.append("Vue")
        if "@angular/core" in deps:
            stack.append("Angular")
        if "express" in deps or "@nestjs/core" in deps:
            stack.append("Express" if "express" in deps else "NestJS")
            backend_path = rel_parent
            ports["backend"] = 3000
            start_commands["backend"] = scripts.get("start", "npm start")
            backend_runtime = {
                **_node_runtime(package_file.parent),
                "start_command": start_commands["backend"],
            }
        if "pg" in deps or "postgres" in deps or "prisma" in deps:
            databases.add("PostgreSQL")
        if "mysql" in deps or "mysql2" in deps:
            databases.add("MySQL")
        if "mongodb" in deps or "mongoose" in deps:
            databases.add("MongoDB")
        if "redis" in deps or "ioredis" in deps:
            cache.add("Redis")

    if "package-lock.json" in by_name:
        package_managers.append("npm")
    if "yarn.lock" in by_name:
        package_managers.append("yarn")
    if "pnpm-lock.yaml" in by_name:
        package_managers.append("pnpm")

    source_files = [
        p
        for p in files
        if p.suffix in SOURCE_SUFFIXES and p.stat().st_size <= SOURCE_FILE_LIMIT
    ][:MAX_SOURCE_FILES]
    source_text = {p: safe_read_text(p, SOURCE_FILE_LIMIT) for p in source_files}

    py_files = [p for p in files if p.name in PYTHON_MANIFESTS | PYTHON_ENTRYPOINTS]
    if py_files:
        backend_dir = _python_root(root, py_files)
        dependency_text = _python_dependency_text(backend_dir)
        py_text = dependency_text + "\n".join(safe_read_text(p) for p in py_files[:12])
        package_managers.append(
            "pip"
            if "requirements.txt" in by_name
            else "poetry"
            if "poetry.lock" in by_name
            else "uv"
            if "uv.lock" in by_name
            else "python"
        )
        python_sources = {
            path: text
            for path, text in source_text.items()
            if path.suffix == ".py" and path.is_relative_to(backend_dir)
        }
        framework = None
        if re.search(r"fastapi|FastAPI", py_text):
            stack.append("FastAPI")
            framework = framework or "FastAPI"
            ports["backend"] = 8000
        if re.search(r"flask|Flask", py_text):
            stack.append("Flask")
            framework = framework or "Flask"
            ports["backend"] = 5000
        if "manage.py" in by_name or re.search(r"django", py_text, re.I):
            stack.append("Django")
            framework = framework or "Django"
            ports["backend"] = 8000
        if framework:
            backend_path = _relative_dir(root, backend_dir)
            backend_runtime = {
                **_python_dependencies(backend_dir),
                "python_version": _python_version(root, backend_dir),
                "start_command": _python_start_command(
                    framework, backend_dir, python_sources, dependency_text
                ),
            }
            build_commands["backend"] = backend_runtime["install_command"]
            start_commands["backend"] = backend_runtime["start_command"]
            deployment_notes.extend(_python_app_notes(framework, root, python_sources))
        for database, packages in PYTHON_DATABASE_PACKAGES.items():
            if any(_has_package(dependency_text, name) for name in packages):
                databases.add(database)
        if any(_has_package(dependency_text, name) for name in PYTHON_CACHE_PACKAGES):
            cache.add("Redis")

    if "go.mod" in by_name:
        stack.append("Go")
        package_managers.append("go modules")
    if "pom.xml" in by_name:
        stack.append("Java Maven")
        package_managers.append("maven")
    if "build.gradle" in by_name:
        stack.append("Java Gradle")
        package_managers.append("gradle")

    for text in source_text.values():
        for database, pattern in DATABASE_URL_PATTERNS.items():
            if pattern.search(text):
                databases.add(database)
        if REDIS_URL_PATTERN.search(text):
            cache.add("Redis")

    if py_files and backend_runtime.get("python_version") and "PostgreSQL" in databases:
        scheme = _postgres_url_scheme(dependency_text, python_sources)
        backend_runtime["database_url_scheme"] = scheme
        if scheme == "postgresql" and any(
            "create_async_engine" in text for text in python_sources.values()
        ):
            deployment_notes.append(
                "The app uses async SQLAlchemy but has no async PostgreSQL driver; "
                "add asyncpg to its dependencies before using PostgreSQL."
            )

    full_text = "\n".join(safe_read_text(p, 80_000) for p in files[:80])
    for match in re.finditer(r"(?i)port\s*[:=]\s*['\"]?(\d{2,5})", full_text):
        value = int(match.group(1))
        if 1 < value < 65536:
            ports.setdefault("detected", value)

    if databases == {"SQLite"} and backend_path is not None:
        deployment_notes.append(
            "SQLite stores data inside the backend container, so OpsForge runs a single "
            "backend replica without autoscaling. Move to PostgreSQL to scale out."
        )

    frontend_dir = root / frontend_path if frontend_path is not None else None
    if frontend_dir is not None and frontend_runtime:
        frontend_runtime["build_env"] = sorted(
            {
                name
                for path, text in source_text.items()
                if path.is_relative_to(frontend_dir)
                for name in PUBLIC_ENV_PATTERN.findall(text)
            }
        )

    existing = _existing_devops_files(rels)
    missing = _missing_devops_files(existing)
    detected_type = (
        "fullstack"
        if frontend_path is not None and backend_path is not None
        else "frontend"
        if frontend_path is not None
        else "backend"
        if backend_path is not None
        else "unknown"
    )
    return {
        "detected_project_type": detected_type,
        "detected_stack": list(dict.fromkeys(stack)) or ["Unknown"],
        "frontend_path": frontend_path,
        "backend_path": backend_path,
        "package_manager": " + ".join(dict.fromkeys(package_managers)) or None,
        "build_commands": build_commands,
        "start_commands": start_commands,
        "detected_ports": ports,
        "detected_databases": sorted(databases),
        "detected_cache": sorted(cache),
        "node_packages": node_packages,
        "backend_runtime": backend_runtime,
        "frontend_runtime": frontend_runtime,
        "code_env_vars": _code_env_vars(root, backend_path, frontend_dir, source_text),
        "committed_env_files": sorted(
            rel for rel in rels if _is_committed_env_file(Path(rel).name)
        ),
        "existing_paths": sorted(
            rel
            for rel in rels
            if Path(rel).name in PRESERVED_FILE_NAMES
            or ("/" not in rel and rel.lower().startswith("readme"))
        )[:100],
        "deployment_notes": list(dict.fromkeys(deployment_notes)),
        "existing_devops_files": existing,
        "missing_devops_files": missing,
        "file_count": len(files),
        "total_size": sum(p.stat().st_size for p in files),
    }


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
        for name in ("requirements.txt", "pyproject.toml", "Pipfile", "setup.py")
        if (backend_dir / name).is_file()
    )


def _has_package(text: str, name: str) -> bool:
    return bool(
        re.search(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.IGNORECASE)
    )


def _python_dependencies(backend_dir: Path) -> dict:
    def has(name: str) -> bool:
        return (backend_dir / name).is_file()

    if has("requirements.txt"):
        return {
            "package_manager": "pip",
            "dependency_files": ["requirements.txt"],
            "install_command": "pip install --no-cache-dir -r requirements.txt",
        }
    if has("pyproject.toml") and has("uv.lock"):
        return {
            "package_manager": "uv",
            "dependency_files": ["pyproject.toml", "uv.lock"],
            "install_command": "pip install --no-cache-dir uv && uv sync --frozen --no-dev --no-install-project",
        }
    if has("pyproject.toml") and has("poetry.lock"):
        return {
            "package_manager": "poetry",
            "dependency_files": ["pyproject.toml", "poetry.lock"],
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
    if has("pyproject.toml"):
        return {
            "package_manager": "pyproject",
            "dependency_files": ["pyproject.toml"],
            "install_command": "pip install --no-cache-dir uv && uv pip install --system --no-cache -r pyproject.toml",
        }
    return {"package_manager": "pip", "dependency_files": [], "install_command": ""}


def _python_version(root: Path, backend_dir: Path) -> str:
    for directory in dict.fromkeys((backend_dir, root)):
        for name in (".python-version", "runtime.txt"):
            path = directory / name
            if path.is_file():
                match = PYTHON_VERSION.search(safe_read_text(path, 1_000))
                if match and _version_tuple(match.group(1)):
                    return match.group(1)
    pyproject = backend_dir / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(safe_read_text(pyproject))
        except tomllib.TOMLDecodeError:
            data = {}
        requirement = (data.get("project") or {}).get("requires-python") or (
            (data.get("tool") or {}).get("poetry", {}).get("dependencies", {})
        ).get("python")
        if isinstance(requirement, str):
            return _version_for_requirement(requirement)
    return _format_version(DEFAULT_PYTHON_VERSION)


def _format_version(version: tuple[int, int]) -> str:
    return f"{version[0]}.{version[1]}"


def _version_tuple(value: str) -> tuple[int, int] | None:
    major, _, minor = value.partition(".")
    if major == "3" and minor.isdigit() and 8 <= int(minor) <= 20:
        return (3, int(minor))
    return None


def _version_for_requirement(requirement: str) -> str:
    lower = highest = None
    for operator, value in REQUIRES_PYTHON_BOUND.findall(requirement):
        version = _version_tuple(value)
        if version is None:
            continue
        if operator == "==":
            return _format_version(version)
        if operator == "<":
            highest = (3, version[1] - 1)
        elif operator == "<=":
            highest = version
        else:
            lower = max(lower, version) if lower else version
    chosen = max(lower or DEFAULT_PYTHON_VERSION, DEFAULT_PYTHON_VERSION)
    if highest and chosen > highest:
        chosen = max(highest, lower) if lower else highest
    return _format_version(chosen)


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
    if framework == "Flask":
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
    return ""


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
            if re.search(r"^DEBUG\s*=\s*True\b", text, re.M):
                notes.append(
                    f"DEBUG is hard-coded to True in {rel}; read it from the environment before deploying."
                )
            if re.search(r"""^SECRET_KEY\s*=\s*["']""", text, re.M):
                notes.append(
                    f"SECRET_KEY is hard-coded in {rel}; move it to an environment variable and rotate it."
                )
            hosts = re.search(r"^ALLOWED_HOSTS\s*=\s*\[(.*?)\]", text, re.M | re.S)
            if hosts and not re.search(r"\*|os\.|env", hosts.group(1)):
                notes.append(
                    f"ALLOWED_HOSTS is a fixed list in {rel}; add your Ingress host or read it from the environment."
                )
        origins = re.search(r"allow_origins\s*=\s*\[(.*?)\]", text, re.S)
        if origins:
            values = re.findall(r"""["']([^"']+)["']""", origins.group(1))
            if values and "*" not in values:
                notes.append(
                    f"CORS in {rel} only allows {', '.join(values)}; add your deployed frontend origin."
                )
    return notes


def _code_env_vars(
    root: Path,
    backend_path: str | None,
    frontend_dir: Path | None,
    source_text: dict[Path, str],
) -> list[str]:
    if backend_path is None:
        return []
    backend_dir = root / backend_path
    nested_frontend = (
        frontend_dir
        if frontend_dir is not None
        and frontend_dir != backend_dir
        and frontend_dir.is_relative_to(backend_dir)
        else None
    )
    names: set[str] = set()
    for path, text in source_text.items():
        if not path.is_relative_to(backend_dir):
            continue
        if nested_frontend is not None and path.is_relative_to(nested_frontend):
            continue
        pattern = PY_ENV_PATTERN if path.suffix == ".py" else NODE_ENV_PATTERN
        for groups in pattern.findall(text):
            names.update(name for name in groups if name)
        if path.suffix == ".py" and "dj_database_url.config(" in text:
            names.add("DATABASE_URL")
    return sorted(
        name
        for name in names - PLATFORM_ENV_NAMES
        if not name.startswith(("VITE_", "REACT_APP_", "NEXT_PUBLIC_"))
    )


def _is_committed_env_file(name: str) -> bool:
    lowered = name.lower()
    if not (lowered.startswith(".env") or lowered.endswith(".env")):
        return False
    return not lowered.endswith(ENV_TEMPLATE_SUFFIXES)


def _node_runtime(directory: Path) -> dict:
    if (directory / "pnpm-lock.yaml").is_file():
        return {
            "package_manager": "pnpm",
            "lockfile": "pnpm-lock.yaml",
            "install_command": "pnpm install --frozen-lockfile",
        }
    if (directory / "yarn.lock").is_file():
        return {
            "package_manager": "yarn",
            "lockfile": "yarn.lock",
            "install_command": "yarn install --frozen-lockfile",
        }
    if (directory / "package-lock.json").is_file():
        return {
            "package_manager": "npm",
            "lockfile": "package-lock.json",
            "install_command": "npm ci",
        }
    return {
        "package_manager": "npm",
        "lockfile": None,
        "install_command": "npm install",
    }


def _existing_devops_files(rels: list[str]) -> list[str]:
    existing = set()
    for rel in rels:
        name = Path(rel).name
        if name in DEVOPS_MARKERS:
            existing.add(DEVOPS_MARKERS[name])
        if rel.startswith(".github/workflows/"):
            existing.add("GitHub Actions workflow")
        if rel.startswith("k8s/") and rel.endswith((".yaml", ".yml")):
            existing.add("Kubernetes manifests")
        if rel.startswith("helm/") or rel.startswith("charts/"):
            existing.add("Helm chart")
        if rel.startswith("argocd/"):
            existing.add("Argo CD application")
        if rel.startswith("terraform/") and rel.endswith(".tf"):
            existing.add("Terraform")
    return sorted(existing)


def _missing_devops_files(existing: list[str]) -> list[str]:
    desired = [
        "Dockerfile",
        "docker-compose.yml",
        "GitHub Actions workflow",
        "Kubernetes manifests",
        "Helm chart",
        "Argo CD application",
        "Terraform",
        ".env.example",
        "README deployment guide",
        "Security scan configuration",
    ]
    return [item for item in desired if item not in existing]
