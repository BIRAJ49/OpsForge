"""What people are told when they import a repository, push to it or send things twice."""

import io
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import func, select, update

from app.api.routes import project_analysis
from app.core.database import SessionLocal
from app.core.exceptions import PUBLIC_ERRORS
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services import github_repo_analyzer_service as reader
from app.services import upload_service
from app.services.project_service import REPEATED_WITHIN
from app.tests.github_repository import NAME, OWNER, URL, GitHubRepository
from app.tests.test_chatbot_foundation import make_project, token_for
from app.tests.test_integration_secrets import connect_github

PUSHER = "pusher@example.com"
README, COMPOSE = "README.md", "docker-compose.yml"
OURS = "# Ours\n"
IMPORT = "/api/projects/import-from-github"
CODE = {"requirements.txt": "fastapi\n", "main.py": "from fastapi import FastAPI\n"}


@pytest.fixture
def owner(client):
    return token_for(client, PUSHER)


@pytest.fixture
def connected(client, owner):
    connect_github(PUSHER, uuid4().hex)
    return owner


@pytest.fixture
def repository(monkeypatch):
    """Their repository has a README of its own."""
    github = GitHubRepository({README: OURS, "src/app.py": "print('ours')\n"})
    original = httpx.AsyncClient
    monkeypatch.setattr(
        httpx,
        "AsyncClient",
        lambda **options: original(transport=httpx.MockTransport(github), **options),
    )
    return github


@pytest.fixture
def project_id(client, connected):
    project = make_project(client, connected)
    chosen = {"selected_file_paths": [README, COMPOSE]}
    client.post(f"/api/projects/{project}/generate", headers=connected, json=chosen)
    return project


def push(client, owner, project_id, **choice):
    return client.post(
        f"/api/projects/{project_id}/github/push-generated-files",
        headers=owner,
        json={"github_repo_url": URL, "branch_name": "main", **choice},
    )


@pytest.mark.parametrize("truncated", [False, True])
def test_a_push_names_the_files_it_would_replace(
    client, connected, repository, project_id, truncated
):
    repository.truncated = truncated

    asked = push(client, connected, project_id)
    assert asked.status_code == 409
    assert asked.json()["error_code"] == "GITHUB_FILES_EXIST"
    assert asked.json()["data"] == {"files": [README]}
    assert repository.files()[README] == OURS

    done = push(client, connected, project_id, replace_files=[README])
    assert done.json()["data"]["files_pushed"] == 2
    assert done.json()["data"]["default_branch"] == "main"
    assert repository.files()[README] != OURS
    assert "src/app.py" in repository.files()


def test_a_push_asks_again_about_a_file_that_came_later(
    client, connected, repository, project_id
):
    repository.push({COMPOSE: "services: {}\n"})
    asked = push(client, connected, project_id, replace_files=[README])
    assert asked.json()["data"] == {"files": [README, COMPOSE]}


def test_a_push_of_the_same_files_replaces_nothing(
    client, connected, repository, project_id
):
    push(client, connected, project_id, replace_files=[README])
    again = push(client, connected, project_id)
    assert again.status_code == 200
    assert again.json()["data"]["changed"] is False


def test_a_new_branch_needs_no_question(client, connected, repository, project_id):
    pushed = push(client, connected, project_id, new_branch_name="opsforge/files")
    data = pushed.json()["data"]
    assert (data["branch"], data["default_branch"]) == ("opsforge/files", "main")
    assert repository.files()[README] == OURS


def test_a_file_that_github_cannot_show_stops_the_push(
    client, connected, repository, project_id, monkeypatch
):
    repository.truncated = True
    monkeypatch.setattr(
        repository, "_content", lambda path, request: httpx.Response(500)
    )
    answer = push(client, connected, project_id)
    assert answer.status_code == 502
    assert repository.files()[README] == OURS


def test_branches_say_when_github_is_busy(client, connected, project_id, monkeypatch):
    original = httpx.AsyncClient
    busy = httpx.MockTransport(
        lambda request: httpx.Response(403, headers={"x-ratelimit-remaining": "0"})
    )
    monkeypatch.setattr(
        httpx, "AsyncClient", lambda **options: original(transport=busy, **options)
    )
    answer = client.get(
        f"/api/projects/{project_id}/github/branches",
        headers=connected,
        params={"github_repo_url": URL},
    )
    assert answer.status_code == 429
    assert answer.json()["error_code"] == "GITHUB_BUSY"


def archive(files=CODE, folder=""):
    content = io.BytesIO()
    with zipfile.ZipFile(content, "w") as zip_file:
        for path, text in files.items():
            zip_file.writestr(folder + path, text)
    return content.getvalue()


@pytest.fixture
def downloads(monkeypatch):
    """GitHub sends the code. The test can change the answer."""
    answer = SimpleNamespace(status=200, headers={}, asked=[])

    def handle(request):
        answer.asked.append(request.url.path)
        body = archive(folder=f"{OWNER}-{NAME}-1/")
        return httpx.Response(answer.status, headers=answer.headers, content=body)

    client = httpx.Client(transport=httpx.MockTransport(handle))
    monkeypatch.setattr(reader.httpx, "stream", client.stream)
    return answer


def import_code(client, owner, **details):
    return client.post(
        IMPORT,
        headers=owner,
        json={"project_name": NAME, "github_repo_url": URL, **details},
    )


@pytest.mark.parametrize(
    "headers", [{"x-ratelimit-remaining": "0"}, {"retry-after": "60"}]
)
def test_an_import_says_when_github_is_busy(client, owner, downloads, headers):
    downloads.status, downloads.headers = 403, headers
    answer = import_code(client, owner)
    assert answer.status_code == 429
    assert answer.json()["error_code"] == "GITHUB_BUSY"


def test_people_without_github_share_its_requests(client, owner, downloads):
    for number in range(10):
        assert import_code(client, owner, branch_name=f"b{number}").status_code == 201
    answer = import_code(client, owner, branch_name="b10")
    assert answer.json()["error_code"] == "GITHUB_BUSY"
    assert len(downloads.asked) == 10

    connect_github(PUSHER, uuid4().hex)
    assert import_code(client, owner, branch_name="b10").status_code == 201


@pytest.mark.parametrize(
    "setting, value, code",
    [
        ("MAX_UPLOAD_SIZE_MB", 0, "CODE_TOO_LARGE"),
        ("MAX_UPLOAD_FILE_COUNT", 1, "TOO_MANY_FILES"),
    ],
)
def test_an_import_names_the_limit(
    client, owner, downloads, monkeypatch, setting, value, code
):
    monkeypatch.setattr(reader.settings, setting, value)
    answer = import_code(client, owner)
    assert answer.status_code == 413
    assert answer.json()["error_code"] == code


def test_every_limit_of_a_zip_has_a_text():
    details = {
        "File too large": "CODE_TOO_LARGE",
        "Uncompressed ZIP payload is too large": "CODE_TOO_LARGE",
        reader.ARCHIVE_TOO_LARGE: "CODE_TOO_LARGE",
        upload_service.TOO_MANY_ENTRIES: "TOO_MANY_FILES",
        "ZIP central directory is too large": "TOO_MANY_FILES",
    }
    known = {detail: PUBLIC_ERRORS[(413, detail)][0] for detail in details}
    assert known == details
    assert PUBLIC_ERRORS[(429, reader.GITHUB_BUSY)][0] == "GITHUB_BUSY"


def upload(client, owner, name="shop", file_name="shop.zip"):
    return client.post(
        "/api/projects/upload",
        headers=owner,
        data={"project_name": name, "environment": "dev"},
        files={"file": (file_name, archive(), "application/zip")},
    )


def describe(client, owner, name="shop"):
    details = {"app_type": "backend", "deployment_type": "docker", "environment": "dev"}
    return client.post("/api/projects", headers=owner, json={"name": name, **details})


def number_of(answer):
    data = answer.json()["data"]
    return data.get("project", data)["id"]


def count(model):
    with SessionLocal() as db:
        return db.scalar(select(func.count(model.id)))


@pytest.mark.parametrize("send", [describe, upload, import_code])
def test_the_same_request_makes_one_project(client, owner, downloads, send):
    first = send(client, owner)
    again = send(client, owner)
    assert (first.status_code, again.status_code) == (201, 200)
    assert number_of(first) == number_of(again)
    assert count(Project) == 1

    # Later it is a wish and no accident, and other people are not meant at all.
    other = token_for(client, "other@example.com")
    assert number_of(send(client, other)) != number_of(first)
    with SessionLocal() as db:
        moved = Project.created_at - REPEATED_WITHIN
        if db.get_bind().dialect.name == "sqlite":
            moved = func.datetime(Project.created_at, "-3 minutes")
        db.execute(update(Project).values(created_at=moved))
        db.commit()
    assert number_of(send(client, owner)) != number_of(first)


@pytest.mark.parametrize(
    "send, change",
    [
        (describe, {"name": "blog"}),
        (upload, {"file_name": "other.zip"}),
        (import_code, {"branch_name": "next"}),
    ],
)
def test_another_request_makes_another_project(client, owner, downloads, send, change):
    first = send(client, owner)
    assert number_of(first) != number_of(send(client, owner, **change))


def test_looking_at_an_analysed_project_writes_no_files(client, owner):
    project = number_of(upload(client, owner))
    base = f"/api/projects/{project}"
    result = client.get(f"{base}/result", headers=owner)
    assert result.status_code == 200
    assert result.json()["data"]["files"] == {}
    for kind in ("zip", "pdf"):
        answer = client.get(f"{base}/download/{kind}", headers=owner)
        assert answer.status_code == 409
        assert answer.json()["error_code"] == "NO_GENERATED_FILES"
    assert count(GeneratedFile) == 0


def test_a_repository_is_read_again_from_its_own_branch(client, owner, downloads):
    project = number_of(import_code(client, owner, branch_name="next"))
    path = f"/api/projects/{project}/analyze-github-repo"
    answer = client.post(path, headers=owner, json={})
    assert answer.status_code == 200
    assert downloads.asked == [f"/repos/{OWNER}/{NAME}/zipball/next"] * 2

    downloads.status, downloads.headers = 403, {"retry-after": "60"}
    busy = client.post(path, headers=owner, json={})
    assert busy.json()["error_code"] == "GITHUB_BUSY"


def test_a_project_can_be_deleted_while_its_repository_is_read(
    client, owner, downloads, monkeypatch
):
    project = number_of(import_code(client, owner))
    findings = project_analysis.read_code

    def delete_meanwhile(root):
        client.delete(f"/api/projects/{project}", headers=owner)
        return findings(root)

    monkeypatch.setattr(
        project_analysis, "read_code", Mock(side_effect=delete_meanwhile)
    )
    path = f"/api/projects/{project}/analyze-github-repo"
    assert client.post(path, headers=owner, json={}).status_code == 404
