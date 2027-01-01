"""Writing the files of a project again keeps what belongs to them."""

import re
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest
from sqlalchemy import select

from app.api.routes import generated_files, project_analysis
from app.core.database import SessionLocal, release_connection
from app.models.chatbot import ChatConversation
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services import generate_from_analysis_service as generator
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
from app.tests.test_server_stays_responsive import on_postgresql

__all__ = ["enabled", "foreign_keys"]

KEPT = "README.md"
GONE = "docker-compose.yml"
NEW = "Dockerfile"
WORKFLOW = ".github/workflows/ci-cd.yml"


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


def _stored(client, headers, project):
    response = client.get(f"/api/projects/{project}/generated-files", headers=headers)
    return {file["file_path"]: file["id"] for file in response.json()["data"]}


def test_files_that_are_not_chosen_again_stay(client, owner, enabled, foreign_keys):
    project, address = _uploaded(client, owner)
    first = _generate(client, owner, address)
    chat = start(client, owner, project_id=project, file_id=first[GONE])["id"]

    added = _generate(client, owner, address, {"selected_file_paths": [WORKFLOW]})

    assert list(added) == [WORKFLOW]
    assert _stored(client, owner, project) == first | added
    with SessionLocal() as db:
        assert db.get(ChatConversation, chat).file_id == first[GONE]


def test_files_that_are_not_chosen_again_can_go(client, owner):
    project, address = _uploaded(client, owner)
    _generate(client, owner, address)
    choice = {"selected_file_paths": [WORKFLOW], "keep_other_files": False}

    added = _generate(client, owner, address, choice)

    assert _stored(client, owner, project) == added


def test_files_of_another_request_at_the_same_time_stay(client, owner, monkeypatch):
    """The second request starts and ends while the first one waits for the AI."""
    project, address = _uploaded(client, owner)
    _generate(client, owner, address, {"selected_file_paths": [GONE]})
    wait = generator._ai_refine_specs

    def meanwhile(project, analysis, specs):
        monkeypatch.setattr(generator, "_ai_refine_specs", wait)
        _generate(client, owner, address, {"selected_file_paths": [WORKFLOW, GONE]})
        return wait(project, analysis, specs)

    monkeypatch.setattr(generator, "_ai_refine_specs", meanwhile)
    _generate(client, owner, address, {"selected_file_paths": [KEPT]})

    assert _stored(client, owner, project).keys() == {KEPT, GONE, WORKFLOW}


def test_the_latest_content_is_saved_after_another_request(client, owner):
    project = make_project(client, owner)
    make_file(project, NEW, "first")
    specs = [
        {"file_name": NEW, "file_path": NEW, "file_type": "docker", "content": "first"}
    ]
    with SessionLocal() as db, SessionLocal() as other:
        known = db.scalars(select(GeneratedFile)).all()
        release_connection(db)
        other.scalar(select(GeneratedFile)).content = "second"
        other.commit()
        replace_files(db, db.get(Project, project), specs)
        db.commit()
        assert [file.content for file in known] == ["first"]
    with SessionLocal() as db:
        assert db.scalar(select(GeneratedFile.content)) == "first"


@on_postgresql
def test_requests_for_one_project_replace_its_files_in_turn(client, owner):
    project = make_project(client, owner)

    def save(path):
        with SessionLocal() as db:
            file = {"file_name": path, "file_path": path, "file_type": "docker"}
            specs = [{**file, "content": path}]
            replace_files(db, db.get(Project, project), specs, {KEPT, GONE})
            db.commit()

    with ThreadPoolExecutor(1) as pool, SessionLocal() as db:
        db.execute(select(Project.id).where(Project.id == project).with_for_update())
        waiting = pool.submit(save, KEPT)
        with pytest.raises(TimeoutError):
            waiting.result(timeout=0.5)
        db.commit()
        waiting.result(timeout=10)
        save(GONE)
    assert _stored(client, owner, project).keys() == {KEPT, GONE}


def test_files_without_a_place_in_the_setup_go(client, owner):
    project, address = _uploaded(client, owner)
    first = _generate(client, owner, address)
    analysis = client.get(f"/api/projects/{project}/analysis", headers=owner).json()
    profile = analysis["data"]["analysis_json"]["project_profile"]
    folder = profile["frontend"]["root"]
    old = {path for path in first if path.startswith(f"{folder}/")}
    assert f"{folder}/{NEW}" in old
    profile["frontend"]["root"] = "web"
    choice = {"selected_file_paths": [f"web/{NEW}"], "project_profile": profile}

    added = _generate(client, owner, address, choice)

    stored = _stored(client, owner, project)
    assert stored.keys() == (first.keys() - old) | added.keys()


def test_files_that_stay_name_the_owner_of_the_new_repository(
    client, owner, monkeypatch
):
    """They were made before anybody knew that it belongs to an organization."""
    login = Mock(return_value="Alice")
    monkeypatch.setattr(generated_files, "get_user_config_value", login)
    monkeypatch.setattr(project_analysis, "get_user_config_value", login)
    project, address = _uploaded(client, owner)
    _generate(client, owner, address)
    assert _owners(project) == {"alice"}
    with SessionLocal() as db:
        db.get(Project, project).github_repo_url = "https://github.com/Octo-Team/shop"
        db.commit()

    _generate(client, owner, address, {"selected_file_paths": [WORKFLOW]})

    assert _owners(project) == {"octo-team"}


def _owners(project):
    query = select(GeneratedFile.content).where(GeneratedFile.project_id == project)
    with SessionLocal() as db:
        text = "\n".join(db.scalars(query))
    return set(re.findall(r"ghcr\\?\.io/([\w-]+)/shop-", text))
