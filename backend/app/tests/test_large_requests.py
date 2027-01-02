"""A large request is only read for somebody who is signed in, and a few at a time."""

import asyncio
import io
import secrets
import zipfile
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core import large_requests
from app.core.config import settings
from app.core.database import SessionLocal
from app.core.large_requests import MEGABYTE, UPLOADS_AT_ONCE, LargeRequests
from app.core.security import create_access_token
from app.main import app
from app.models.user import User, UserRole
from app.services.upload_service import extract_zip_archive

UPLOAD = "/api/projects/upload"
LARGE = 2 * MEGABYTE


def _token(**options):
    with SessionLocal() as db:
        user = User(
            name="Test",
            email="owner@example.com",
            password_hash="none",
            role=UserRole.USER,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return create_access_token(user, **options)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _archive():
    """A ZIP that stays large, because noise cannot be compressed."""
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        archive.writestr("requirements.txt", "fastapi\n")
        archive.writestr("noise.bin", secrets.token_bytes(LARGE))
    return packed.getvalue()


def _upload(content, **options):
    return TestClient(app).post(
        UPLOAD,
        data={"project_name": "shop"},
        files={"file": ("shop.zip", content, "application/zip")},
        **options,
    )


@pytest.fixture
def parsed(monkeypatch):
    """The sizes of the files that the server has read."""
    sizes = []
    read = large_requests.LargeRequests.__call__

    async def call(self, scope, receive, send):
        async def counting():
            message = await receive()
            sizes.append(len(message.get("body", b"")))
            return message

        await read(self, scope, counting, send)

    monkeypatch.setattr(large_requests.LargeRequests, "__call__", call)
    return sizes


def test_a_large_upload_without_a_login_is_not_read(parsed):
    response = _upload(b"0" * LARGE)

    assert response.status_code == 401
    assert response.json()["error_code"] == "UNAUTHORIZED"
    assert sum(parsed) == 0


@pytest.mark.parametrize("token", ["made-up", ""])
def test_a_wrong_token_does_not_help(parsed, token):
    response = _upload(b"0" * LARGE, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401
    assert sum(parsed) == 0


def test_an_expired_login_does_not_help(parsed):
    token = _token(expires_delta=timedelta(seconds=-1))

    assert _upload(b"0" * LARGE, headers=_bearer(token)).status_code == 401
    assert sum(parsed) == 0


def test_a_body_of_unknown_length_is_cut_off_early():
    pieces = []

    async def piece():
        pieces.append(MEGABYTE // 2)
        body = b"0" * pieces[-1]
        return {"type": "http.request", "body": body, "more_body": True}

    async def read(_scope, receive, _send):
        while (await receive())["more_body"]:
            pass

    request = LargeRequests(read)(
        {"type": "http", "path": UPLOAD, "headers": []}, piece, None
    )
    with pytest.raises(HTTPException) as refusal:
        asyncio.run(request)

    assert refusal.value.status_code == 401
    assert len(pieces) == 3


def test_small_requests_work_without_a_login(client):
    assert client.post("/api/auth/login", json={}).status_code == 422


def test_a_signed_in_user_can_upload_a_large_project():
    response = _upload(_archive(), headers=_bearer(_token()))

    assert response.status_code == 201
    assert response.json()["data"]["upload"]["total_size"] > LARGE


def test_nobody_can_send_more_than_the_limit(monkeypatch, parsed):
    monkeypatch.setattr(settings, "MAX_UPLOAD_SIZE_MB", 1)
    response = _upload(b"0" * (3 * MEGABYTE), headers=_bearer(_token()))

    assert response.status_code == 413
    assert response.json()["error_code"] == "PAYLOAD_TOO_LARGE"
    assert sum(parsed) == 0


class Upload:
    """A request that is still being handled until somebody finishes it."""

    def __init__(self, guard, user):
        self.done = asyncio.Event()
        self.scope = {
            "type": "http",
            "path": UPLOAD,
            "user": user,
            "upload": self,
            "headers": [(b"content-length", str(LARGE).encode())],
        }
        self.task = asyncio.create_task(guard(self.scope, self._body, None))

    async def _body(self):
        return {"type": "http.request", "body": b"0" * LARGE, "more_body": False}


@pytest.fixture
def guard(monkeypatch):
    async def handle(scope, receive, _send):
        await receive()
        await scope["upload"].done.wait()

    guard = LargeRequests(handle)
    users = iter(range(100))
    monkeypatch.setattr(
        large_requests, "_signed_in_user", lambda _: guard.next_user or next(users)
    )
    guard.next_user = None
    return guard


async def _refused(upload):
    with pytest.raises(HTTPException) as refusal:
        await upload.task
    return refusal.value


def test_a_user_sends_one_large_upload_at_a_time(guard):
    async def run():
        guard.next_user = "7"
        first = Upload(guard, "7")
        refusal = await _refused(Upload(guard, "7"))
        first.done.set()
        await first.task
        again = Upload(guard, "7")
        again.done.set()
        await again.task
        return refusal

    refusal = asyncio.run(run())

    assert refusal.status_code == 429
    assert refusal.detail == "Another upload is running"


def test_only_a_few_users_upload_at_the_same_time(guard):
    async def run():
        running = [Upload(guard, None) for _ in range(UPLOADS_AT_ONCE)]
        refusal = await _refused(Upload(guard, None))
        for upload in running:
            upload.done.set()
        await asyncio.gather(*(upload.task for upload in running))
        return refusal

    assert asyncio.run(run()).status_code == 429
    assert guard._users == set()


def test_a_failed_upload_makes_room_for_the_next(monkeypatch):
    async def broken(_scope, receive, _send):
        await receive()
        raise ValueError("The connection is gone")

    guard = LargeRequests(broken)
    monkeypatch.setattr(large_requests, "_signed_in_user", lambda _: "7")
    announced = [(b"content-length", str(LARGE).encode())]
    scope = {"type": "http", "path": UPLOAD, "headers": announced}

    async def body():
        return {"type": "http.request", "body": b"0" * LARGE, "more_body": False}

    request = guard(scope, body, None)
    with pytest.raises(ValueError):
        asyncio.run(request)
    assert guard._users == set()


def test_the_browser_learns_that_another_upload_is_running(monkeypatch):
    monkeypatch.setattr(large_requests, "UPLOADS_AT_ONCE", 0)
    response = _upload(b"0" * LARGE, headers=_bearer(_token()))

    assert response.status_code == 429
    assert response.json()["error_code"] == "UPLOAD_BUSY"


def test_the_zip_is_gone_once_it_is_unpacked(tmp_path: Path):
    archive = tmp_path / "source.zip"
    archive.write_bytes(_archive())
    size = archive.stat().st_size

    folder, details = extract_zip_archive(archive, tmp_path)

    assert details == {"file_count": 2, "total_size": size}
    assert (folder / "requirements.txt").read_text() == "fastapi\n"
    assert not archive.exists()
