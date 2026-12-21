import asyncio
import json
import threading
import time
from pathlib import Path
from secrets import token_hex
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import yaml

from app.api.routes.github import _upgrade_legacy_workflow
from app.models.project import DeploymentType, Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services import generate_from_analysis_service as generator
from app.services import github_service as github
from app.services.devops_recommendation_service import build_recommendations
from app.services.generate_from_analysis_service import (
    WORKFLOW_MARKER,
    build_analysis_files,
)
from app.services.project_analyzer_service import build_project_profile
from app.services.secret_scanner_service import line_has_secret
from app.services.stack_detector_service import detect_project

ANALYSIS_COLUMNS = [
    "detected_project_type",
    "detected_stack",
    "frontend_path",
    "backend_path",
    "package_manager",
    "build_commands",
    "start_commands",
    "detected_ports",
    "detected_databases",
    "detected_cache",
    "detected_env_vars",
    "existing_devops_files",
    "missing_devops_files",
    "recommended_files",
    "recommended_deployment_strategy",
    "risk_score",
    "security_warnings",
]


def _write(root: Path, files: dict[str, str]) -> Path:
    for rel, content in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)
    return root


def _django_repo(root: Path) -> Path:
    """A Django app at the repository root, deployed with gunicorn (like a Render app)."""
    return _write(
        root,
        {
            "README.md": "# URL shortener\n",
            "manage.py": "import os\nos.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings')\n",
            "requirements.txt": "Django==4.2.26\ngunicorn==23.0.0\ndj-database-url==3.0.1\npsycopg[binary]==3.2.13\n",
            "config/__init__.py": "",
            "config/wsgi.py": "from django.core.wsgi import get_wsgi_application\napplication = get_wsgi_application()\n",
            "config/settings.py": (
                "import dj_database_url\n"
                f"SECRET_KEY = 'django-insecure-{token_hex(8)}#x(y'\n"
                "DEBUG = True\n"
                "ALLOWED_HOSTS = [\n    'localhost',\n]\n"
                "INSTALLED_APPS = ['shortener']\n"
                "WSGI_APPLICATION = 'config.wsgi.application'\n"
                "DATABASES = {'default': dj_database_url.config(default='sqlite:///db.sqlite3')}\n"
                "STATIC_ROOT = 'staticfiles'\n"
            ),
            "shortener/tests.py": f"User.objects.create_user(username='a', password='{token_hex(6)}')\n",
        },
    )


def _fastapi_vite_repo(root: Path) -> Path:
    """A FastAPI app at the root managed by uv, with a Vite frontend in frontend/."""
    return _write(
        root,
        {
            "README.md": "# Photo sharing\n",
            ".env.example": "JWT_SECRET=replace-with-a-long-random-secret\n",
            ".python-version": "3.13\n",
            "pyproject.toml": '[project]\nname = "app"\nrequires-python = ">=3.13"\ndependencies = ["fastapi", "aiosqlite", "uvicorn[standard]"]\n',
            "uv.lock": "version = 1\n",
            "main.py": 'import uvicorn\n\nif __name__ == "__main__":\n    uvicorn.run("backend_api:app", host="0.0.0.0", port=8000)\n',
            "backend_api.py": "from backend import app\n",
            "backend.py": (
                "from fastapi import FastAPI\n"
                "app = FastAPI()\n"
                "app.add_middleware(CORSMiddleware, allow_origins=[\n"
                '    "http://localhost:5173",\n])\n'
            ),
            "app/config.py": (
                "import os\n"
                'DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./test.db")\n'
                'JWT_SECRET = os.getenv("JWT_SECRET", "change-this-secret")\n'
                'IMAGEKIT_PUBLIC_KEY = os.getenv("IMAGEKIT_PUBLIC_KEY")\n'
            ),
            "app/users.py": "def on_after_forgot_password(self, user, token: str):\n    pass\n",
            "frontend/package.json": json.dumps(
                {
                    "scripts": {"build": "vite build"},
                    "dependencies": {"react": "^19.2.3", "vite": "^7.2.7"},
                }
            ),
            "frontend/package-lock.json": "{}",
            "frontend/src/App.jsx": 'const API_URL = import.meta.env.VITE_API_URL || "http://127.0.0.1:8000";\n',
        },
    )


def _analysis(root: Path) -> ProjectAnalysis:
    detection = detect_project(root)
    detection["detected_env_vars"] = {}
    detection["security_warnings"] = []
    detection["project_profile"] = build_project_profile(detection)
    data = {**detection, **build_recommendations(detection)}
    return ProjectAnalysis(
        analysis_json=data, **{key: data[key] for key in ANALYSIS_COLUMNS}
    )


def _generate(
    name: str, analysis: ProjectAnalysis, repo_url: str | None = None
) -> dict[str, str]:
    project = Project(name=name, environment=Environment.dev, github_repo_url=repo_url)
    return {
        spec["file_path"]: spec["content"]
        for spec in build_analysis_files(project, analysis, {}, "BIRAJ49")
    }


def _yaml_documents(content: str) -> list[dict]:
    return [doc for doc in yaml.safe_load_all(content) if doc]


def test_django_app_at_repo_root_is_built_from_the_root(tmp_path):
    analysis = _analysis(_django_repo(tmp_path))
    assert analysis.detected_project_type == "backend"
    assert analysis.backend_path == "."
    assert "PostgreSQL" in analysis.detected_databases
    assert "Redis" not in analysis.detected_cache

    files = _generate(
        "url-shortner", analysis, "https://github.com/BIRAJ49/URL_shortner"
    )

    # A server-rendered Django app has no separate frontend to build or deploy.
    assert not any("frontend" in path for path in files)
    dockerfile = files["Dockerfile"]
    assert "COPY requirements.txt ./" in dockerfile
    assert "USER app" in dockerfile
    assert (
        "python manage.py migrate --noinput && python manage.py collectstatic --noinput"
        " && gunicorn config.wsgi:application --bind 0.0.0.0:8000"
    ) in dockerfile
    assert ".env" in files[".dockerignore"].splitlines()

    compose = yaml.safe_load(files["docker-compose.yml"])
    backend = compose["services"]["backend"]
    assert backend["build"] == "."
    assert backend["environment"]["DATABASE_URL"].startswith(
        "postgresql://postgres:${POSTGRES_PASSWORD:?"
    )
    assert "redis" not in compose["services"]

    # The existing README is kept; the guide goes next to it.
    assert "README.md" not in files
    guide = files["DEPLOYMENT.md"]
    assert "SECRET_KEY is hard-coded in config/settings.py" in guide
    assert "ALLOWED_HOSTS is a fixed list" in guide

    workflow = files[".github/workflows/ci-cd.yml"]
    assert workflow.startswith(WORKFLOW_MARKER)
    assert "docker/build-push-action@v6" in workflow
    assert "ghcr.io/biraj49/url-shortner-backend:${{ github.sha }}" in workflow
    # The workflow only builds and ships images; it never runs the app's own test suite.
    assert "manage.py test" not in workflow
    assert "name: url-shortner delivery" in workflow
    assert "Scan repository with Trivy" in workflow
    assert "opsforge" not in workflow.lower().replace(WORKFLOW_MARKER.lower(), "")
    assert "BIRAJ49" not in workflow

    deployment = _yaml_documents(files["k8s/backend-deployment.yaml"])[0]
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "ghcr.io/biraj49/url-shortner-backend:latest"
    assert {"secretRef": {"name": "url-shortner-secret"}} in container["envFrom"]
    env = {item["name"]: item for item in container["env"]}
    assert env["DATABASE_URL"]["value"] == (
        "postgresql://postgres:$(POSTGRES_PASSWORD)@url-shortner-postgres:5432/url_shortner"
    )

    data = _yaml_documents(files["k8s/postgres-redis.yaml"])
    kinds = {(doc["kind"], doc["metadata"]["name"]) for doc in data}
    assert ("Service", "url-shortner-postgres") in kinds
    statefulset = next(doc for doc in data if doc["kind"] == "StatefulSet")
    assert statefulset["spec"]["volumeClaimTemplates"]

    # Secrets are created in the cluster, never committed where Argo CD would reset them.
    all_k8s = "".join(
        content for path, content in files.items() if path.startswith("k8s/")
    )
    assert "kind: Secret" not in all_k8s
    ingress = _yaml_documents(files["k8s/ingress-hpa.yaml"])[0]
    assert (
        ingress["spec"]["rules"][0]["http"]["paths"][0]["backend"]["service"]["name"]
        == "url-shortner-backend"
    )

    application = _yaml_documents(files["argocd/application.yaml"])[-1]
    assert (
        application["spec"]["source"]["repoURL"]
        == "https://github.com/BIRAJ49/URL_shortner.git"
    )
    assert application["spec"]["source"]["path"] == "k8s"

    assert "helm/templates/backend-deployment.yaml" in files
    assert "helm/templates/all.yaml" not in files
    assert (
        "{{ .Values.backend.image }}" in files["helm/templates/backend-deployment.yaml"]
    )
    assert 'variable "admin_cidr"' in files["terraform/variables.tf"]
    assert "replace-with" not in files["terraform/variables.tf"]


def test_fastapi_root_backend_with_vite_frontend(tmp_path):
    analysis = _analysis(_fastapi_vite_repo(tmp_path))
    assert analysis.detected_project_type == "fullstack"
    assert analysis.backend_path == "."
    assert analysis.frontend_path == "frontend"
    assert analysis.detected_databases == ["SQLite"]

    files = _generate("photo-video-sharing-api", analysis)

    dockerfile = files["Dockerfile"]
    assert dockerfile.startswith("FROM python:3.13-slim")
    assert "COPY pyproject.toml uv.lock ./" in dockerfile
    assert "uv sync --frozen --no-dev --no-install-project" in dockerfile
    assert "uvicorn backend_api:app --host 0.0.0.0 --port 8000" in dockerfile
    assert "requirements.txt" not in dockerfile
    assert "frontend" in files[".dockerignore"].splitlines()

    frontend_dockerfile = files["frontend/Dockerfile"]
    assert "ARG VITE_API_URL" in frontend_dockerfile
    assert frontend_dockerfile.index("ARG VITE_API_URL") < frontend_dockerfile.index(
        "RUN npm run build"
    )

    compose = yaml.safe_load(files["docker-compose.yml"])
    assert compose["services"]["backend"]["build"] == "."
    assert compose["services"]["backend"]["env_file"] == [
        {"path": ".env", "required": False}
    ]
    assert compose["services"]["frontend"]["build"] == {
        "context": "./frontend",
        "args": {"VITE_API_URL": "http://localhost:8000"},
    }
    assert "postgres" not in compose["services"]

    # The repository already has its own .env.example and README.
    assert ".env.example" not in files
    assert "README.md" not in files
    assert (
        "CORS in backend.py only allows http://localhost:5173" in files["DEPLOYMENT.md"]
    )

    workflow = files[".github/workflows/ci-cd.yml"]
    assert "file: frontend/Dockerfile" in workflow
    assert "VITE_API_URL=//api.photo-video-sharing-api.local" in workflow

    # SQLite keeps data in the container: one replica, no autoscaler.
    deployment = _yaml_documents(files["k8s/backend-deployment.yaml"])[0]
    assert deployment["spec"]["replicas"] == 1
    assert [doc["kind"] for doc in _yaml_documents(files["k8s/ingress-hpa.yaml"])] == [
        "Ingress"
    ]
    hosts = [
        rule["host"]
        for rule in _yaml_documents(files["k8s/ingress-hpa.yaml"])[0]["spec"]["rules"]
    ]
    assert hosts == [
        "photo-video-sharing-api.local",
        "api.photo-video-sharing-api.local",
    ]
    assert "k8s/postgres-redis.yaml" not in files
    secret_keys = files["DEPLOYMENT.md"].split("kubectl create secret generic", 1)[1]
    assert "--from-literal=IMAGEKIT_PUBLIC_KEY=" in secret_keys
    assert "--from-literal=POSTGRES_PASSWORD" not in secret_keys
    assert "--from-literal=DATABASE_URL" not in secret_keys


def test_every_generated_yaml_file_parses(tmp_path):
    for builder, name in (
        (_django_repo, "url-shortner"),
        (_fastapi_vite_repo, "photo-app"),
    ):
        root = tmp_path / name
        root.mkdir()
        files = _generate(name, _analysis(builder(root)))
        for path, content in files.items():
            if path.endswith((".yaml", ".yml")) and not path.startswith(
                "helm/templates/"
            ):
                assert _yaml_documents(content), path


def test_secret_scanner_ignores_expressions_placeholders_and_tests():
    # Generated at runtime so no credential-like literal is committed; hex never forms a placeholder word.
    value = token_hex(12)
    assert line_has_secret(
        f"SECRET_KEY = 'django-insecure-{value}#x(y'", "config/settings.py"
    )
    assert line_has_secret(f"password: {value}", "values.yaml")
    assert line_has_secret(f"url = 'postgresql://app:{value}@db/app'", "app/db.py")
    assert not line_has_secret("def forgot(self, user, token: str):", "app/users.py")
    assert not line_has_secret(
        'JWT_SECRET = os.getenv("JWT_SECRET", "x")', "app/config.py"
    )
    assert not line_has_secret(
        "engine = create_async_engine(DATABASE_URL)", "app/db.py"
    )
    assert not line_has_secret(
        't = BearerTransport(tokenUrl="auth/jwt/login")', "app/users.py"
    )
    assert not line_has_secret(
        "JWT_SECRET=replace-with-a-long-random-secret", ".env.example"
    )
    assert not line_has_secret(f"create_user(password='{value}')", "shortener/tests.py")
    assert not line_has_secret(f'-d "password={value}"', "README.md")
    assert line_has_secret("AKIA" + "1234567890ABCDEF", "tests/test_aws.py")


def test_push_does_not_replace_analysis_workflow_with_starter():
    project = SimpleNamespace(
        name="example", environment=SimpleNamespace(value="dev"), namespace="example"
    )
    content = (
        f"{WORKFLOW_MARKER}\njobs:\n  steps:\n    - run: docker build -t image .\n"
    )
    workflow = SimpleNamespace(file_path=".github/workflows/ci-cd.yml", content=content)
    _upgrade_legacy_workflow(project, [workflow], "example")
    assert workflow.content == content


def test_push_skips_commit_when_files_are_unchanged(monkeypatch):
    session = AsyncMock()
    remote = session.__aenter__.return_value
    monkeypatch.setattr(github.httpx, "AsyncClient", lambda **kwargs: session)
    remote.get.side_effect = [
        httpx.Response(200, json={"object": {"sha": "parent"}}),
        httpx.Response(200, json={"tree": {"sha": "same-tree"}}),
    ]
    remote.post.side_effect = [
        httpx.Response(201, json={"sha": "blob"}),
        httpx.Response(201, json={"sha": "same-tree"}),
    ]
    result = asyncio.run(
        github.push_files(
            "https://github.com/organization/existing",
            [SimpleNamespace(file_path="Dockerfile", content="FROM scratch")],
            "test",
            "main",
        )
    )
    assert result["changed"] is False
    assert result["files_pushed"] == 0
    assert remote.post.await_count == 2
    remote.patch.assert_not_awaited()


def test_ai_refinement_keeps_templates_when_the_time_budget_runs_out(monkeypatch):
    release = threading.Event()

    def refine(spec, _project, _analysis, diagnostics, deadline):
        assert deadline is not None
        if spec["file_path"] == "slow.yaml":
            release.wait(5)
            return {**spec, "content": "late"}
        if spec["file_path"] == "broken.yaml":
            raise RuntimeError("model client failure")
        diagnostics["selected_model"] = "fast-model"
        return {**spec, "content": "refined"}

    monkeypatch.setattr(generator, "suggest_generated_file_content", refine)
    monkeypatch.setattr(generator.settings, "AI_GENERATION_BUDGET_SECONDS", 1)
    monkeypatch.setattr(generator.settings, "AI_GENERATION_CONCURRENCY", 4)
    specs = [
        {
            "file_name": name,
            "file_path": name,
            "file_type": "other",
            "content": "template",
        }
        for name in ("slow.yaml", "fast.yaml", "broken.yaml")
    ]

    started = time.monotonic()
    try:
        refined, diagnostics = generator._refine_within_budget(specs, {}, {})
    finally:
        release.set()

    assert time.monotonic() - started < 3
    assert [spec["content"] for spec in refined] == ["template", "refined", "template"]
    assert diagnostics[0]["last_error"] == generator.AI_TIME_BUDGET_EXCEEDED
    assert diagnostics[1]["selected_model"] == "fast-model"
    assert diagnostics[2]["last_error"] == generator.AI_UNAVAILABLE


def test_ai_only_rewrites_documentation(monkeypatch):
    requested = []

    def refine(spec, _project, _analysis, diagnostics, _deadline):
        requested.append(spec["file_path"])
        return {**spec, "content": "reworded"}

    monkeypatch.setattr(generator, "suggest_generated_file_content", refine)
    project = Project(
        name="shop", environment=Environment.dev, deployment_type=DeploymentType.gitops
    )
    analysis = ProjectAnalysis(analysis_json={})
    specs = [
        {
            "file_name": "Dockerfile",
            "file_path": "Dockerfile",
            "file_type": "docker",
            "content": "FROM x",
        },
        {
            "file_name": "README.md",
            "file_path": "README.md",
            "file_type": "docs",
            "content": "# shop",
        },
    ]
    refined = generator._ai_refine_specs(project, analysis, specs)
    assert requested == ["README.md"]
    assert [spec["content"] for spec in refined] == ["FROM x", "reworded"]
    assert [
        item["file_path"] for item in analysis.analysis_json["generated_files_ai"]
    ] == ["README.md"]

    requested.clear()
    assert generator._ai_refine_specs(project, analysis, specs[:1]) == specs[:1]
    assert requested == []
