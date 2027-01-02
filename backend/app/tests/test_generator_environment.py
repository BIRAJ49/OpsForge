import json
import re

import pytest
import yaml

from app.api.routes import guest
from app.models.project import Environment, Project
from app.services.described_project_service import (
    TEMPLATES,
    build_described_files,
    read_stack,
    visitor_project,
)
from app.services.unsupported_stack_service import NoTemplateError
from app.tests.test_chatbot_foundation import token_for

GENERATE = "/api/guest/generate"
WORKFLOW = ".github/workflows/ci-cd.yml"


def _project(description: str | None = None, stack: str = "") -> Project:
    return Project(
        name="Example shop",
        description=description,
        stack=stack,
        environment=Environment.dev,
    )


def _files(project: Project, paths: list[str] | None = None) -> dict[str, str]:
    specs = build_described_files(project, "Octo-Cat", paths)
    return {spec["file_path"]: spec["content"] for spec in specs}


@pytest.mark.parametrize(
    ("description", "names"),
    [
        (
            "A React and FastAPI dashboard with PostgreSQL and Redis queues",
            ["FastAPI", "React", "PostgreSQL", "Redis"],
        ),
        ("A Django shop with MySQL and Celery", ["Django", "MySQL", "Redis"]),
        ("An Express API with MongoDB", ["Express", "MongoDB"]),
        ("We go live with a flask app", ["Flask"]),
        ("A Go API", ["Go"]),
        ("NestJS and Angular", ["NestJS", "Angular"]),
        ("A Spring service with a database", ["Java", "PostgreSQL"]),
        ("A Next.js landing page", ["Next.js"]),
        ("A Next.js shop with an API and Postgres", ["Next.js", "PostgreSQL"]),
        ("A Next.js site with a Python backend", ["FastAPI", "Next.js"]),
        ("A React page with a PHP API and MySQL", ["React"]),
        ("A Next.js page next to our PHP API and MySQL", ["Next.js"]),
        ("Django instead of our old PHP site", ["Django"]),
        ("An API for example.net", ["FastAPI"]),
        ("Tips against rust in old cars", ["FastAPI"]),
        ("A dashboard for my bakery", ["React"]),
        ("A place to share recipes", ["FastAPI"]),
        ("Python service with SQLite", ["FastAPI", "SQLite"]),
    ],
)
def test_reads_the_stack_that_is_described(description, names):
    assert read_stack(description).names == names


def test_uses_the_saved_stack_when_the_description_names_none():
    stack = "Vue + Django + PostgreSQL"
    assert read_stack("My shop", stack).names == ["Django", "Vue", "PostgreSQL"]
    assert read_stack("A Flask app", stack).names == ["Flask"]


def test_says_what_was_assumed_and_what_is_missing():
    assert "names no backend framework" in read_stack("A recipe site api").notes[0]
    mixed = read_stack("A React page with a Laravel API").notes
    assert mixed[0] == "OpsForge has no template for PHP yet."
    assert not any("backend/" in note for note in mixed)
    assert any("`start`" in note for note in read_stack("Next.js").notes)
    assert any("outputPath" in note for note in read_stack("Angular").notes)


def test_dockerfiles_fit_the_described_stack():
    django = _files(_project("A Django shop"))
    start = json.loads(django["backend/Dockerfile"].splitlines()[-1][4:])[-1]
    assert start == (
        "python manage.py migrate --noinput && "
        'gunicorn "$(dirname */wsgi.py).wsgi" --bind 0.0.0.0:8000'
    )
    assert "with `gunicorn`" in django["README.md"]
    assert "frontend/Dockerfile" not in django
    express = _files(_project("An Express API"))
    assert express["backend/Dockerfile"].startswith("FROM node:")
    assert "EXPOSE 3000" in express["backend/Dockerfile"]
    java = _files(_project("A Spring Boot API"))
    assert "RUN mvn -B package -DskipTests" in java["backend/Dockerfile"]
    pages = _files(_project("A Next.js landing page"))
    assert "EXPOSE 3000" in pages["frontend/Dockerfile"]
    assert '"npm start"' in pages["frontend/Dockerfile"]
    assert "backend/Dockerfile" not in pages


@pytest.mark.parametrize(
    ("description", "name"),
    [
        ("A PHP website with MySQL", "PHP"),
        ("Rails shop", "Ruby"),
        ("An ASP.NET API", ".NET"),
        ("A .NET dashboard", ".NET"),
        ("A Rust web app", "Rust"),
        ("A Nuxt site", "Nuxt"),
    ],
)
def test_an_unknown_stack_gets_no_files_of_another_one(client, description, name):
    with pytest.raises(NoTemplateError, match=f"no template for {re.escape(name)} yet"):
        read_stack(description)
    refused = client.post(GENERATE, json={"name": "Shop", "description": description})
    assert refused.status_code == 409
    assert refused.json()["error_code"] == "STACK_NOT_SUPPORTED"
    assert "such as React, Next.js" in refused.json()["message"]
    usage = client.get("/api/guest/usage").json()["data"]
    assert usage["count"] == 0


def test_an_account_gets_no_project_without_files(client):
    headers = token_for(client, "php-owner@example.com")
    refused = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "shop",
            "description": "A PHP shop",
            "app_type": "fullstack",
            "deployment_type": "gitops",
            "environment": "dev",
            "depth": "Beginner",
        },
    )
    assert refused.json()["error_code"] == "STACK_NOT_SUPPORTED"
    assert client.get("/api/projects", headers=headers).json()["data"] == []


def test_accounts_get_every_file_but_a_workflow_only_when_asked():
    files = _files(_project("A Django shop"))
    folders = {path.split("/")[0] for path in files}
    assert {"k8s", "helm", "argocd", "terraform", "security"} <= folders
    assert WORKFLOW not in files
    assert WORKFLOW in _files(_project("A Django shop with a pipeline"))
    assert list(_files(_project("A Django shop"), [WORKFLOW])) == [WORKFLOW]


@pytest.mark.parametrize("depth", ["Beginner", "Intermediate", "Advanced"])
@pytest.mark.parametrize("template", TEMPLATES)
def test_visitors_get_valid_files_for_every_template(template, depth):
    result = visitor_project("My shop", "", template, depth)
    files = result["files"]
    guide = files["README.md"]

    assert result["features"]
    assert "ghcr.io/biraj49" not in "".join(files.values())
    for command, folder in {
        "cd terraform": "terraform/",
        "helm install": "helm/",
        "kubectl apply -f k8s/": "k8s/",
        "kubectl apply -f argocd/": "argocd/",
        "docker compose up": "docker-compose.yml",
    }.items():
        assert (command in guide) == any(path.startswith(folder) for path in files)
    for path, content in files.items():
        if not path.startswith("k8s/"):
            continue
        for manifest in filter(None, yaml.safe_load_all(content)):
            if manifest["kind"] == "Ingress":
                assert manifest["spec"]["rules"]
            if manifest["kind"] == "Deployment":
                [container] = manifest["spec"]["template"]["spec"]["containers"]
                assert container["image"] == container["image"].lower()
                assert container["livenessProbe"]


def test_visitors_get_the_files_they_describe():
    def paths(description: str) -> set[str]:
        files = visitor_project("Shop", description, None, "Intermediate")["files"]
        return {path.split("/")[0] for path in files}

    assert paths("A Django shop in Docker") == {
        "README.md",
        "backend",
        "docker-compose.yml",
    }
    assert {".github", "k8s"} <= paths("Flask on Kubernetes with GitHub Actions")
    assert "terraform" in paths("Flask on AWS")
    assert {"helm", "k8s"} <= paths("Flask with a Helm chart")
    assert {"argocd", "k8s"} <= paths("Self-healing Flask app")


def test_visitor_route_returns_files_and_counts(client):
    visitor = {"X-Guest-Id": "visitor-1"}
    request = {"name": "Shop", "description": "A Django shop with Redis"}
    for remaining in (2, 1, 0):
        answer = client.post(GENERATE, headers=visitor, json=request)
        assert answer.status_code == 200
        data = answer.json()["data"]
        assert data["usage"]["remaining"] == remaining
    assert data["tools"] == ["Django", "Redis"]
    assert "manage.py" in data["files"]["backend/Dockerfile"]
    refused = client.post(GENERATE, headers=visitor, json=request)
    assert refused.status_code == 429
    assert refused.json()["error_code"] == "GUEST_LIMIT"
    usage = client.get("/api/guest/usage", headers=visitor).json()["data"]
    assert usage == {"count": 3, "limit": 3, "remaining": 0}


def test_a_full_address_is_not_the_limit_of_the_visitor(client, monkeypatch):
    monkeypatch.setattr(guest, "BROWSERS_OF_ONE_ADDRESS", 0)
    refused = client.post(GENERATE, json={"name": "Shop"})
    assert refused.status_code == 429
    assert refused.json()["error_code"] == "RATE_LIMITED"


def test_open_pages_of_the_previous_version_can_still_count(client):
    path = "/api/guest/usage/increment"
    assert client.post(path).json()["data"]["remaining"] == 2


@pytest.mark.parametrize(
    "change", [{"template": "Rocket"}, {"description": "x" * 8001}, {"name": ""}]
)
def test_visitor_route_refuses_unusable_requests(client, change):
    answer = client.post(GENERATE, json={"name": "Shop", **change})
    assert answer.status_code == 422
