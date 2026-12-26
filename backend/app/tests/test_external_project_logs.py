from datetime import UTC, datetime, timedelta

import pytest

from app.core.database import SessionLocal
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    bearer,
    connection_path,
    ingest_path,
    issue,
    observation,
)
from app.tests.test_project_operations import _create_project, _token


def logs_path(project_id):
    return f"/api/monitoring/projects/{project_id}/external-logs"


def submit_path(project_id):
    return f"/api/monitoring/external/{project_id}/logs"


def tail(*messages, timestamp=None):
    timestamp = timestamp or datetime.now(UTC).isoformat()
    return {
        "pod": "checkout-api-abc",
        "container": "app",
        "rows": [{"timestamp": timestamp, "message": message} for message in messages],
    }


@pytest.fixture
def log_project(client):
    owner = _token(client, "external-logs-owner@example.com")
    project_id = _create_project(client, owner, "checkout-external")["id"]
    return project_id, bearer(owner)


def read(client, project_id, headers):
    response = client.get(logs_path(project_id), headers=headers)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["data"]


def enable(client, project_id, headers):
    response = client.post(logs_path(project_id), headers=headers)
    assert response.status_code == 200
    return response.json()["data"]


def age(project_id, minutes):
    with SessionLocal() as db:
        db.get(ProjectTelemetryConnection, project_id).logs_received_at = datetime.now(
            UTC
        ) - timedelta(minutes=minutes)
        db.commit()


def test_explicit_opt_in_latest_tail_and_credential_lifecycle(client, log_project):
    project_id, owner = log_project
    path = submit_path(project_id)
    assert read(client, project_id, owner)["mode"] == "not_connected"
    assert client.post(logs_path(project_id), headers=owner).status_code == 409
    token = issue(client, project_id, owner)
    reporter = bearer(token)
    report = tail(
        "Service started",
        "Authorization: example-secret",
        "-----BEGIN PRIVATE KEY-----",
        "private-key-body",
        "-----END PRIVATE KEY-----",
        "Service ready",
    )
    assert read(client, project_id, owner)["mode"] == "disabled"
    assert client.post(path, headers=reporter, json=report).status_code == 403
    assert enable(client, project_id, owner)["mode"] == "awaiting_data"
    assert client.post(path, headers=reporter, json=report).status_code == 200
    live = read(client, project_id, owner)
    assert live["mode"] == "live"
    assert live["snapshot"]["pod"] == report["pod"]
    assert [row["message"] for row in live["snapshot"]["rows"]] == [
        "Service started",
        "[REDACTED]",
        "[REDACTED]",
        "[REDACTED]",
        "[REDACTED]",
        "Service ready",
    ]
    assert datetime.fromisoformat(live["received_at"]).tzinfo is not None
    assert enable(client, project_id, owner) == live
    with SessionLocal() as db:
        stored = db.get(ProjectTelemetryConnection, project_id)
        assert stored.log_snapshot == live["snapshot"]
        assert "example-secret" not in str(stored.log_snapshot)
    limited = client.post(path, headers=reporter, json=tail("Other message"))
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "30"
    assert read(client, project_id, owner) == live
    assert (
        client.post(
            ingest_path(project_id), headers=reporter, json=SNAPSHOT
        ).status_code
        == 200
    )
    age(project_id, 6)
    stale = read(client, project_id, owner)
    assert stale["mode"] == "stale"
    assert stale["snapshot"] is None
    assert (
        client.post(path, headers=reporter, json=tail("New message")).status_code == 200
    )
    assert (
        read(client, project_id, owner)["snapshot"]["rows"][0]["message"]
        == "New message"
    )
    result = client.delete(logs_path(project_id), headers=owner)
    assert result.status_code == 200
    assert result.json()["data"]["mode"] == "disabled"
    with SessionLocal() as db:
        stored = db.get(ProjectTelemetryConnection, project_id)
        assert stored.log_snapshot is None
        assert stored.logs_received_at is None
    assert observation(client, project_id, owner)["snapshot"] == SNAPSHOT

    enable(client, project_id, owner)
    assert client.post(path, headers=reporter, json=report).status_code == 200
    next_token = issue(client, project_id, owner)
    assert read(client, project_id, owner)["mode"] == "disabled"
    assert client.post(path, headers=reporter, json=report).status_code == 401
    assert client.post(path, headers=bearer(next_token), json=report).status_code == 403
    enable(client, project_id, owner)
    assert client.post(path, headers=bearer(next_token), json=report).status_code == 200
    assert client.delete(connection_path(project_id), headers=owner).status_code == 200
    assert read(client, project_id, owner)["mode"] == "not_connected"
    assert client.post(path, headers=bearer(next_token), json=report).status_code == 401


def test_external_log_access_scope_and_disabled_monitoring(
    client, log_project, admin_token
):
    project_id, owner = log_project
    reporter = bearer(issue(client, project_id, owner))
    enable(client, project_id, owner)
    outsider = _token(client, "external-logs-other@example.com")
    foreign = _create_project(client, outsider, "other-external")["id"]
    for method in ("GET", "POST", "DELETE"):
        assert (
            client.request(
                method, logs_path(project_id), headers=bearer(outsider)
            ).status_code
            == 404
        )
    for method in ("POST", "DELETE"):
        assert (
            client.request(
                method, logs_path(project_id), headers=bearer(admin_token)
            ).status_code
            == 403
        )
    assert read(client, project_id, bearer(admin_token))["mode"] == "awaiting_data"
    report = tail("healthy")
    assert client.get(logs_path(project_id), headers=reporter).status_code == 401
    assert (
        client.post(submit_path(foreign), headers=reporter, json=report).status_code
        == 401
    )
    assert (
        client.post(submit_path(project_id), headers=owner, json=report).status_code
        == 401
    )
    assert client.post(submit_path(project_id), json=report).status_code == 401
    with SessionLocal() as db:
        db.get(Project, project_id).monitoring_enabled = False
        db.commit()
    assert read(client, project_id, owner)["mode"] == "monitoring_disabled"
    assert client.post(logs_path(project_id), headers=owner).status_code == 409
    assert (
        client.post(submit_path(project_id), headers=reporter, json=report).status_code
        == 401
    )
    assert client.delete(logs_path(project_id), headers=owner).status_code == 200


def test_external_log_report_is_bounded_and_validated(client, log_project):
    project_id, owner = log_project
    reporter = bearer(issue(client, project_id, owner))
    enable(client, project_id, owner)
    path = submit_path(project_id)
    now = datetime.now(UTC)
    for invalid in (
        tail("private-value", timestamp="2026-12-25"),
        tail("private-value", timestamp=(now - timedelta(minutes=66)).isoformat()),
        tail("private-value", timestamp=(now + timedelta(minutes=6)).isoformat()),
        tail("x" * 1001),
        tail(*["x"] * 51),
        {**tail("x"), "container": "../other"},
        {**tail("x"), "namespace": "foreign"},
    ):
        response = client.post(path, headers=reporter, json=invalid)
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"
        assert "private-value" not in response.text
    assert (
        client.post(path, headers=reporter, content=b"x" * (24 * 1024 + 1)).status_code
        == 413
    )
    assert read(client, project_id, owner)["mode"] == "awaiting_data"
    assert client.post(path, headers=reporter, json=tail()).status_code == 200
    assert read(client, project_id, owner)["snapshot"]["rows"] == []
