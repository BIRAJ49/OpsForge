"""Limits count for each visitor, and an emailed code cannot be guessed."""

import importlib.util
from datetime import UTC, datetime, timedelta
from itertools import count
from pathlib import Path
from types import SimpleNamespace

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import inspect, select

from app.core import permissions
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.password_reset_token import PasswordResetToken
from app.models.user import User
from app.services.email_service import CODES_PER_HOUR, TRIES_PER_CODE
from app.tests.test_chatbot_foundation import token_for

EMAIL = "reset-owner@example.com"
HEADER = "CF-Connecting-IP"
MIGRATION = Path(__file__).parents[2] / "alembic/versions/0015_code_attempts.py"
WRONG_CODE = "000000"


def login(client, address=None):
    headers = {HEADER: address} if address else {}
    return client.post(
        "/api/auth/login",
        headers=headers,
        json={"email": "nobody@example.com", "password": "-".join(["not", "right"])},
    ).status_code


@pytest.fixture
def behind_proxy(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", HEADER)


def test_one_visitor_cannot_use_up_the_limit_of_another(client, behind_proxy):
    answers = [login(client, "203.0.113.7") for _ in range(9)]
    assert answers == [401] * 8 + [429]
    assert login(client, "203.0.113.8") == 401


def test_the_addresses_of_one_connection_count_together(client, behind_proxy):
    answers = [login(client, f"2001:db8:1:2::{n}") for n in range(1, 10)]
    assert answers == [401] * 8 + [429]
    assert login(client, "2001:db8:1:3::1") == 401


@pytest.mark.parametrize("told", ["not an address", "", None])
def test_an_unreadable_address_does_not_avoid_the_limit(client, behind_proxy, told):
    assert [login(client, told) for _ in range(9)][-1] == 429


def test_the_header_counts_only_when_it_is_configured(client):
    assert [login(client, f"203.0.113.{n}") for n in range(9)][-1] == 429


def test_the_audit_log_has_the_address_of_the_visitor(client, behind_proxy):
    client.post(
        "/api/auth/forgot-password",
        headers={HEADER: "2001:db8::5"},
        json={"email": EMAIL},
    )
    with SessionLocal() as db:
        assert db.scalars(select(AuditLog.ip_address)).all() == ["2001:db8::5"]


def test_a_request_without_an_address_is_still_counted():
    request = SimpleNamespace(client=None, headers={})
    assert permissions.client_address(request) is None
    limited = permissions.rate_limit("login", 1, 60)
    limited(request)
    with pytest.raises(permissions.HTTPException):
        limited(request)


def test_visitors_who_left_are_forgotten(monkeypatch):
    monkeypatch.setattr(permissions, "MANY_VISITORS", 2)
    now = datetime.now(UTC)
    store = permissions._rate_store
    store["left"].append(now - timedelta(hours=2))
    store["here"].append(now - timedelta(minutes=5))
    store["empty"].clear()
    permissions._count_request("new", 1, 60)
    assert set(store) == {"here", "new"}


@pytest.fixture
def codes(client, monkeypatch):
    """The codes that were sent, for an account that can ask for as many as it likes."""
    token_for(client, EMAIL)
    sent = []
    numbers = count(100_001)
    monkeypatch.setattr(
        "app.services.email_service.generate_code", lambda: str(next(numbers))
    )
    monkeypatch.setattr(
        "app.services.email_service.emit_email_code",
        lambda email, purpose, code: sent.append(code),
    )
    return sent


def ask(client):
    permissions._rate_store.clear()
    return client.post("/api/auth/forgot-password", json={"email": EMAIL})


def check(client, code):
    permissions._rate_store.clear()
    return client.post(
        "/api/auth/verify-reset-code", json={"email": EMAIL, "code": code}
    ).status_code


def test_a_code_stops_working_after_too_many_tries(client, codes):
    ask(client)
    tries = [check(client, WRONG_CODE) for _ in range(TRIES_PER_CODE)]
    assert set(tries) == {400}
    assert check(client, codes[-1]) == 400

    ask(client)
    assert check(client, codes[-1]) == 200


def test_some_mistakes_are_fine(client, codes):
    ask(client)
    for _ in range(TRIES_PER_CODE - 2):
        check(client, WRONG_CODE)
    assert check(client, codes[-1]) == 200
    changed = client.post(
        "/api/auth/reset-password",
        json={
            "email": EMAIL,
            "code": codes[-1],
            "new_password": "-".join(["a", "new", "password", "1"]),
        },
    )
    assert changed.status_code == 200
    assert check(client, codes[-1]) == 400


def test_a_new_code_replaces_the_one_before(client, codes):
    ask(client)
    ask(client)
    assert check(client, codes[0]) == 400
    assert check(client, codes[1]) == 200


def test_an_expired_code_does_not_work(client, codes):
    ask(client)
    with SessionLocal() as db:
        db.scalar(select(PasswordResetToken)).expires_at = datetime.now(UTC)
        db.commit()
    assert check(client, codes[-1]) == 400


def test_an_account_gets_only_some_codes_in_an_hour(client, codes):
    answers = [ask(client).json() for _ in range(CODES_PER_HOUR + 1)]
    assert len(codes) == CODES_PER_HOUR
    assert answers[-1] == answers[0]
    assert check(client, codes[-1]) == 200

    with SessionLocal() as db:
        for token in db.scalars(select(PasswordResetToken)):
            token.created_at -= timedelta(minutes=61)
        db.commit()
    ask(client)
    assert len(codes) == CODES_PER_HOUR + 1


def test_verifying_an_address_has_the_same_limit(client, codes):
    account = {
        "name": "New Person",
        "email": "new-person@example.com",
        "password": "-".join(["a", "good", "password", "1"]),
    }
    client.post("/api/auth/register", json=account)

    def verify(code):
        permissions._rate_store.clear()
        return client.post(
            "/api/auth/verify-email", json={"email": account["email"], "code": code}
        ).status_code

    assert {verify(WRONG_CODE) for _ in range(TRIES_PER_CODE)} == {400}
    assert verify(codes[-1]) == 400
    client.post("/api/auth/resend-verification-code", json={"email": account["email"]})
    assert verify(codes[-1]) == 200
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == account["email"]))
        assert user.is_verified is True


def test_the_migration_can_run_again_and_back(client):
    spec = importlib.util.spec_from_file_location("code_attempts", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def has_column(step):
        with engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                getattr(migration, step)()
        columns = inspect(engine).get_columns("password_reset_tokens")
        return "attempts" in {column["name"] for column in columns}

    assert has_column("upgrade") is True
    assert has_column("downgrade") is False
    assert has_column("upgrade") is True
