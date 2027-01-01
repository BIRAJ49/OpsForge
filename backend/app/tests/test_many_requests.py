"""Many requests at the same moment must not stop each other, and with it the whole site."""

import asyncio
from time import sleep

import httpx
import pytest
from sqlalchemy import event

from app.core import database
from app.core.security import create_access_token
from app.main import app
from app.models.user import User, UserRole
from app.services import argocd_service

MANY = 100


@pytest.fixture
def signed_in():
    with database.SessionLocal() as db:
        user = User(
            name="Owner",
            email="owner@example.com",
            password_hash="none",
            role=UserRole.USER,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture
def slow_database(monkeypatch):
    """A query takes a moment, as over a network, and nobody waits long for a connection."""

    def wait(*_):
        sleep(0.003)

    async def no_applications():
        return {"items": []}

    monkeypatch.setattr(argocd_service, "list_applications", no_applications)
    monkeypatch.setattr(database.engine.pool, "_timeout", 1)
    turns = asyncio.Semaphore(database.REQUESTS_AT_ONCE)
    monkeypatch.setattr(database, "_turns", turns)
    event.listen(database.engine, "before_cursor_execute", wait)
    yield
    event.remove(database.engine, "before_cursor_execute", wait)


def _ask_at_once(headers, paths):
    async def ask():
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as web:
            answers = await asyncio.gather(
                *(web.get(path, headers=headers) for path in paths)
            )
            return [answer.status_code for answer in answers]

    return asyncio.run(ask())


@pytest.mark.usefixtures("slow_database")
@pytest.mark.parametrize("path", ["/api/auth/me", "/api/gitops/applications"])
def test_everybody_gets_an_answer(signed_in, path):
    assert _ask_at_once(signed_in, [path] * MANY) == [200] * MANY


def test_nobody_waits_forever_for_a_turn(signed_in, monkeypatch):
    monkeypatch.setattr(database, "_turns", asyncio.Semaphore(0))
    monkeypatch.setattr(database, "LONGEST_WAIT_SECONDS", 0.01)

    answers = _ask_at_once(signed_in, ["/api/auth/me", "/api/health/live"])

    # Kubernetes restarts a server that does not answer the second one.
    assert answers == [503, 200]


def test_a_failed_request_gives_its_turn_back(monkeypatch):
    turns = asyncio.Semaphore(1)
    monkeypatch.setattr(database, "_turns", turns)
    unknown = {"Authorization": "Bearer none"}

    assert _ask_at_once(unknown, ["/api/auth/me"] * 3) == [401] * 3
    assert not turns.locked()


def test_there_is_a_connection_for_every_turn():
    pool = database.engine.pool
    connections = database.KEPT_CONNECTIONS + pool._max_overflow
    assert connections == database.REQUESTS_AT_ONCE + database.OTHER_CONNECTIONS
