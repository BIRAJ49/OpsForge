"""Expired logins, expired codes and old audit entries do not stay forever."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.email_token import EmailToken
from app.models.guest_usage import GuestUsage
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services import cleanup_service as service

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
AGES = {
    "still valid": timedelta(days=-3),
    "just expired": timedelta(hours=1),
    "expired yesterday": timedelta(days=1, minutes=1),
    "expired long ago": timedelta(days=90),
}


@pytest.fixture
def user_id(client):
    with SessionLocal() as db:
        user = User(name="Owner", email="owner@example.com", password_hash="unused")
        db.add(user)
        db.commit()
        return user.id


@pytest.mark.parametrize(
    "table, name",
    [
        (RefreshToken, RefreshToken.token_hash),
        (EmailToken, EmailToken.code_hash),
        (PasswordResetToken, PasswordResetToken.code_hash),
    ],
)
def test_logins_and_codes_go_a_day_after_they_expired(user_id, table, name):
    with SessionLocal() as db:
        for label, age in AGES.items():
            db.add(table(user_id=user_id, expires_at=NOW - age, **{name.key: label}))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert set(db.scalars(select(name))) == {"still valid", "just expired"}


def test_audit_entries_stay_for_a_year(user_id):
    ages = {"new": 0, "almost a year": 364, "older": 366}
    with SessionLocal() as db:
        for action, days in ages.items():
            created_at = NOW - timedelta(days=days)
            db.add(AuditLog(user_id=user_id, action=action, created_at=created_at))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert set(db.scalars(select(AuditLog.action))) == {"new", "almost a year"}


def test_visitors_without_an_account_are_forgotten_after_a_month(client):
    with SessionLocal() as db:
        for name, days in {"new": 0, "last month": 29, "older": 31}.items():
            used = NOW - timedelta(days=days)
            db.add(GuestUsage(guest_key=name, created_at=used, updated_at=used))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert set(db.scalars(select(GuestUsage.guest_key))) == {"new", "last month"}


def test_it_cleans_up_as_long_as_the_server_runs(monkeypatch):
    runs = []

    def clean_up():
        runs.append(1)
        if len(runs) == 1:
            raise RuntimeError("database is away")

    async def serve():
        async with service.cleaning_up():
            assert runs == []
            await asyncio.sleep(0.2)

    monkeypatch.setattr(service, "clean_up", clean_up)
    monkeypatch.setattr(service, "FIRST_AFTER_SECONDS", 0.01)
    monkeypatch.setattr(service, "EVERY_SECONDS", 0.01)
    asyncio.run(serve())

    # One failure does not end it, and stopping the server does.
    stopped_at = len(runs)
    assert stopped_at > 1
    asyncio.run(asyncio.sleep(0.05))
    assert len(runs) == stopped_at
