"""A project shows its own stack, and can be downloaded whatever its name is."""

import importlib.util
import io
import stat
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations

from app.api.routes import project_analysis
from app.core.database import SessionLocal, engine
from app.models.project import Project
from app.tests.sample_repositories import write_files
from app.tests.test_chatbot_foundation import token_for

MIGRATION = Path(__file__).parents[2] / "alembic/versions/0018_detected_stack.py"
DEFAULT = "React + FastAPI + PostgreSQL + Redis"
GO_APP = {"go.mod": "module example.com/shop\n\ngo 1.23\n", "main.go": "package main\n"}
VUE_APP = {"package.json": '{"dependencies": {"vue": "^3", "vite": "^7"}}'}


@pytest.fixture
def headers(client):
    return token_for(client, "names@example.com")


def _zip(files: dict[str, str], links: dict[str, str] | None = None) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
        for name, target in (links or {}).items():
            link = zipfile.ZipInfo(name)
            link.external_attr = (stat.S_IFLNK | 0o777) << 16
            archive.writestr(link, target)
    return buffer.getvalue()


def _upload(client, headers, content: bytes, name: str = "Shop"):
    return client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": name},
        files={"file": ("shop.zip", content, "application/zip")},
    )


def _project_id(client, headers, files: dict[str, str], name: str = "Shop") -> int:
    answer = _upload(client, headers, _zip(files), name)
    return answer.json()["data"]["project"]["id"]


def _stack(client, headers, project_id: int) -> str:
    answer = client.get(f"/api/projects/{project_id}", headers=headers)
    return answer.json()["data"]["stack"]


def _describe(client, headers, **fields) -> dict:
    details = {
        "name": "shop",
        "app_type": "fullstack",
        "deployment_type": "docker",
        "environment": "dev",
        "depth": "Beginner",
        **fields,
    }
    return client.post("/api/projects", headers=headers, json=details).json()["data"]


# --- The stack ------------------------------------------------------------


def test_an_upload_shows_the_stack_that_was_found(client, headers):
    project_id = _project_id(client, headers, GO_APP)
    assert _stack(client, headers, project_id) == "Go"


def test_an_import_shows_the_stack_that_was_found(
    client, headers, tmp_path, monkeypatch
):
    found = [GO_APP, VUE_APP]

    def clone(*_):
        return write_files(tmp_path / str(len(found)), found.pop(0))

    monkeypatch.setattr(project_analysis, "clone_github_repo", clone)
    address = {"github_repo_url": "https://github.com/example/shop"}
    created = client.post(
        "/api/projects/import-from-github",
        headers=headers,
        json={"project_name": "shop", **address},
    ).json()["data"]["project"]["id"]
    assert _stack(client, headers, created) == "Go"

    # The repository can have changed since then.
    client.post(
        f"/api/projects/{created}/analyze-github-repo", headers=headers, json=address
    )
    assert "Vue" in _stack(client, headers, created)


def test_a_described_project_shows_the_stack_of_its_files(client, headers):
    project = _describe(
        client,
        headers,
        description="A Django shop for therapists with MySQL",
        stack="FastAPI + PostgreSQL",
    )
    assert project["stack"] == "Django + MySQL"


def test_files_for_a_server_keep_what_the_page_says(client, headers):
    project = _describe(client, headers, template="Terraform", stack="Terraform + AWS")
    assert project["stack"] == "Terraform + AWS"


def test_projects_from_before_get_their_stack(client, headers):
    spec = importlib.util.spec_from_file_location("detected_stack", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    uploaded = _project_id(client, headers, GO_APP)
    changed = _project_id(client, headers, GO_APP, "Changed")
    described = _describe(client, headers, description="An API")["id"]
    with SessionLocal() as db:
        for project_id in (uploaded, described):
            db.get(Project, project_id).stack = DEFAULT
        db.get(Project, changed).stack = "Go + Kafka"
        db.commit()

    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            migration.upgrade()
            migration.downgrade()

    stacks = [_stack(client, headers, item) for item in (uploaded, changed, described)]
    assert stacks == ["Go", "Go + Kafka", DEFAULT]


# --- Downloads --------------------------------------------------------------


@pytest.mark.parametrize("kind", ["zip", "pdf"])
@pytest.mark.parametrize(
    ("name", "plain"),
    [
        ("\U0001f680\U0001f680", "project"),
        ("shop \U0001f680", "shop-"),
        ("bob\u2019s shop", "bob-s-shop"),
        ('a"b', "a-b"),
        ("caf\u00e9", "caf-"),
    ],
)
def test_a_project_with_any_name_can_be_downloaded(client, headers, name, plain, kind):
    project_id = _describe(client, headers, name=name, description="An API")["id"]
    answer = client.get(f"/api/projects/{project_id}/download/{kind}", headers=headers)
    assert answer.status_code == 200
    header = answer.headers["content-disposition"]
    assert header.startswith(f'attachment; filename="{plain}.{kind}"; ')
    saved = name.replace(" ", "-")
    assert unquote(header.partition("filename*=UTF-8''")[2]) == f"{saved}.{kind}"


def test_a_plain_name_stays_as_it_is(client, headers):
    project_id = _describe(client, headers, description="An API")["id"]
    answer = client.get(f"/api/projects/{project_id}/download/zip", headers=headers)
    header = 'attachment; filename="shop.zip"'
    assert answer.headers["content-disposition"] == header
    files = client.get(
        f"/api/projects/{project_id}/generated-files", headers=headers
    ).json()["data"]
    ignored = next(item for item in files if item["file_name"] == ".dockerignore")
    single = client.get(
        f"/api/generated-files/{ignored['id']}/download", headers=headers
    )
    header = 'attachment; filename=".dockerignore"'
    assert single.headers["content-disposition"] == header


# --- Links in a ZIP ---------------------------------------------------------


def test_a_link_does_not_stop_an_upload(client, headers, tmp_path, monkeypatch):
    seen = []

    def read(root):
        seen.extend(path.relative_to(root).as_posix() for path in root.rglob("*"))
        return read_code(root)

    read_code = project_analysis.read_code
    monkeypatch.setattr(project_analysis, "read_code", read)
    links = {"current": "main.go", "accounts": "/etc/passwd", "up": "../../outside"}

    answer = _upload(client, headers, _zip(GO_APP, links))

    assert answer.status_code == 201
    assert answer.json()["data"]["upload"]["file_count"] == len(GO_APP)
    assert sorted(seen) == sorted(GO_APP)
