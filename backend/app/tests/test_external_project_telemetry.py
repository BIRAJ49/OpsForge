from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.tests.test_project_operations import _create_project, _token


SNAPSHOT = {
    "pod_count": 3,
    "ready_pods": 2,
    "workload_count": 2,
    "ready_workloads": 2,
    "container_restarts": 4,
    "cpu_cores": 0.25,
    "memory_mib": 128.5,
    "requests_per_minute": None,
    "error_rate_percent": None,
    "p95_latency_ms": None,
}


def bearer(token):
    return {"Authorization": f"Bearer {token}"}


def connection_path(project_id):
    return f"/api/monitoring/projects/{project_id}/external-connection"


def ingest_path(project_id):
    return f"/api/monitoring/external/{project_id}/snapshots"


@pytest.fixture
def project_access(client):
    token = _token(client, "external-owner@example.com")
    project = _create_project(client, token, "external-app")
    return project["id"], bearer(token)


def issue(client, project_id, owner_headers):
    response = client.post(connection_path(project_id), headers=owner_headers)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["data"]["token"]


def observation(client, project_id, owner_headers):
    response = client.get(connection_path(project_id), headers=owner_headers)
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()["data"]


def age_snapshot(project_id, seconds):
    with SessionLocal() as db:
        db.get(ProjectTelemetryConnection, project_id).received_at = datetime.now(
            UTC
        ) - timedelta(seconds=seconds)
        db.commit()


def namespace_of(project_id):
    with SessionLocal() as db:
        return db.get(Project, project_id).namespace


def test_status_names_the_namespace_of_the_generated_files(client, project_access):
    project_id, owner_headers = project_access
    with SessionLocal() as db:
        db.get(Project, project_id).namespace = "shop"
        db.commit()
    assert observation(client, project_id, owner_headers)["namespace"] == "shop"
    with SessionLocal() as db:
        # It belongs to another environment, so no files can be generated for it.
        other = f"opsforge-tenant-{'a' * 32}-prod"
        db.get(Project, project_id).namespace = other
        db.commit()
    assert observation(client, project_id, owner_headers)["namespace"] == other


def test_connection_lifecycle_and_freshness(client, project_access):
    project_id, owner_headers = project_access
    assert observation(client, project_id, owner_headers)["mode"] == "not_connected"
    first = issue(client, project_id, owner_headers)
    initial = observation(client, project_id, owner_headers)
    assert initial == {
        "project_id": project_id,
        "source": "external_reporter",
        "mode": "awaiting_data",
        "received_at": None,
        "snapshot": None,
        "namespace": namespace_of(project_id),
    }
    with SessionLocal() as db:
        stored = db.get(ProjectTelemetryConnection, project_id)
        assert len(stored.token_digest) == 64
        assert first != stored.token_digest
    response = client.post(
        ingest_path(project_id), headers=bearer(first), json=SNAPSHOT
    )
    assert response.status_code == 200
    live = observation(client, project_id, owner_headers)
    assert live["mode"] == "live"
    assert datetime.fromisoformat(live["received_at"]).tzinfo is not None
    assert live["snapshot"] == SNAPSHOT
    assert first not in str(live)
    limited = client.post(
        ingest_path(project_id),
        headers=bearer(first),
        json={**SNAPSHOT, "ready_pods": 3},
    )
    assert limited.status_code == 429
    assert limited.headers["Retry-After"] == "30"
    assert observation(client, project_id, owner_headers)["snapshot"] == SNAPSHOT

    age_snapshot(project_id, 121)
    assert observation(client, project_id, owner_headers)["mode"] == "stale"
    second_snapshot = {
        **SNAPSHOT,
        "ready_pods": 3,
        "cpu_cores": None,
        "memory_mib": None,
    }
    response = client.post(
        ingest_path(project_id), headers=bearer(first), json=second_snapshot
    )
    assert response.status_code == 200
    assert observation(client, project_id, owner_headers)["snapshot"] == second_snapshot

    second = issue(client, project_id, owner_headers)
    assert first != second
    assert observation(client, project_id, owner_headers)["mode"] == "awaiting_data"
    assert (
        client.post(
            ingest_path(project_id), headers=bearer(first), json=SNAPSHOT
        ).status_code
        == 401
    )
    assert (
        client.post(
            ingest_path(project_id), headers=bearer(second), json=SNAPSHOT
        ).status_code
        == 200
    )
    for _ in range(2):
        response = client.delete(connection_path(project_id), headers=owner_headers)
        assert response.status_code == 200
    assert observation(client, project_id, owner_headers)["snapshot"] is None
    assert (
        client.post(
            ingest_path(project_id), headers=bearer(second), json=SNAPSHOT
        ).status_code
        == 401
    )
    with SessionLocal() as db:
        audit = db.scalars(
            select(AuditLog).where(AuditLog.action.like("external_telemetry_%"))
        ).all()
        assert [row.action for row in audit].count("external_telemetry_rotate") == 2
        assert [row.action for row in audit].count("external_telemetry_revoke") == 2
        assert all(row.resource_id == str(project_id) for row in audit)


def test_credentials_and_projects_are_isolated(client, project_access, admin_token):
    project_id, owner_headers = project_access
    credential = issue(client, project_id, owner_headers)
    outsider = _token(client, "external-other@example.com")
    foreign = _create_project(client, outsider, "foreign-app")["id"]
    for method in ("get", "post", "delete"):
        response = client.request(
            method, connection_path(project_id), headers=bearer(outsider)
        )
        assert response.status_code == 404
    for method in ("post", "delete"):
        assert (
            client.request(
                method, connection_path(project_id), headers=bearer(admin_token)
            ).status_code
            == 403
        )
    assert (
        observation(client, project_id, bearer(admin_token))["mode"] == "awaiting_data"
    )
    for token in ("x", token_urlsafe(32), outsider, credential):
        target = foreign if token == credential else project_id
        response = client.post(
            ingest_path(target), headers=bearer(token), json=SNAPSHOT
        )
        assert response.status_code == 401
        assert response.json()["error_code"] == "UNAUTHORIZED"
    assert client.post(ingest_path(project_id), json=SNAPSHOT).status_code == 401
    assert (
        client.get(connection_path(project_id), headers=bearer(credential)).status_code
        == 401
    )


def test_disabled_monitoring_and_inactive_owner_block_ingestion(client, project_access):
    project_id, owner_headers = project_access
    credential = issue(client, project_id, owner_headers)
    with SessionLocal() as db:
        db.get(Project, project_id).monitoring_enabled = False
        db.commit()
    assert observation(client, project_id, owner_headers)["mode"] == "disabled"
    assert (
        client.post(connection_path(project_id), headers=owner_headers).status_code
        == 409
    )
    assert (
        client.post(
            ingest_path(project_id), headers=bearer(credential), json=SNAPSHOT
        ).status_code
        == 401
    )
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        project.monitoring_enabled = True
        project.owner.is_active = False
        db.commit()
    assert (
        client.post(
            ingest_path(project_id), headers=bearer(credential), json=SNAPSHOT
        ).status_code
        == 401
    )


def test_malformed_and_oversize_observations_are_not_saved(client, project_access):
    project_id, owner_headers = project_access
    credential = issue(client, project_id, owner_headers)
    headers = bearer(credential)
    for payload in (
        {**SNAPSHOT, "ready_pods": 4},
        {**SNAPSHOT, "pod_count": -1},
        {**SNAPSHOT, "cpu_cores": "0.5"},
        {**SNAPSHOT, "namespace": "foreign"},
        {**SNAPSHOT, "memory_mib": -1},
        {"pod_count": 0},
    ):
        response = client.post(ingest_path(project_id), headers=headers, json=payload)
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"
    for body in (
        b"not-json",
        b'{"pod_count":0,"ready_pods":0,"container_restarts":0,"cpu_cores":NaN}',
    ):
        response = client.post(ingest_path(project_id), headers=headers, content=body)
        assert response.status_code == 422
    response = client.post(
        ingest_path(project_id), headers=headers, content=b" " * 2049
    )
    assert response.status_code == 413
    assert response.json()["error_code"] == "PAYLOAD_TOO_LARGE"
    assert observation(client, project_id, owner_headers)["mode"] == "awaiting_data"
    response = client.post(
        ingest_path(project_id),
        headers=headers,
        json={"pod_count": 0, "ready_pods": 0, "container_restarts": 0},
    )
    assert response.status_code == 200
    assert observation(client, project_id, owner_headers)["snapshot"] == {
        "pod_count": 0,
        "ready_pods": 0,
        "workload_count": None,
        "ready_workloads": None,
        "container_restarts": 0,
        "cpu_cores": None,
        "memory_mib": None,
        "requests_per_minute": None,
        "error_rate_percent": None,
        "p95_latency_ms": None,
    }
