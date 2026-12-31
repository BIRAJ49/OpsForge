import json
from pathlib import Path

import pytest

from app.services.stack_detector_service import detect_project


def _write(root: Path, files: dict[str, str]) -> Path:
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


def test_express_backend_with_postgres_and_redis(tmp_path):
    package = {
        "name": "api",
        "scripts": {"start": "node src/index.js", "build": "tsc"},
        "dependencies": {"express": "^4.19.0", "pg": "^8.11.0", "ioredis": "^5.4.0"},
    }
    root = _write(
        tmp_path,
        {
            "package.json": json.dumps(package),
            "package-lock.json": '{"lockfileVersion":3}',
            "src/index.js": "const url = process.env.DATABASE_URL\n"
            "const secret = process.env.SESSION_SECRET\n",
        },
    )
    result = detect_project(root)
    assert result["detected_project_type"] == "backend"
    assert result["detected_stack"] == ["Express"]
    assert result["backend_path"] == "."
    assert result["detected_ports"] == {"backend": 3000}
    assert result["start_commands"] == {"backend": "node src/index.js"}
    assert result["detected_databases"] == ["PostgreSQL"]
    assert result["detected_cache"] == ["Redis"]
    assert result["code_env_vars"] == ["DATABASE_URL", "SESSION_SECRET"]
    assert result["backend_runtime"] == {
        "install_command": "npm ci",
        "lockfile": "package-lock.json",
        "package_manager": "npm",
        "start_command": "node src/index.js",
    }


def test_next_frontend_with_pnpm(tmp_path):
    package = {
        "name": "web",
        "scripts": {"build": "next build", "start": "next start"},
        "dependencies": {"next": "15.0.0", "react": "19.0.0"},
    }
    root = _write(
        tmp_path,
        {
            "package.json": json.dumps(package),
            "pnpm-lock.yaml": "lockfileVersion: 9.0\n",
            "app/page.jsx": "export default () => process.env.NEXT_PUBLIC_API_URL\n",
        },
    )
    result = detect_project(root)
    assert result["detected_project_type"] == "frontend"
    assert result["detected_stack"] == ["Next.js"]
    assert result["frontend_path"] == "."
    assert result["package_manager"] == "pnpm"
    assert result["detected_ports"] == {"frontend": 3000}
    assert result["frontend_runtime"] == {
        "build_env": ["NEXT_PUBLIC_API_URL"],
        "install_command": "pnpm install --frozen-lockfile",
        "lockfile": "pnpm-lock.yaml",
        "output_dir": ".next",
        "package_manager": "pnpm",
        "port_default": 3000,
        "server_env": [],
    }


def test_flask_poetry_backend_in_subfolder(tmp_path):
    root = _write(
        tmp_path,
        {
            "server/app.py": "import os\nfrom flask import Flask\napp = Flask(__name__)\n"
            'REDIS = os.getenv("REDIS_URL")\nTOKEN = os.environ["API_TOKEN"]\n',
            "server/poetry.lock": "# lock\n",
            "server/pyproject.toml": '[tool.poetry]\nname = "svc"\n'
            '[tool.poetry.dependencies]\npython = "^3.11"\nflask = "^3.0"\n'
            'gunicorn = "^22"\nredis = "^5"\nmysqlclient = "^2"\n',
        },
    )
    result = detect_project(root)
    assert result["detected_stack"] == ["Flask"]
    assert result["backend_path"] == "server"
    assert result["detected_databases"] == ["MySQL"]
    assert result["detected_cache"] == ["Redis"]
    assert result["code_env_vars"] == ["API_TOKEN", "REDIS_URL"]
    runtime = result["backend_runtime"]
    assert runtime["package_manager"] == "poetry"
    assert runtime["dependency_files"] == ["pyproject.toml", "poetry.lock"]
    assert runtime["python_version"] == "3.12"
    assert runtime["start_command"] == "gunicorn app:app --bind 0.0.0.0:5000"


@pytest.mark.parametrize(
    ("locked", "dependency_files", "deploy_flag"),
    [(True, ["Pipfile", "Pipfile.lock"], " --deploy"), (False, ["Pipfile"], "")],
)
def test_pipenv_django_backend(tmp_path, locked, dependency_files, deploy_flag):
    files = {
        "Pipfile": '[packages]\ndjango = "*"\npsycopg2-binary = "*"\n',
        "manage.py": "import os\n",
        "mysite/settings.py": 'DATABASES = {"default": {"ENGINE": "django.db.backends.postgresql"}}\n'
        'WSGI_APPLICATION = "mysite.wsgi.application"\n',
        "mysite/wsgi.py": "application = None\n",
    }
    if locked:
        files["Pipfile.lock"] = "{}"
    result = detect_project(_write(tmp_path, files))
    assert result["detected_stack"] == ["Django"]
    assert result["detected_databases"] == ["PostgreSQL"]
    runtime = result["backend_runtime"]
    assert runtime["package_manager"] == "pipenv"
    assert runtime["dependency_files"] == dependency_files
    assert runtime["install_command"] == (
        f"pip install --no-cache-dir pipenv && pipenv install --system{deploy_flag}"
    )
    assert runtime["start_command"] == (
        "python manage.py migrate --noinput && python manage.py runserver 0.0.0.0:8000"
    )


@pytest.mark.parametrize(
    ("requires_python", "expected"),
    [
        (">=3.10,<3.12", "3.11"),
        ("==3.11.*", "3.11"),
        (">=3.13", "3.13"),
        ("<=3.10", "3.10"),
        ("not a version", "3.12"),
    ],
)
def test_pyproject_python_version(tmp_path, requires_python, expected):
    root = _write(
        tmp_path,
        {
            "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            "pyproject.toml": f'[project]\nname = "svc"\nrequires-python = "{requires_python}"\n'
            'dependencies = ["fastapi"]\n',
        },
    )
    assert detect_project(root)["backend_runtime"]["python_version"] == expected


def test_broken_pyproject_falls_back_to_default_python(tmp_path):
    root = _write(
        tmp_path,
        {
            "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
            "requirements.txt": "fastapi\n",
            "pyproject.toml": "[project\n",
        },
    )
    assert detect_project(root)["backend_runtime"]["python_version"] == "3.12"


@pytest.mark.parametrize(
    ("marker", "stack", "manager"),
    [
        ("go.mod", "Go", "go modules"),
        ("pom.xml", "Java Maven", "maven"),
        ("build.gradle", "Java Gradle", "gradle"),
    ],
)
def test_other_language_markers(tmp_path, marker, stack, manager):
    result = detect_project(_write(tmp_path, {marker: "\n"}))
    assert stack in result["detected_stack"]
    assert manager in result["package_manager"]


def test_unreadable_package_json_still_marks_vite_frontend(tmp_path):
    root = _write(
        tmp_path,
        {
            "web/package.json": "{not json",
            "web/vite.config.js": "export default {}\n",
            "api/package.json": "[]",
        },
    )
    result = detect_project(root)
    assert result["frontend_path"] == "web"
    assert result["backend_path"] is None


@pytest.mark.parametrize(
    ("build_file", "text", "version"),
    [
        ("pom.xml", "<java.version>17</java.version>", 17),
        ("pom.xml", "<maven.compiler.source>1.8</maven.compiler.source>", 8),
        ("pom.xml", "<maven.compiler.release>22</maven.compiler.release>", 25),
        ("pom.xml", "<project/>", 21),
        ("build.gradle", "sourceCompatibility = '11'", 11),
        ("build.gradle", "sourceCompatibility = JavaVersion.VERSION_1_8", 8),
        ("build.gradle.kts", "languageVersion = JavaLanguageVersion.of(17)", 17),
        ("build.gradle.kts", "kotlin { jvmToolchain(99) }", 25),
    ],
)
def test_java_version_comes_from_the_build_file(tmp_path, build_file, text, version):
    result = detect_project(_write(tmp_path, {build_file: text}))
    assert result["backend_runtime"]["java_version"] == version


@pytest.mark.parametrize(
    ("name", "text", "port"),
    [
        (
            "application.properties",
            "spring.application.name=a\nserver.port=9090\n",
            9090,
        ),
        ("application.properties", "server.port=${PORT:8081}\n", 8081),
        ("application.yml", "server:\n  address: 0.0.0.0\n  port: 9000\n", 9000),
        ("application.yaml", "spring:\n  redis:\n    port: 6379\n", 8080),
    ],
)
def test_java_port_comes_from_the_settings(tmp_path, name, text, port):
    files = {"api/pom.xml": "<project/>", f"api/src/main/resources/{name}": text}
    result = detect_project(_write(tmp_path, files))
    assert result["backend_path"] == "api"
    assert result["detected_ports"]["backend"] == port


def test_java_does_not_replace_another_backend(tmp_path):
    files = {"api/requirements.txt": "fastapi\n", "tools/pom.xml": "<project/>"}
    result = detect_project(_write(tmp_path, files))
    assert result["backend_path"] == "api"
    assert "java_version" not in result["backend_runtime"]


GO_SERVER = 'package main\n\nfunc main() {\n\thttp.ListenAndServe(":9000", nil)\n}\n'
GO_TOOL = "package main\n\nfunc main() {}\n"


@pytest.mark.parametrize(
    ("files", "package", "port"),
    [
        ({"main.go": GO_SERVER, "cmd/tool/main.go": GO_TOOL}, ".", 9000),
        (
            {"cmd/api/main.go": GO_SERVER, "cmd/admin/main.go": GO_TOOL},
            "./cmd/api",
            9000,
        ),
        (
            {"cmd/worker/main.go": GO_TOOL, "cmd/server/main.go": GO_TOOL},
            "./cmd/server",
            8080,
        ),
        ({"cmd/b/main.go": GO_TOOL, "cmd/a/main.go": GO_TOOL}, "./cmd/a", 8080),
        ({"cmd/a/helper.go": "package main\n", "shop/run.go": GO_TOOL}, "./shop", 8080),
        ({"lib/lib.go": "package lib\n"}, ".", 8080),
        ({"a;b/main.go": GO_TOOL}, ".", 8080),
        ({"main.go": GO_TOOL + 'var cache = "localhost:6379"'}, ".", 8080),
    ],
    ids=["top", "listens", "name", "order", "function", "none", "unsafe", "redis"],
)
def test_go_program_and_port(tmp_path, files, package, port):
    result = detect_project(
        _write(
            tmp_path,
            {
                "svc/go.mod": "module app\n",
                **{f"svc/{name}": text for name, text in files.items()},
            },
        )
    )
    assert result["backend_path"] == "svc"
    assert result["build_commands"]["backend"] == f"go build -o /app/server {package}"
    assert result["detected_ports"]["backend"] == port


def test_go_notes_say_what_to_check(tmp_path):
    files = {
        "go.mod": "module app\n",
        "cmd/a/main.go": GO_TOOL,
        "cmd/b/main.go": GO_TOOL,
    }
    notes = " ".join(detect_project(_write(tmp_path, files))["deployment_notes"])
    assert "2 Go programs" in notes
    assert "the files use 8080" in notes


@pytest.mark.parametrize(
    ("module", "version"),
    [
        ("module app\ngo 1.25.3\n", "1.25"),
        ("module app\ngo 1.18\n", "1.23"),
        ("", "1.23"),
    ],
)
def test_go_image_is_new_enough(tmp_path, module, version):
    result = detect_project(_write(tmp_path, {"go.mod": module}))
    assert result["backend_runtime"]["go_version"] == version
