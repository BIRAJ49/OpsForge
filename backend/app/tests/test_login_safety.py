"""A login cannot be guessed, copied or blocked by somebody else."""

import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import func, inspect, select

from app.core import permissions, wrong_passwords
from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models.audit_log import AuditLog
from app.models.password_reset_token import PasswordResetToken
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.services import auth_service
from app.services.email_service import LINKS_PER_HOUR
from app.tests.test_admin_accounts import EMAIL, LOGIN, REFRESH, member

__all__ = ["member"]
FORGOT = "/api/auth/forgot-password"
RESET = "/api/auth/reset-password"
LOGOUT = "/api/auth/logout"
NEW = "-".join(["another", "example", "login"])
HEADER = "CF-Connecting-IP"
HOME = "192.0.2.7"
MIGRATION = Path(__file__).parents[2] / "alembic/versions/0020_login_families.py"


@pytest.fixture
def emails(monkeypatch):
    """The links that were sent, and who was told about a new password."""
    links, told = [], []
    monkeypatch.setattr(
        "app.services.email_service.emit_reset_link",
        lambda email, token: links.append(token),
    )
    monkeypatch.setattr(auth_service, "emit_password_changed", told.append)
    return links, told


@pytest.fixture
def tokens(client, member):
    return client.post(LOGIN, json=member[1]).json()["data"]


def _ask(client):
    permissions._rate_store.clear()
    return client.post(FORGOT, json={"email": EMAIL})


def _reset(client, token, password=NEW):
    permissions._rate_store.clear()
    return client.post(RESET, json={"token": token, "new_password": password})


def _renew(client, token):
    return client.post(REFRESH, json={"refresh_token": token})


def _actions():
    with SessionLocal() as db:
        return list(db.scalars(select(AuditLog.action)))


def test_a_link_gives_a_new_password_once(client, member, tokens, emails):
    links, told = emails
    _ask(client)
    answer = _reset(client, links[0])
    assert answer.json()["data"] == {"email": EMAIL}
    assert told == [EMAIL]
    assert _renew(client, tokens["refresh_token"]).status_code == 401
    assert client.post(LOGIN, json=member[1]).status_code == 401
    assert client.post(LOGIN, json={"email": EMAIL, "password": NEW}).is_success

    again = _reset(client, links[0])
    assert again.status_code == 400
    assert again.json()["error_code"] == "RESET_LINK_INVALID"


def test_nobody_can_block_the_reset_of_somebody_else(client, member, emails):
    links, _ = emails
    answers = [_ask(client).json() for _ in range(LINKS_PER_HOUR + 2)]
    assert len(links) == LINKS_PER_HOUR
    assert answers[0] == answers[-1]
    assert {_reset(client, "x" * 43).status_code for _ in range(10)} == {400}
    assert _reset(client, links[0]).is_success
    assert _reset(client, links[1]).status_code == 400


@pytest.mark.parametrize("change", [{"expired": True}, {"disabled": True}])
def test_a_link_stops_working(client, member, emails, change):
    _ask(client)
    with SessionLocal() as db:
        if "expired" in change:
            db.scalar(select(PasswordResetToken)).expires_at = datetime.now(UTC)
        else:
            db.get(User, member[0]).is_active = False
        db.commit()
    assert _reset(client, emails[0][0]).status_code == 400


def test_the_answer_does_not_tell_who_has_an_account(client, member, emails):
    known = _ask(client).json()
    unknown = client.post(FORGOT, json={"email": "nobody@example.com"}).json()
    assert known == unknown
    assert len(emails[0]) == 1


@pytest.mark.parametrize("password", ["Password1", "x" * 73, "\N{ROCKET}" * 19])
def test_a_weak_or_too_long_password_is_refused(client, member, emails, password):
    _ask(client)
    assert _reset(client, emails[0][0], password).status_code in (400, 422)
    assert _reset(client, emails[0][0]).is_success


def test_changing_the_password_tells_the_owner(client, member, tokens, emails):
    answer = client.post(
        "/api/users/me/password",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        json={"current_password": member[1]["password"], "new_password": NEW},
    )
    assert answer.is_success
    assert emails[1] == [EMAIL]


def _make_older(seconds):
    """Move every use of a token into the past."""
    with SessionLocal() as db:
        used = select(RefreshToken).where(RefreshToken.used_at.is_not(None))
        for token in db.scalars(used):
            token.used_at -= timedelta(seconds=seconds)
        db.commit()


def test_a_copied_token_ends_the_login(client, tokens):
    first = tokens["refresh_token"]
    second = _renew(client, first).json()["data"]["refresh_token"]
    _make_older(60)
    assert _renew(client, first).status_code == 401
    assert _renew(client, second).status_code == 401
    assert _actions()[-1] == "Login ended: its token was used twice"
    _renew(client, first)
    assert _actions().count("Login ended: its token was used twice") == 1


def test_two_tabs_at_the_same_moment_do_not_end_the_login(client, tokens):
    first = tokens["refresh_token"]
    second = _renew(client, first).json()["data"]["refresh_token"]
    assert _renew(client, first).status_code == 401
    assert _renew(client, second).is_success


def test_a_login_from_an_older_version_goes_on(client, tokens):
    with SessionLocal() as db:
        token = db.scalar(select(RefreshToken))
        token.family = token.login_at = None
        db.commit()
    answer = _renew(client, tokens["refresh_token"])
    assert answer.is_success
    with SessionLocal() as db:
        assert db.scalar(select(func.count(func.distinct(RefreshToken.family)))) == 1


def test_a_login_ends_after_ninety_days(client, tokens):
    with SessionLocal() as db:
        db.scalar(select(RefreshToken)).login_at -= timedelta(days=89)
        db.commit()
    _renew(client, tokens["refresh_token"])
    with SessionLocal() as db:
        newest = db.scalar(select(RefreshToken).order_by(RefreshToken.id.desc()))
        left = auth_service.as_utc(newest.expires_at) - datetime.now(UTC)
    assert timedelta(hours=23) < left < timedelta(hours=25)


def test_logging_out_needs_only_the_refresh_token(client, tokens):
    newer = _renew(client, tokens["refresh_token"]).json()["data"]
    body = {"refresh_token": newer["refresh_token"]}
    assert [client.post(LOGOUT, json=body).status_code for _ in range(2)] == [200, 200]
    assert _renew(client, newer["refresh_token"]).status_code == 401
    assert _actions().count("User logout") == 1


@pytest.fixture
def behind_proxy(monkeypatch):
    monkeypatch.setattr(settings, "CLIENT_IP_HEADER", HEADER)


def _login(client, credentials, address, **change):
    headers = {HEADER: address}
    return client.post(LOGIN, headers=headers, json={**credentials, **change})


@pytest.mark.parametrize("email", [EMAIL, "nobody@example.com"])
def test_many_addresses_do_not_help_to_guess(client, member, behind_proxy, email):
    guesses = [
        _login(client, {"email": email, "password": NEW}, f"198.51.100.{number}")
        for number in range(wrong_passwords.MOST + 1)
    ]
    answers = [guess.status_code for guess in guesses]
    assert answers == [401] * wrong_passwords.MOST + [429]
    assert _actions().count("Wrong password") == wrong_passwords.MOST


def test_the_owner_still_gets_in_from_a_known_place(client, member, behind_proxy):
    _login(client, member[1], HOME)
    for _ in range(wrong_passwords.MOST):
        wrong_passwords.count_wrong_password(EMAIL)
    assert _login(client, member[1], "203.0.113.9").status_code == 429
    assert _login(client, member[1], HOME).is_success


def test_a_new_password_forgets_the_wrong_ones(client, member, emails):
    for _ in range(wrong_passwords.MOST):
        wrong_passwords.count_wrong_password(EMAIL)
    _ask(client)
    _reset(client, emails[0][0])
    assert client.post(LOGIN, json={"email": EMAIL, "password": NEW}).is_success


def test_wrong_passwords_are_forgotten_after_an_hour(monkeypatch):
    monkeypatch.setattr(wrong_passwords, "MANY_ACCOUNTS", 1)
    wrong_passwords.count_wrong_password("old@example.com")
    monkeypatch.setattr(wrong_passwords, "REMEMBERED", timedelta(0))
    wrong_passwords.count_wrong_password("new@example.com")
    assert set(wrong_passwords._tries) == {"new@example.com"}


def test_the_migration_can_run_again_and_back(client):
    spec = importlib.util.spec_from_file_location("login_families", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def columns_after(step):
        with engine.begin() as connection:
            with Operations.context(MigrationContext.configure(connection)):
                getattr(migration, step)()
        columns = inspect(engine).get_columns("refresh_tokens")
        return migration.COLUMNS.keys() & {column["name"] for column in columns}

    assert columns_after("upgrade") == migration.COLUMNS.keys()
    assert columns_after("downgrade") == set()
    assert columns_after("upgrade") == migration.COLUMNS.keys()
