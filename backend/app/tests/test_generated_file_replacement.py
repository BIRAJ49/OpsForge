"""Writing the files of a project again keeps what belongs to them."""

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.chatbot import ChatConversation
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services.generated_file_service import replace_files
from app.tests.test_account import foreign_keys
from app.tests.test_chatbot_foundation import (
    enabled,
    make_file,
    make_project,
    start,
    token_for,
)
from app.tests.test_project_analyzer import _sample_project_zip

__all__ = ["enabled", "foreign_keys"]

KEPT = "README.md"
GONE = "docker-compose.yml"
NEW = "Dockerfile"


@pytest.fixture
def owner(client):
    return token_for(client, "files-owner@example.com")


def _described(client, headers):
    project = make_project(client, headers)
    return project, f"/api/projects/{project}/generate"


def _uploaded(client, headers):
    response = client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": "Shop"},
        files={"file": ("shop.zip", _sample_project_zip(), "application/zip")},
    )
    project = response.json()["data"]["project"]["id"]
    return project, f"/api/projects/{project}/generate-from-analysis"


def _generate(client, headers, address, payload=None):
    response = client.post(address, headers=headers, json=payload)
    assert response.status_code == 200, response.text
    return {file["file_path"]: file["id"] for file in response.json()["data"]}


@pytest.mark.parametrize("create", [_described, _uploaded])
def test_chats_about_files_survive(client, owner, enabled, foreign_keys, create):
    project, address = create(client, owner)
    first = _generate(client, owner, address)
    chats = {
        start(client, owner, project_id=project, file_id=first[path])["id"]: first[path]
        for path in (KEPT, GONE)
    }

    assert _generate(client, owner, address) == first

    listed = client.get("/api/chatbot/conversations", headers=owner).json()["data"]
    assert {chat["id"]: chat["file_id"] for chat in listed} == chats


def test_chat_about_a_removed_file_goes_on_about_the_project(
    client, owner, enabled, foreign_keys
):
    project, address = _described(client, owner)
    first = _generate(client, owner, address, {"selected_file_paths": [KEPT, GONE]})
    kept, moved = (
        start(client, owner, project_id=project, file_id=first[path])["id"]
        for path in (KEPT, GONE)
    )

    second = _generate(client, owner, address, {"selected_file_paths": [KEPT]})

    assert second == {KEPT: first[KEPT]}
    with SessionLocal() as db:
        assert db.get(ChatConversation, kept).file_id == first[KEPT]
        assert db.get(ChatConversation, moved).file_id is None
    messages = client.get(f"/api/chatbot/conversations/{moved}/messages", headers=owner)
    assert messages.status_code == 200


def test_only_the_files_of_the_project_are_replaced(client, owner):
    project = make_project(client, owner)
    other = make_project(client, owner, "Other")
    make_file(other, GONE, "other")
    for path in (KEPT, KEPT, GONE):
        make_file(project, path, "old")
    specs = [
        {"file_name": path, "file_path": path, "file_type": "docker", "content": "new"}
        for path in (KEPT, NEW)
    ]

    with SessionLocal() as db:
        files = replace_files(db, db.get(Project, project), specs)
        assert [file.file_path for file in files] == [KEPT, NEW]
        db.commit()

    with SessionLocal() as db:
        rows = db.scalars(select(GeneratedFile)).all()
        assert {(row.project_id, row.file_path, row.content) for row in rows} == {
            (other, GONE, "other"),
            (project, KEPT, "new"),
            (project, NEW, "new"),
        }
        assert len(rows) == 3
