from datetime import UTC, datetime, timedelta
from json import dumps

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.services import project_telemetry_connection_service as telemetry
from app.services import project_telemetry_history as history
from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    bearer,
    connection_path,
    ingest_path,
    issue,
    observation,
)
from app.tests.test_project_operations import _create_project, _token


@pytest.fixture
def project_access(client):
    token = _token(client, "external-history-owner@example.com")
    project = _create_project(client, token, "external-history-app")
    return project["id"], bearer(token)


@pytest.fixture
def clock(monkeypatch):
    current = [datetime(2026, 12, 26, 1, 0, 0, tzinfo=UTC)]

    class FixedClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return current[0].astimezone(tz) if tz else current[0].replace(tzinfo=None)

    monkeypatch.setattr(history, "datetime", FixedClock)
    monkeypatch.setattr(telemetry, "datetime", FixedClock)

    def advance(seconds):
        current[0] += timedelta(seconds=seconds)
        return current[0]

    return advance


def path(project_id):
    return f"/api/monitoring/projects/{project_id}/external-history"


def read(client, project_id, owner):
    result = client.get(path(project_id), headers=owner)
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    return result.json()["data"]


def enable(client, project_id, owner):
    result = client.post(path(project_id), headers=owner)
    assert result.status_code == 200
    return result.json()["data"]


def submit(client, project_id, token, snapshot=SNAPSHOT):
    return client.post(ingest_path(project_id), headers=bearer(token), json=snapshot)


def stored_snapshot(project_id):
    with SessionLocal() as db:
        return db.get(ProjectTelemetryConnection, project_id).snapshot


def test_owner_opt_in_buckets_and_no_legacy_snapshot_leak(
    client, project_access, clock
):
    project_id, owner = project_access
    initial = read(client, project_id, owner)
    assert initial["mode"] == "not_connected"
    assert not initial["can_enable"]
    assert client.post(path(project_id), headers=owner).status_code == 409
    token = issue(client, project_id, owner)
    disabled = read(client, project_id, owner)
    assert disabled["mode"] == "disabled"
    assert disabled["can_enable"]
    assert submit(client, project_id, token).status_code == 200
    assert stored_snapshot(project_id) == SNAPSHOT
    assert enable(client, project_id, owner)["mode"] == "awaiting_data"
    assert observation(client, project_id, owner)["snapshot"] == SNAPSHOT
    # Nothing is backfilled when the owner turns on retention.
    assert read(client, project_id, owner)["points"] == []
    stamp = clock(31)
    next_snapshot = {**SNAPSHOT, "cpu_cores": 0.5}
    assert submit(client, project_id, token, next_snapshot).status_code == 200
    active = read(client, project_id, owner)
    assert active["mode"] == "live"
    assert active["interval_seconds"] == 300
    assert active["window_seconds"] == 21600
    assert active["points"] == [
        {
            "timestamp": int(stamp.timestamp()),
            **next_snapshot,
            "requests_per_minute": None,
            "error_rate_percent": None,
            "p95_latency_ms": None,
        }
    ]
    assert observation(client, project_id, owner)["snapshot"] == next_snapshot
    assert enable(client, project_id, owner)["points"] == active["points"]
    assert (
        submit(client, project_id, token, {**SNAPSHOT, "cpu_cores": 9}).status_code
        == 429
    )
    assert read(client, project_id, owner)["points"] == active["points"]

    latest = clock(31)
    idle_cpu = {**SNAPSHOT, "cpu_cores": 0}
    assert submit(client, project_id, token, idle_cpu).status_code == 200
    points = read(client, project_id, owner)["points"]
    assert len(points) == 1
    assert points[0]["cpu_cores"] == 0
    assert points[0]["timestamp"] == int(latest.timestamp())
    clock(600)
    missing = {**SNAPSHOT, "cpu_cores": None}
    assert submit(client, project_id, token, missing).status_code == 200
    current = read(client, project_id, owner)
    assert [point["cpu_cores"] for point in current["points"]] == [0, None]
    assert len(current["points"]) == 2  # No fabricated sample in the skipped bucket.
    clock(121)
    stale = read(client, project_id, owner)
    assert stale["mode"] == "stale"
    assert stale["points"] == current["points"]
    clock(21600)
    expired = read(client, project_id, owner)
    assert expired["mode"] == "stale"
    assert expired["points"] == []
    assert len(stored_snapshot(project_id)[history.HISTORY_KEY]) == 2
    assert submit(client, project_id, token).status_code == 200
    assert len(stored_snapshot(project_id)[history.HISTORY_KEY]) == 1


def test_retention_access_disable_rotation_and_monitoring_off(
    client, project_access, clock, admin_token
):
    project_id, owner = project_access
    token = issue(client, project_id, owner)
    assert enable(client, project_id, owner)["enabled"]
    assert submit(client, project_id, token).status_code == 200
    outsider = bearer(_token(client, "external-history-other@example.com"))
    admin = bearer(admin_token)
    for method in ("GET", "POST", "DELETE"):
        assert (
            client.request(method, path(project_id), headers=outsider).status_code
            == 404
        )
        assert (
            client.request(method, path(project_id), headers=bearer(token)).status_code
            == 401
        )
    assert read(client, project_id, admin)["enabled"]
    for method in ("POST", "DELETE"):
        assert (
            client.request(method, path(project_id), headers=admin).status_code == 403
        )
    hidden = {**SNAPSHOT, history.HISTORY_KEY: [[123, 999]]}
    clock(31)
    assert submit(client, project_id, token, hidden).status_code == 422
    assert len(read(client, project_id, owner)["points"]) == 1

    with SessionLocal() as db:
        db.get(Project, project_id).monitoring_enabled = False
        db.commit()
    paused = read(client, project_id, owner)
    assert paused["mode"] == "monitoring_disabled"
    assert paused["enabled"] and paused["points"] == []
    assert client.post(path(project_id), headers=owner).status_code == 409
    assert client.delete(path(project_id), headers=owner).status_code == 200
    assert stored_snapshot(project_id) == SNAPSHOT
    with SessionLocal() as db:
        db.get(Project, project_id).monitoring_enabled = True
        db.commit()
    assert not read(client, project_id, owner)["enabled"]
    assert client.delete(path(project_id), headers=owner).status_code == 200
    assert submit(client, project_id, token).status_code == 200
    assert stored_snapshot(project_id) == SNAPSHOT

    enable(client, project_id, owner)
    clock(31)
    assert submit(client, project_id, token).status_code == 200
    new = issue(client, project_id, owner)
    assert read(client, project_id, owner)["mode"] == "disabled"
    assert stored_snapshot(project_id) is None
    assert submit(client, project_id, token).status_code == 401
    enable(client, project_id, owner)
    assert submit(client, project_id, new).status_code == 200
    assert client.delete(connection_path(project_id), headers=owner).status_code == 200
    assert read(client, project_id, owner)["mode"] == "not_connected"
    assert client.delete(path(project_id), headers=owner).status_code == 409

    with SessionLocal() as db:
        actions = db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action.in_(
                    ("external_history_enable", "external_history_disable")
                )
            )
        )
        assert actions == 5


def test_compact_history_is_bounded_and_preserves_optional_http_values(monkeypatch):
    start = datetime(2026, 12, 26, 1, 0, tzinfo=UTC)
    snapshot = {
        **SNAPSHOT,
        "requests_per_minute": 120.5,
        "error_rate_percent": 0,
        "p95_latency_ms": 82.1,
    }
    assert history.capture(None, snapshot, start) == snapshot
    assert history.latest_snapshot(None) is None
    stored = {history.HISTORY_KEY: []}
    for index in range(90):
        stored = history.capture(stored, snapshot, start + timedelta(minutes=5 * index))
    points = stored[history.HISTORY_KEY]
    assert len(points) == history.MAX_POINTS
    assert (
        len(dumps(points, separators=(",", ":")).encode()) <= history.MAX_HISTORY_BYTES
    )
    assert points[-1][-3:] == [120.5, 0, 82.1]
    assert points[0][0] == int(
        (start + timedelta(minutes=5 * (90 - history.MAX_POINTS))).timestamp()
    )
    assert history.latest_snapshot(stored) == snapshot

    # Byte cap also drops old points independently of the count cap.
    single_size = len(dumps([points[-1]], separators=(",", ":")).encode())
    monkeypatch.setattr(history, "MAX_HISTORY_BYTES", single_size + 8)
    reduced = history.capture(stored, snapshot, start + timedelta(minutes=450))
    assert len(reduced[history.HISTORY_KEY]) == 1
    assert (
        len(dumps(reduced[history.HISTORY_KEY], separators=(",", ":")).encode())
        <= history.MAX_HISTORY_BYTES
    )
