"""Python apps that do not start from the folder with their list of packages."""

import pytest

from app.services.python_app_service import (
    needs_source,
    requirements_text,
    system_packages,
)
from app.services.stack_detector_service import detect_project
from app.tests.sample_repositories import analyze, generate, write_files

FASTAPI = {"requirements.txt": "fastapi\nuvicorn\n"}
FLASK = {"requirements.txt": "Flask==3.1.0\n"}
APP = "from fastapi import FastAPI\nfrom {name} import router\n\napp = FastAPI()\n"
UVICORN = "--host 0.0.0.0 --port 8000"
FLASK_RUN = "run --host 0.0.0.0 --port 5000"
FACTORY = "from flask import Flask\n\ndef create_app({}):\n    app = Flask(__name__)\n    return app\n"


def start_command(root, files) -> str:
    return detect_project(write_files(root, files))["start_commands"]["backend"]


@pytest.mark.parametrize(
    ("files", "command"),
    [
        # The usual layout keeps the command it always had.
        (
            {"app/main.py": APP.format(name="app.routes"), "app/routes.py": ""},
            "uvicorn app.main:app",
        ),
        (
            {"backend/app/main.py": APP.format(name="app.routes")},
            "cd backend && uvicorn app.main:app",
        ),
        (
            {"src/shop/main.py": APP.format(name="shop.routes")},
            "PYTHONPATH=src uvicorn shop.main:app",
        ),
        (
            {"app/main.py": APP.format(name="routes"), "app/routes.py": ""},
            "cd app && uvicorn main:app",
        ),
        (
            {"app/main.py": APP.format(name=".routes"), "app/routes.py": ""},
            "uvicorn app.main:app",
        ),
        # A folder that hides the module `logging` cannot be the start of the imports.
        (
            {"app/main.py": APP.format(name="logging"), "app/logging/setup.py": ""},
            "uvicorn app.main:app",
        ),
        (
            {"app/main.py": APP.format(name="uvicorn"), "app/uvicorn/log.py": ""},
            "uvicorn app.main:app",
        ),
    ],
)
def test_fastapi_starts_where_its_imports_work(tmp_path, files, command):
    assert start_command(tmp_path, {**FASTAPI, **files}) == f"{command} {UVICORN}"


@pytest.mark.parametrize(
    ("files", "command"),
    [
        (
            {"app/main.py": 'app = FastAPI()\nuvicorn.run("main:app")\n'},
            "cd app && uvicorn main:app",
        ),
        (
            {
                "Procfile": "web: cd backend && uvicorn app.main:app\n",
                "backend/app/main.py": "app = FastAPI()\n",
            },
            "cd backend && uvicorn app.main:app",
        ),
        ({"start.sh": "uvicorn missing.main:app\n"}, "uvicorn missing.main:app"),
        ({"main.py": "x = 1\n"}, "uvicorn main:app"),
    ],
)
def test_fastapi_command_in_the_repository(tmp_path, files, command):
    assert start_command(tmp_path, {**FASTAPI, **files}) == f"{command} {UVICORN}"


@pytest.mark.parametrize(
    ("code", "target"),
    [
        ("def create_app():\n    return FastAPI()\n\napi = create_app()\n", "web:api"),
        ("def create_app():\n    return FastAPI()\n", "web:create_app --factory"),
        (
            "def create_app(debug=False):\n    return FastAPI()\n",
            "web:create_app --factory",
        ),
    ],
)
def test_fastapi_app_from_a_function(tmp_path, code, target):
    command = start_command(tmp_path, {**FASTAPI, "web.py": code})
    assert command == f"uvicorn {target} {UVICORN}"


def test_function_that_needs_settings_is_not_used(tmp_path):
    command = start_command(tmp_path, {**FLASK, "shop.py": FACTORY.format("settings")})
    assert command == f"flask --app app:app {FLASK_RUN}"


@pytest.mark.parametrize(
    ("packages", "command"),
    [
        ("Flask\n", f"flask --app shop:create_app {FLASK_RUN}"),
        ("Flask\ngunicorn\n", "gunicorn 'shop:create_app()' --bind 0.0.0.0:5000"),
    ],
)
def test_flask_app_from_a_function(tmp_path, packages, command):
    files = {"requirements.txt": packages, "shop/__init__.py": FACTORY.format("a=None")}
    assert start_command(tmp_path, files) == command


@pytest.mark.parametrize("folder", ["backend", "shop"])
def test_django_in_a_folder_below_its_packages(tmp_path, folder):
    settings = "WSGI_APPLICATION = 'config.wsgi.application'\n"
    analysis = analyze(
        tmp_path,
        {
            "requirements.txt": "Django\ngunicorn\n",
            f"{folder}/manage.py": "",
            f"{folder}/config/settings.py": settings,
        },
    )
    assert analysis.backend_path == "."
    assert generate(analysis)["Dockerfile"].endswith(
        f'"cd {folder} && python manage.py migrate --noinput && gunicorn config.wsgi:application --bind 0.0.0.0:8000"]\n'
    )


def test_django_finds_wsgi_without_the_setting(tmp_path):
    command = start_command(
        tmp_path,
        {
            "requirements.txt": "Django\ngunicorn\n",
            "site/manage.py": "",
            "site/config/wsgi.py": "",
        },
    )
    assert "gunicorn config.wsgi:application" in command


def test_requirements_folder_is_installed_with_the_code(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "requirements/base.txt": "fastapi\nasyncpg\n",
            "requirements/production.txt": "-r base.txt\nuvicorn\n",
            "pyproject.toml": "[tool.ruff]\nline-length = 100\n",
            "main.py": "app = FastAPI()\n",
        },
    )
    lines = generate(analysis)["Dockerfile"].splitlines()
    copy = lines.index("COPY --chown=app:app . .")
    assert lines[copy + 1] == (
        "RUN pip install --no-cache-dir -r requirements/production.txt"
    )
    assert analysis.detected_databases == ["PostgreSQL"]


def test_packages_in_pyproject_come_before_a_requirements_folder(tmp_path):
    runtime = detect_project(
        write_files(
            tmp_path,
            {
                "requirements/base.txt": "fastapi\n",
                "pyproject.toml": '[project]\ndependencies = ["fastapi"]\n',
                "main.py": "app = FastAPI()\n",
            },
        )
    )["backend_runtime"]
    assert runtime["package_manager"] == "pyproject"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("-r base.txt", True),
        ("--requirement=base.txt", True),
        ("-c constraints.txt", True),
        ("-e .", True),
        (".[web]", True),
        ("fastapi==0.115.6", False),
        ("--index-url https://pypi.org/simple", False),
    ],
)
def test_requirements_that_name_other_files(line, expected):
    assert needs_source(f"uvicorn\n{line}\n") is expected


def test_included_requirements_stay_inside_the_repository(tmp_path):
    root = tmp_path / "repository"
    write_files(
        tmp_path,
        {
            "outside.txt": "outside\n",
            "repository/requirements.txt": "-r ../outside.txt\n-r requirements.txt\n-r missing.txt\n-r more.txt\n",
            "repository/more.txt": "redis\n",
        },
    )
    text = requirements_text(root / "requirements.txt", root)
    assert "redis" in text
    assert "outside\n" not in text.replace("../outside.txt\n", "")


@pytest.mark.parametrize(
    ("packages", "expected"),
    [
        ("psycopg2==2.9.10", ["build-essential", "libpq-dev"]),
        ("psycopg[c]==3.2.3", ["build-essential", "libpq-dev"]),
        (
            "mysqlclient==2.2.6",
            ["build-essential", "default-libmysqlclient-dev", "pkg-config"],
        ),
        ("psycopg2-binary\npsycopg[binary]\nPyMySQL", []),
    ],
)
def test_only_packages_without_a_wheel_need_a_compiler(packages, expected):
    assert system_packages(packages) == expected


def test_compiler_is_installed_before_the_packages(tmp_path):
    files = {"requirements.txt": "Flask\npsycopg2\n", "app.py": "app = Flask('a')\n"}
    dockerfile = generate(analyze(tmp_path, files))["Dockerfile"]
    install = "RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq-dev && rm -rf /var/lib/apt/lists/*\n"
    assert dockerfile.index(install) < dockerfile.index("RUN pip install")
