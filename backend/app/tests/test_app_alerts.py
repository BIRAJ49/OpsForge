"""Emails about apps that go down, go silent and work again."""

import asyncio
import importlib.util
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.database import SessionLocal, engine
from app.models.app_alert import AppAlert
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.models.user import User
from app.services import app_alert_service as service
from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    bearer,
    connection_path,
    ingest_path,
    issue,
)
from app.tests.test_project_operations import _create_project, _token

OWNER = "alerts-owner@example.com"
MIGRATION = Path(__file__).parents[2] / "alembic/versions/0013_app_alerts.py"
SETTINGS = "/api/users/me/settings"


class Inbox:
    """Takes the emails instead of a mail server, which can also be out of order."""

    def __init__(self):
        self.works = True
        self.messages = []

    def send(self, email, purpose, content):
        assert purpose == "app-alert"
        if self.works:
            self.messages.append((email, content))
        return self.works

    @property
    def subjects(self):
        return [content.subject for _, content in self.messages]


class App:
    """One app and its reporter, on a clock that the test moves on minute by minute."""

    def __init__(self, project_id):
        self.id = project_id
        self.now = datetime.now(UTC)
        self.deployed = {}

    def run(self, minutes, ready=None, pods=2, parts=(None, None)):
        """Let time pass. Without `ready` no report arrives."""
        for _ in range(minutes):
            self.now += timedelta(minutes=1)
            if ready is not None:
                self.report(ready, pods, *parts)
            service.check_apps(self.deployed, self.now)

    def report(self, ready, pods, ready_parts=None, parts=None):
        with SessionLocal() as db:
            connection = db.get(ProjectTelemetryConnection, self.id)
            connection.received_at = self.now
            connection.snapshot = {
                **SNAPSHOT,
                "ready_pods": ready,
                "pod_count": pods,
                "ready_workloads": ready_parts,
                "workload_count": parts,
            }
            db.commit()

    def alert(self):
        with SessionLocal() as db:
            return db.get(AppAlert, self.id)


@pytest.fixture
def inbox(monkeypatch):
    inbox = Inbox()
    monkeypatch.setattr(service, "send_email", inbox.send)
    monkeypatch.setattr(settings, "FRONTEND_URL", "https://opsforge.example.com/")
    return inbox


@pytest.fixture
def owner(client):
    return bearer(_token(client, OWNER))


@pytest.fixture
def app(client, owner):
    token = owner["Authorization"].removeprefix("Bearer ")
    project = _create_project(client, token, "shop")
    issue(client, project["id"], owner)
    return App(project["id"])


def change(model, key, **values):
    with SessionLocal() as db:
        row = db.get(model, key)
        for name, value in values.items():
            setattr(row, name, value)
        db.commit()


def owner_id():
    with SessionLocal() as db:
        return db.scalar(sa.select(User.id).where(User.email == OWNER))


def test_the_owner_hears_once_that_an_app_is_down_and_once_that_it_works(app, inbox):
    app.run(5, ready=2)
    app.run(3, ready=0)
    assert inbox.messages == []
    app.run(20, ready=0)
    assert inbox.subjects == ["shop is down"]
    email, content = inbox.messages[0]
    assert email == OWNER
    for part in (content.text, content.html):
        assert "Ready pods: 0 of 2." in part
        assert f"https://opsforge.example.com/app/monitoring?project={app.id}" in part
        assert "https://opsforge.example.com/app/settings" in part
    app.run(20, ready=1)
    assert inbox.subjects == ["shop is down", "shop works again"]
    assert "Ready pods: 1 of 2." in inbox.messages[1][1].text
    with SessionLocal() as db:
        logs = db.scalars(
            sa.select(AuditLog)
            .where(AuditLog.action.in_(service.AUDIT_ACTIONS.values()))
            .order_by(AuditLog.id)
        ).all()
    assert [log.action for log in logs] == ["App down email", "App recovered email"]
    assert {log.resource_id for log in logs} == {str(app.id)}


def test_a_restart_is_not_worth_an_email(app, inbox):
    for _ in range(5):
        app.run(4, ready=2)
        app.run(2, ready=0)
    assert inbox.messages == []


def test_an_app_without_pods_may_have_been_stopped_on_purpose(app, inbox):
    app.run(5, ready=2)
    app.run(4, ready=0, pods=0)
    assert inbox.subjects == ["shop is down"]
    assert "If you stopped it on purpose" in inbox.messages[0][1].text


@pytest.mark.parametrize(
    ("ready_parts", "text"),
    [(1, "2 of its 3 parts have no ready pod."), (2, "1 of its 3 parts has no ready")],
)
def test_a_running_database_does_not_hide_that_the_app_is_down(
    app, inbox, ready_parts, text
):
    app.run(5, ready=3, pods=3, parts=(3, 3))
    app.run(4, ready=ready_parts, pods=3, parts=(ready_parts, 3))
    assert inbox.subjects == ["Part of shop is down"]
    assert text in inbox.messages[0][1].text
    app.run(4, ready=3, pods=3, parts=(3, 3))
    assert inbox.subjects[1:] == ["shop works again"]


def test_an_older_reporter_still_counts_pods_only(app, inbox):
    app.run(5, ready=2)
    app.run(10, ready=1)
    assert inbox.messages == []


def test_the_owner_hears_when_regular_reports_stop(app, inbox):
    app.run(15, ready=2)
    last_report = app.now
    app.run(6)
    assert inbox.messages == []
    app.run(20)
    assert inbox.subjects == ["No reports from shop"]
    assert f"{last_report:%H:%M} UTC" in inbox.messages[0][1].text
    assert "OpsForge cannot tell which" in inbox.messages[0][1].text
    app.run(3, ready=2)
    assert len(inbox.messages) == 1
    app.run(1, ready=2)
    assert inbox.subjects[1:] == ["shop works again"]


def test_silence_after_an_outage_is_no_second_email(app, inbox):
    app.run(15, ready=2)
    app.run(5, ready=0)
    app.run(30)
    assert inbox.subjects == ["shop is down"]
    app.run(4, ready=2)
    assert inbox.subjects == ["shop is down", "shop works again"]


def test_an_app_that_comes_back_broken_is_down(app, inbox):
    app.run(15, ready=2)
    app.run(10)
    app.run(4, ready=0)
    assert inbox.subjects == ["No reports from shop", "shop is down"]


def test_reports_by_hand_or_at_long_intervals_may_stop(app, inbox):
    app.run(1, ready=2)
    app.run(30)
    for _ in range(4):
        app.run(1, ready=2)
        app.run(9)
    assert inbox.messages == []
    app.run(1, ready=0)
    app.run(9)
    assert inbox.messages == []
    # The second report in a row says the same, so it is not a restart.
    app.run(1, ready=0)
    assert inbox.subjects == ["shop is down"]


def test_an_app_that_keeps_crashing_does_not_fill_the_inbox(app, inbox):
    app.run(5, ready=2)
    for _ in range(10):
        app.run(4, ready=0)
        app.run(4, ready=2)
    # Eighty minutes: at most one pair of emails in twenty.
    assert 4 <= len(inbox.messages) <= 8
    pairs = list(zip(inbox.subjects[::2], inbox.subjects[1::2]))
    assert set(pairs) == {("shop is down", "shop works again")}


def test_an_email_that_could_not_be_sent_is_sent_later(app, inbox):
    inbox.works = False
    app.run(5, ready=0)
    assert app.alert().told is None
    inbox.works = True
    app.run(8, ready=0)
    assert inbox.messages == []
    app.run(2, ready=0)
    assert inbox.subjects == ["shop is down"]


def test_one_account_gets_a_limited_number_of_emails_a_day(app, inbox):
    with SessionLocal() as db:
        for _ in range(service.DAILY_LIMIT):
            db.add(AuditLog(user_id=owner_id(), action="App down email"))
        db.commit()
    app.run(10, ready=0)
    assert inbox.messages == []
    # Whoever was told that an app is down also hears that it works again.
    change(AppAlert, app.id, told=service.DOWN)
    app.run(4, ready=2)
    assert inbox.subjects == ["shop works again"]


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (Project, {"monitoring_enabled": False}),
        (User, {"email_alerts": False}),
        (User, {"is_active": False}),
        (User, {"is_verified": False}),
    ],
)
def test_nobody_gets_an_email_that_is_not_wanted(app, inbox, model, values):
    app.run(1, ready=0)
    assert app.alert() is not None
    change(model, app.id if model is Project else owner_id(), **values)
    app.run(10, ready=0)
    assert app.alert() is None
    assert inbox.messages == []


def test_a_disconnected_reporter_is_forgotten(client, owner, app, inbox):
    app.run(15, ready=2)
    assert client.delete(connection_path(app.id), headers=owner).status_code == 200
    assert app.alert() is None
    app.run(20)
    assert inbox.messages == []


def test_a_new_token_waits_for_its_first_report(client, owner, app, inbox):
    app.run(15, ready=2)
    token = issue(client, app.id, owner)
    app.run(20)
    assert inbox.messages == []
    sent = client.post(ingest_path(app.id), headers=bearer(token), json=SNAPSHOT)
    assert sent.status_code == 200


def test_a_name_cannot_add_lines_or_markup(app, inbox):
    change(Project, app.id, name="shop\r\nBcc: <b>all</b>")
    app.run(4, ready=0)
    content = inbox.messages[0][1]
    assert content.subject == "shop Bcc: <b>all</b> is down"
    assert "<b>" not in content.html


def cluster(monkeypatch, wanted, available):
    """A Prometheus that knows these workloads: (label, namespace, name)."""
    asked = []

    def answer(path, params):
        asked.append(params["query"])
        rows = available if "available" in params["query"] else wanted
        return {
            "result": [
                {"metric": {"namespace": namespace, label: name}, "value": [0, "1"]}
                for label, namespace, name in rows
            ]
        }

    monkeypatch.setattr(settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(service, "_prometheus_get", answer)
    return asked


def test_apps_that_this_server_deploys_are_watched_too(client, owner, app, monkeypatch):
    inbox = Inbox()
    monkeypatch.setattr(service, "send_email", inbox.send)
    with SessionLocal() as db:
        namespace = db.get(Project, app.id).namespace
    web, store = ("deployment", namespace, "web"), ("statefulset", namespace, "store")
    asked = cluster(monkeypatch, [web, store], [web])
    app.deployed = service._deployed_apps()
    assert len(asked) == 2
    app.run(4)
    assert inbox.subjects == ["Part of shop is down"]
    assert "No pod is available for: store." in inbox.messages[0][1].text
    cluster(monkeypatch, [web, store], [web, store])
    app.deployed = service._deployed_apps()
    app.run(4)
    assert inbox.subjects[1:] == ["shop works again"]
    cluster(monkeypatch, [web], [])
    app.deployed = service._deployed_apps()
    app.run(20)
    assert inbox.subjects[2:] == ["shop is down"]


def test_a_server_without_prometheus_asks_nobody(monkeypatch):
    monkeypatch.setattr(settings, "MONITORING_MODE", "mock")
    assert service._deployed_apps() == {}


def test_an_unreachable_cluster_is_logged_once(app, inbox, monkeypatch, caplog):
    app.run(1, ready=0)
    monkeypatch.setattr(settings, "MONITORING_MODE", "prometheus")

    def refuse(*_):
        raise httpx.ConnectError("private diagnostic")

    monkeypatch.setattr(service, "_prometheus_get", refuse)
    watch = service._Watch()
    watch.check()
    watch.check()
    assert caplog.text.count("Deployed apps cannot be checked") == 1
    assert "private diagnostic" not in caplog.text
    # What reporters send is checked all the same.
    assert app.alert().state == service.DOWN
    cluster(monkeypatch, [], [])
    watch.check()
    assert not watch.cluster_failed


def test_one_app_that_fails_does_not_stop_the_others(
    client, owner, app, inbox, monkeypatch, caplog
):
    token = owner["Authorization"].removeprefix("Bearer ")
    second = App(_create_project(client, token, "blog")["id"])
    issue(client, second.id, owner)
    check = service._check_app

    def fail_first(db, project_id, *rest):
        if project_id == app.id:
            raise OperationalError("statement", {}, Exception("private diagnostic"))
        check(db, project_id, *rest)

    monkeypatch.setattr(service, "_check_app", fail_first)
    app.report(0, 2)
    second.run(1, ready=0)
    assert app.alert() is None
    assert second.alert().state == service.DOWN
    assert "App check failed" in caplog.text
    assert "private diagnostic" not in caplog.text


def test_an_app_that_was_just_deleted_is_skipped(client):
    with SessionLocal() as db:
        service._check_app(db, 999, {}, datetime.now(UTC))
        assert db.scalar(sa.select(sa.func.count()).select_from(AppAlert)) == 0


def test_the_server_checks_only_when_it_can_send_email(monkeypatch):
    checks = []
    monkeypatch.setattr(service, "CHECK_SECONDS", 0)

    def check(_):
        checks.append(1)
        if len(checks) == 1:
            raise RuntimeError("private diagnostic")

    monkeypatch.setattr(service._Watch, "check", check)

    async def serve():
        async with service.watching_apps():
            await asyncio.sleep(0.2)

    asyncio.run(serve())
    assert checks == []
    monkeypatch.setattr(service, "email_available", lambda: True)
    asyncio.run(serve())
    # One failure does not end the checks, and stopping the server does.
    stopped_at = len(checks)
    assert stopped_at > 1
    asyncio.run(asyncio.sleep(0.05))
    assert len(checks) == stopped_at


def test_the_choice_is_saved_with_the_settings(client, owner):
    saved = client.get(SETTINGS, headers=owner).json()["data"]
    assert saved["email_alerts"] is True
    payload = {"name": "Developer", "preferences": saved["preferences"]}
    for sent, expected in ((False, False), (None, False), (True, True)):
        body = payload if sent is None else {**payload, "email_alerts": sent}
        answer = client.put(SETTINGS, headers=owner, json=body)
        assert answer.status_code == 200
        assert answer.json()["data"]["email_alerts"] is expected


def test_migration_adds_and_removes_both_parts(client, owner):
    spec = importlib.util.spec_from_file_location("app_alerts_migration", MIGRATION)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    def parts(connection):
        inspector = sa.inspect(connection)
        columns = {column["name"] for column in inspector.get_columns("users")}
        return inspector.has_table("app_alerts"), "email_alerts" in columns

    with engine.begin() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            # A fresh install has both before this revision runs.
            migration.upgrade()
            assert parts(connection) == (True, True)
            migration.downgrade()
            assert parts(connection) == (False, False)
            migration.upgrade()
            assert parts(connection) == (True, True)
        chosen = sa.text("SELECT email_alerts FROM users WHERE email = :email")
        assert connection.scalar(chosen, {"email": OWNER})
