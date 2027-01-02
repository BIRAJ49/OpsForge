"""Expired logins, expired codes and old audit entries do not stay forever."""

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.chatbot import ChatConversation, ChatTurn
from app.models.download import Download
from app.models.email_token import EmailToken
from app.models.guest_usage import GuestUsage
from app.models.healing_action import HealingAction
from app.models.password_reset_token import PasswordResetToken
from app.models.project import AppType, DeploymentType, Environment, Project
from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole
from app.services import cleanup_service as service
from app.tests.test_account import foreign_keys

__all__ = ["foreign_keys"]

NOW = datetime(2027, 1, 1, 12, tzinfo=UTC)
AGES = {
    "still valid": timedelta(days=-3),
    "just expired": timedelta(hours=1),
    "expired yesterday": timedelta(days=1, minutes=1),
    "expired long ago": timedelta(days=90),
}


def shop(owner_id):
    return Project(
        name="Shop",
        owner_id=owner_id,
        app_type=AppType.fullstack,
        stack="Docker",
        deployment_type=DeploymentType.gitops,
        environment=Environment.dev,
        namespace="shop",
    )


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


def test_conversations_go_when_nobody_used_them_for_90_days(user_id, foreign_keys):
    with SessionLocal() as db:
        for name, days in {"new": 0, "almost": 89, "older": 91}.items():
            used = NOW - timedelta(days=days)
            db.add(
                ChatConversation(id=name, owner_id=user_id, title=name, updated_at=used)
            )
            db.flush()
            turn = {"question": "Why?", "status": "completed", "created_at": used}
            db.add(
                ChatTurn(id=name, conversation_id=name, client_message_id="1", **turn)
            )
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert set(db.scalars(select(ChatConversation.id))) == {"new", "almost"}
        assert set(db.scalars(select(ChatTurn.id))) == {"new", "almost"}


def test_old_downloads_still_count_but_forget_the_person(client, user_id):
    with SessionLocal() as db:
        project = shop(user_id)
        db.add(project)
        db.flush()
        for format_, days in {"zip": 364, "pdf": 366}.items():
            made = NOW - timedelta(days=days)
            place = {"ip_address": "203.0.113.5", "user_agent": "Browser"}
            ids = {"user_id": user_id, "project_id": project.id}
            db.add(Download(format=format_, created_at=made, **ids, **place))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        rows = db.execute(
            select(Download.format, Download.ip_address, Download.user_agent)
        )
        assert set(map(tuple, rows)) == {
            ("zip", "203.0.113.5", "Browser"),
            ("pdf", None, None),
        }


def test_healing_actions_without_a_project_go(client, user_id):
    with SessionLocal() as db:
        db.add(HealingAction(action_type="create incident", requested_by=user_id))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert db.scalar(select(HealingAction)) is None


def test_accounts_that_were_never_confirmed_go_after_a_month(client, foreign_keys):
    accounts = {
        "older": {},
        "recent": {"created_at": NOW - timedelta(days=29)},
        "confirmed": {"is_verified": True},
        "admin": {"role": UserRole.ADMIN},
        "new code": {},
        "project": {},
    }
    old = {"created_at": NOW - timedelta(days=31), "password_hash": "unused"}
    with SessionLocal() as db:
        users = {
            name: User(name=name, email=f"{name}@example.com", **{**old, **more})
            for name, more in accounts.items()
        }
        db.add_all(users.values())
        db.flush()
        code = {"code_hash": "code", "expires_at": NOW + timedelta(minutes=5)}
        db.add(EmailToken(user_id=users["new code"].id, **code))
        db.add(shop(users["project"].id))
        entry = {"action": "Registration", "created_at": NOW, "ip_address": "::1"}
        db.add(AuditLog(user_id=users["older"].id, **entry))
        db.commit()

    service.clean_up(NOW)

    with SessionLocal() as db:
        left = set(db.scalars(select(User.name)))
        assert accounts.keys() - left == {"older"}
        [entry] = db.scalars(select(AuditLog))
        assert (entry.user_id, entry.ip_address) == (None, None)


def test_code_from_before_a_crash_goes_at_the_start(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "UPLOAD_TEMP_DIR", str(tmp_path))
    left, other = tmp_path / "analysis-left", tmp_path / "other"
    for folder in (left, other):
        (folder / "src").mkdir(parents=True)

    async def serve():
        async with service.cleaning_up():
            assert not left.exists()

    asyncio.run(serve())
    assert other.exists()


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


@pytest.mark.parametrize(
    "started, status",
    [
        (None, "not_confirmed"),
        (NOW - timedelta(minutes=11), "not_confirmed"),
        (NOW - timedelta(minutes=5), "executing"),
    ],
)
def test_an_action_does_not_run_for_ever(user_id, started, status):
    with SessionLocal() as db:
        project = shop(user_id)
        db.add(project)
        db.flush()
        action = HealingAction(
            project_id=project.id,
            action_type="restart pod",
            status="executing",
            executed_at=started,
        )
        db.add(action)
        db.commit()
        action_id = action.id

    service.clean_up(NOW)

    with SessionLocal() as db:
        assert db.get(HealingAction, action_id).status == status
