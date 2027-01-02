"""One visitor, or a few slow requests, must leave room for everybody else."""

import asyncio
import gc
import io
import os
import subprocess
import sys
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from starlette.requests import Request

from app.api.routes import chatbot, project_analysis
from app.core import database, large_requests
from app.core.config import settings
from app.core.large_requests import LargeRequests
from app.core.places import Places
from app.services import code_reader, project_analyzer_service
from app.services.project_analyzer_service import TOO_LARGE_TO_READ, read_code
from app.services.upload_service import new_upload_folder
from app.tests.sample_repositories import write_files
from app.tests.test_chatbot_foundation import ask, enabled, start, token_for

__all__ = ["enabled"]
CODE = {
    "requirements.txt": "fastapi\nuvicorn\n",
    "main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
    ".env": "STRIPE_KEY=abc\n",
}
BUSY = "All places are taken"


# --- Places in the queue for the database ----------------------------------


def _request(address):
    return Request({"type": "http", "headers": [], "client": (address, 1)})


def _take_turns(monkeypatch, requests, wait=0.05):
    """How many of these requests may use the database at the same time."""
    monkeypatch.setattr(database, "_turns", asyncio.Semaphore(35))
    monkeypatch.setattr(database, "LONGEST_WAIT_SECONDS", wait)

    async def run():
        working = []
        done = asyncio.Event()

        async def handle(request):
            async with asynccontextmanager(database.database_turn)(request):
                working.append(request.client.host)
                await done.wait()

        tasks = [asyncio.create_task(handle(request)) for request in requests]
        await asyncio.wait(tasks, timeout=4 * wait)
        done.set()
        ends = await asyncio.gather(*tasks, return_exceptions=True)
        return working, [end for end in ends if end is not None]

    return asyncio.run(run())


def test_one_visitor_does_not_take_all_places(monkeypatch):
    visitors = ["192.0.2.1"] * 50 + ["192.0.2.2"]
    working, refused = _take_turns(monkeypatch, [_request(name) for name in visitors])

    assert working.count("192.0.2.1") == database.REQUESTS_OF_ONE_VISITOR
    assert working.count("192.0.2.2") == 1
    assert {error.status_code for error in refused} == {503}


def test_places_are_given_back(monkeypatch):
    for _ in range(2):
        working = _take_turns(monkeypatch, [_request("192.0.2.1")] * 9)[0]
        assert len(working) == database.REQUESTS_OF_ONE_VISITOR
    gc.collect()
    assert len(database._visitor_turns) == 0


@pytest.mark.parametrize("kind", ["snapshots", "logs"])
@pytest.mark.parametrize(
    ("headers", "status"),
    [({}, 401), ({"Authorization": "Bearer made-up"}, 422)],
)
def test_a_report_is_read_before_it_takes_a_place(
    client, monkeypatch, kind, headers, status
):
    monkeypatch.setattr(database, "_turns", asyncio.Semaphore(0))
    monkeypatch.setattr(database, "LONGEST_WAIT_SECONDS", 0.01)
    path = f"/api/monitoring/external/1/{kind}"

    assert client.post(path, headers=headers, content=b"{").status_code == status


# --- Slow senders ----------------------------------------------------------


def _send_slowly(pieces, pause=30.0):
    """Give these pieces to the server, and then nothing for a long time."""
    sent = iter(pieces)

    async def receive():
        piece = next(sent, None)
        if piece is None:
            await asyncio.sleep(pause)
            return {"type": "http.disconnect"}
        body, more = piece
        return {"type": "http.request", "body": body, "more_body": more}

    async def read(_scope, receive, _send):
        while (await receive()).get("more_body"):
            pass
        # Only the end of the connection comes after the body.
        assert (await receive())["type"] == "http.disconnect"

    guard = LargeRequests(read)
    asyncio.run(guard({"type": "http", "path": "/", "headers": []}, receive, None))


def test_a_body_that_stops_is_given_up(monkeypatch):
    monkeypatch.setattr(large_requests, "LONGEST_PAUSE_SECONDS", 0.01)
    with pytest.raises(HTTPException) as refusal:
        _send_slowly([(b"{", True)])
    assert refusal.value.status_code == 408


def test_a_body_that_never_ends_is_given_up(monkeypatch):
    monkeypatch.setattr(large_requests, "LONGEST_SMALL_SECONDS", 0)
    with pytest.raises(HTTPException) as refusal:
        _send_slowly([(b"{", True)] * 10)
    assert refusal.value.status_code == 408


def test_an_answer_can_take_longer_than_the_body(monkeypatch):
    monkeypatch.setattr(large_requests, "LONGEST_PAUSE_SECONDS", 0.01)
    _send_slowly([(b"{", True), (b"}", False)], pause=0.05)


def test_an_announced_upload_that_sends_nothing_keeps_no_place(monkeypatch):
    monkeypatch.setattr(large_requests, "LONGEST_PAUSE_SECONDS", 0.01)
    monkeypatch.setattr(large_requests, "_signed_in_user", lambda _: "7")
    seen = []

    async def read(_scope, receive, _send):
        await receive()

    async def nothing():
        seen.append(set(guard._users))
        await asyncio.sleep(30)

    guard = LargeRequests(read)
    length = str(2 * large_requests.MEGABYTE).encode()
    request = guard(
        {
            "type": "http",
            "path": "/api/projects/upload",
            "headers": [(b"content-length", length)],
        },
        nothing,
        None,
    )
    with pytest.raises(HTTPException) as refusal:
        asyncio.run(request)
    assert refusal.value.status_code == 408
    assert seen == [set()]


# --- Long work -------------------------------------------------------------


def test_each_user_has_one_place_and_there_are_only_a_few():
    places = Places(2, wait_seconds=0, busy=BUSY)
    with places.one_for(1), places.one_for(2):
        for user in (1, 3):
            with pytest.raises(HTTPException) as refusal:
                places.one_for(user).__enter__()
            assert refusal.value.status_code == 429
            assert refusal.value.detail == BUSY
    with places.one_for(1), places.one_for(3):
        assert places._users == {1, 3}


def _upload(client, headers):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, content in CODE.items():
            archive.writestr(name, content)
    return client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": "shop"},
        files={"file": ("shop.zip", packed.getvalue(), "application/zip")},
    )


def _import(client, headers):
    address = "https://github.com/example/shop"
    return client.post(
        "/api/projects/import-from-github",
        headers=headers,
        json={"project_name": "shop", "github_repo_url": address},
    )


@pytest.mark.parametrize("send", [_upload, _import])
@pytest.mark.parametrize(
    ("status", "detail", "code"),
    [
        (429, "Another analysis is running", "ANALYSIS_BUSY"),
        (413, TOO_LARGE_TO_READ, "ANALYSIS_TOO_LARGE"),
    ],
)
def test_the_page_learns_why_code_was_not_read(
    client, monkeypatch, tmp_path, send, status, detail, code
):
    headers = token_for(client, "analysis@example.com")
    monkeypatch.setattr(project_analysis, "clone_github_repo", lambda *_: tmp_path)
    monkeypatch.setattr(
        project_analysis, "read_code", Mock(side_effect=HTTPException(status, detail))
    )
    answer = send(client, headers)

    assert answer.status_code == status
    assert answer.json()["error_code"] == code
    assert client.get("/api/projects", headers=headers).json()["data"] == []


def test_a_repository_is_not_read_while_another_one_is(client, monkeypatch):
    headers = token_for(client, "analysis@example.com")
    monkeypatch.setattr(
        project_analysis,
        "ANALYSES",
        Places(1, wait_seconds=0, busy="Another analysis is running"),
    )
    download = Mock()
    monkeypatch.setattr(project_analysis, "clone_github_repo", download)
    with project_analysis.ANALYSES.one_for(-1):
        answer = _import(client, headers)

    assert answer.json()["error_code"] == "ANALYSIS_BUSY"
    download.assert_not_called()


@pytest.mark.usefixtures("enabled")
def test_opsmind_answers_only_a_few_questions_at_once(client, monkeypatch):
    headers = token_for(client, "questions@example.com")
    conversation = start(client, headers)["id"]
    places = Places(1, wait_seconds=0, busy="OpsMind is busy")
    monkeypatch.setattr(chatbot, "QUESTIONS", places)
    with places.one_for(-1):
        refused = ask(client, headers, conversation, "hello")
    answered = ask(client, headers, conversation, "hello")

    assert refused.status_code == 429
    assert refused.json()["error_code"] == "OPSMIND_BUSY"
    assert answered.status_code == 201


# --- The program that reads the code ---------------------------------------


def test_code_is_read_in_a_program_of_its_own(tmp_path):
    findings = read_code(write_files(tmp_path, CODE))

    assert findings.data["detected_stack"] == ["FastAPI"]
    assert findings.data["detected_env_vars"] == {"STRIPE_KEY": "********"}
    assert [item.file_path for item in findings.files] == [
        ".env",
        "main.py",
        "requirements.txt",
    ]


def test_the_reader_knows_none_of_the_settings(tmp_path, monkeypatch):
    run = Mock(return_value=Mock(returncode=1))
    monkeypatch.setattr(project_analyzer_service.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        read_code(tmp_path)

    assert set(run.call_args.kwargs["env"]) == {"PYTHONDONTWRITEBYTECODE", "PYTHONUTF8"}


@pytest.mark.parametrize(
    "end",
    [
        {"return_value": Mock(returncode=code_reader.TOO_LARGE)},
        {"return_value": Mock(returncode=-9)},
        {"side_effect": subprocess.TimeoutExpired("python", 1)},
    ],
)
def test_code_that_needs_too_much_is_refused(tmp_path, monkeypatch, end):
    monkeypatch.setattr(project_analyzer_service.subprocess, "run", Mock(**end))
    with pytest.raises(HTTPException) as refusal:
        read_code(tmp_path)

    assert refusal.value.status_code == 413
    assert refusal.value.detail == TOO_LARGE_TO_READ


def test_the_reader_limits_its_own_memory(monkeypatch):
    resource = Mock()
    monkeypatch.setitem(sys.modules, "resource", resource)
    monkeypatch.setattr(code_reader.sys, "platform", "linux")
    monkeypatch.setattr(code_reader.os, "nice", Mock())
    code_reader._limit_memory()

    limit = (code_reader.MEMORY_BYTES, code_reader.MEMORY_BYTES)
    resource.setrlimit.assert_called_once_with(resource.RLIMIT_AS, limit)


@pytest.mark.skipif(sys.platform != "linux", reason="Only Linux has this limit")
def test_linux_keeps_the_reader_within_its_memory():
    program = (
        "from app.services import code_reader as reader\n"
        "reader.describe_code = lambda _: 'x' * 2 * reader.MEMORY_BYTES\n"
        "raise SystemExit(reader.main('.'))"
    )
    ended = subprocess.run([sys.executable, "-c", program], check=False)
    assert ended.returncode == code_reader.TOO_LARGE


@pytest.mark.parametrize(
    ("result", "code"),
    [
        (Mock(return_value={"apps": []}), 0),
        (Mock(return_value="x" * code_reader.LONGEST_RESULT), code_reader.TOO_LARGE),
        (Mock(side_effect=MemoryError), code_reader.TOO_LARGE),
    ],
)
def test_the_reader_says_how_it_ended(monkeypatch, capsys, result, code):
    monkeypatch.setattr(code_reader, "_limit_memory", lambda: None)
    monkeypatch.setattr(code_reader, "describe_code", result)

    assert code_reader.main("folder") == code
    assert bool(capsys.readouterr().out) == (code == 0)


def test_a_result_has_a_limit_for_everything_that_is_listed(tmp_path):
    names = "".join(f"NAME_{number}=1\n" for number in range(1000))
    files = {f"a{number}/Dockerfile": "FROM scratch\n" for number in range(250)}
    files |= {f"b{number}/.env": names for number in range(3)}
    files |= {f"c{number}/.env.prod": "A" * 101 + "=1\n" for number in range(250)}
    found = code_reader.describe_code(write_files(tmp_path, files))

    assert len(found["variables"]) == code_reader.MAX_VARIABLES
    assert len(found["important"]) == code_reader.MAX_IMPORTANT_FILES
    assert len(found["warnings"]) == code_reader.MAX_WARNINGS


def test_only_folders_that_were_left_behind_are_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_TEMP_DIR", str(tmp_path))
    old, current = new_upload_folder(), new_upload_folder()
    os.utime(old, (1, 1))
    (tmp_path / "other").mkdir()

    created = new_upload_folder()

    assert {path.name for path in tmp_path.iterdir()} == {
        "other",
        current.name,
        created.name,
    }
    assert Path(created).is_dir()
