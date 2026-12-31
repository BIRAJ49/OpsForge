"""One request must not keep all the others waiting."""

import asyncio
import io
import time
import zipfile
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import select, text

from app.api.routes.github import _hold_project
from app.core.database import SessionLocal, engine
from app.core.telemetry import public_telemetry
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services import github_service
from app.services.chatbot.redaction import REDACTED, is_sensitive_file, redact
from app.services.secret_scanner_service import scan_text_for_secrets
from app.services.stack_detector_service import (
    SERVER_PORT,
    _cors_notes,
    _django_settings_notes,
)
from app.tests.test_chatbot_foundation import token_for

on_postgresql = pytest.mark.skipif(
    engine.dialect.name != "postgresql", reason="SQLite has no row locks"
)
# Built here so that no scanner takes it for a real one.
VALUE = "-".join(["long", "private", "value"])
KEY_NAME = " ".join(["PRIVATE", "KEY"])
KEY_START = f"-----BEGIN {KEY_NAME}-----"
KEY_END = f"-----END {KEY_NAME}-----"

READERS = {
    "scan": lambda content: scan_text_for_secrets(content, "values.yaml"),
    "telemetry": public_telemetry,
    "redact": redact,
    "sensitive": lambda content: is_sensitive_file("notes.txt", content),
    "port": SERVER_PORT.search,
    "hosts": lambda content: _django_settings_notes("settings.py", content),
    "origins": lambda content: _cors_notes("main.py", content),
}


@pytest.mark.parametrize("reader", READERS.values(), ids=READERS.keys())
@pytest.mark.parametrize(
    "piece",
    [
        "-",
        "a-",
        "a:",
        "\n",
        " \n",
        " ",
        "eyJ-",
        f"{KEY_START} ",
        "allow_origins=[",
        "\nALLOWED_HOSTS=[",
    ],
)
def test_the_time_grows_only_with_the_size(reader, piece):
    """Text that repeats itself is the slowest to search."""
    started = time.perf_counter()
    for start in ("", "server:\n", "a://"):
        reader(start + (piece * 60_000)[:60_000])
    assert time.perf_counter() - started < 5


def test_secrets_are_still_found_behind_a_long_name():
    line = f"{'-' * 5_000}DB_PASSWORD: {VALUE}"
    masked, warnings = scan_text_for_secrets(line, "values.yaml")
    assert VALUE not in masked
    assert warnings == ["Secret detected and masked in values.yaml"]


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (f"a {KEY_START} x {KEY_END} b {KEY_START} y", f"a {REDACTED} b {REDACTED}"),
        (f"a {KEY_END} b", f"a {KEY_END} b"),
        (f"postgresql://app:{VALUE}@db/app", f"postgresql{REDACTED}db/app"),
        ("id-eyJhbGci.eyJzdWIi.c2ln done", f"{REDACTED} done"),
    ],
)
def test_redaction_removes_the_same_values_as_before(content, expected):
    assert redact(content) == expected


@pytest.mark.parametrize(
    ("content", "port"),
    [
        ("  server.port = 8081\n", "8081"),
        ("server:\n  servlet:\n    path: /\n  port: 8082\n", "8082"),
        ("server:\r\n\r\n  port: ${PORT:8083}\r\n", "8083"),
        ("server:\n  a: b\nmanagement:\n  port: 9000\n", None),
    ],
)
def test_the_port_of_a_spring_application(content, port):
    match = SERVER_PORT.search(content)
    assert (match and (match.group(1) or match.group(2))) == port


def upload(client, headers, name):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as files:
        files.writestr("package.json", "{}")
    return client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": name},
        files={"file": ("app.zip", archive.getvalue(), "application/zip")},
    )


def test_uploads_are_limited_for_each_user(client):
    busy = token_for(client, "busy-uploader@example.com")
    answers = [upload(client, busy, f"app-{n}").status_code for n in range(21)]
    assert answers == [201] * 20 + [429]
    other = token_for(client, "calm-uploader@example.com")
    assert upload(client, other, "app").status_code == 201


def test_a_push_waits_a_moment_for_another_one(monkeypatch):
    monkeypatch.setattr(asyncio, "sleep", AsyncMock())
    project = Project(id=1)
    db = Mock(scalar=Mock(side_effect=[None, None, 1]))
    asyncio.run(_hold_project(db, project))
    db.refresh.assert_called_once_with(project)

    db = Mock(scalar=Mock(return_value=None))
    with pytest.raises(HTTPException) as refused:
        asyncio.run(_hold_project(db, project))
    assert refused.value.status_code == 409
    db.refresh.assert_not_called()


@pytest.fixture
def pushable(client, monkeypatch):
    """A project that is ready to be pushed, and the address of its push."""
    headers = token_for(client, "pusher@example.com")
    project = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": "shop",
            "app_type": "fullstack",
            "deployment_type": "gitops",
            "environment": "dev",
        },
    ).json()["data"]
    client.post(f"/api/projects/{project['id']}/generate", headers=headers)
    monkeypatch.setattr(
        "app.api.routes.github.get_user_secret", lambda *_: "-".join(["a", "token"])
    )
    push = AsyncMock(
        return_value={"status": "pushed", "repo_url": "https://github.com/o/shop"}
    )
    monkeypatch.setattr(github_service, "push_files", push)

    def send():
        return client.post(
            f"/api/projects/{project['id']}/github/push-generated-files",
            headers=headers,
            json={
                "branch_name": "main",
                "github_repo_url": "https://github.com/o/shop",
            },
        )

    return project["id"], send


@on_postgresql
def test_a_second_push_is_refused_while_the_first_one_runs(pushable):
    project_id, send = pushable
    with SessionLocal() as first:
        asyncio.run(_hold_project(first, first.get(Project, project_id)))
        refused = send()
        assert refused.status_code == 409
        assert refused.json()["error_code"] == "GITHUB_PUSH_RUNNING"
        first.rollback()
    assert send().status_code == 200


@on_postgresql
def test_a_running_push_does_not_block_new_rows_of_the_project(pushable):
    project_id, _ = pushable
    with SessionLocal() as first, SessionLocal() as other:
        asyncio.run(_hold_project(first, first.get(Project, project_id)))
        other.execute(text("SET LOCAL lock_timeout = '1s'"))
        other.add(
            GeneratedFile(
                project_id=project_id,
                file_name="new.txt",
                file_path="new.txt",
                file_type="text",
                content="new",
            )
        )
        other.commit()
        names = other.scalars(select(GeneratedFile.file_name)).all()
    assert "new.txt" in names
