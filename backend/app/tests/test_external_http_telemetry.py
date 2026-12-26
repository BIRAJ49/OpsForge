import pytest

from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    age_snapshot,
    bearer,
    ingest_path,
    issue,
    observation,
)
from app.tests.test_project_operations import _create_project, _token

HTTP = {
    "requests_per_minute": 120.5,
    "error_rate_percent": 2.5,
    "p95_latency_ms": 82.1,
}


@pytest.fixture
def project_access(client):
    token = _token(client, "external-http-owner@example.com")
    project = _create_project(client, token, "external-http-app")
    return project["id"], bearer(token)


def test_external_http_metrics_lifecycle(client, project_access):
    project_id, owner = project_access
    token = issue(client, project_id, owner)
    payload = {**SNAPSHOT, **HTTP}
    path = ingest_path(project_id)
    assert client.post(path, headers=bearer(token), json=payload).status_code == 200
    active = observation(client, project_id, owner)
    assert active["mode"] == "live"
    assert active["snapshot"] == payload

    outsider = _token(client, "external-http-other@example.com")
    foreign = _create_project(client, outsider, "external-http-other")["id"]
    assert (
        client.post(
            ingest_path(foreign), headers=bearer(token), json=payload
        ).status_code
        == 401
    )
    assert client.post(path, headers=bearer(token), json=payload).status_code == 429
    age_snapshot(project_id, 31)
    idle = {**SNAPSHOT, "requests_per_minute": 0}
    assert client.post(path, headers=bearer(token), json=idle).status_code == 200
    assert observation(client, project_id, owner)["snapshot"] == idle

    # A client using the original contract can overwrite the latest snapshot;
    # previous HTTP values must not silently persist.
    age_snapshot(project_id, 31)
    legacy = {key: value for key, value in SNAPSHOT.items() if key not in HTTP}
    assert client.post(path, headers=bearer(token), json=legacy).status_code == 200
    assert observation(client, project_id, owner)["snapshot"] == SNAPSHOT
    age_snapshot(project_id, 121)
    assert observation(client, project_id, owner)["mode"] == "stale"
    issue(client, project_id, owner)
    assert observation(client, project_id, owner)["snapshot"] is None
    assert client.post(path, headers=bearer(token), json=payload).status_code == 401


def test_http_metrics_strict_bounds_and_consistency(client, project_access):
    project_id, owner = project_access
    token = issue(client, project_id, owner)
    path = ingest_path(project_id)
    for fields in (
        {"requests_per_minute": -1},
        {"requests_per_minute": 1_000_000_001},
        {"requests_per_minute": "5"},
        {"requests_per_minute": True},
        {"requests_per_minute": 1, "error_rate_percent": 100.01},
        {"requests_per_minute": 1, "error_rate_percent": -1},
        {"error_rate_percent": 0},
        {"requests_per_minute": 0, "error_rate_percent": 0},
        {"requests_per_minute": 0, "p95_latency_ms": 15},
        {"p95_latency_ms": 3_600_001},
        {"p95_latency_ms": -1},
        {"p95_latency_ms": "50"},
        {"prometheus_url": "operator-private-endpoint"},
    ):
        response = client.post(path, headers=bearer(token), json={**SNAPSHOT, **fields})
        assert response.status_code == 422
        assert response.json()["error_code"] == "VALIDATION_ERROR"
        assert "operator-private-endpoint" not in response.text
    response = client.post(
        path,
        headers=bearer(token),
        content=b'{"pod_count":1,"ready_pods":1,"container_restarts":0,"requests_per_minute":NaN}',
    )
    assert response.status_code == 422
    assert observation(client, project_id, owner)["mode"] == "awaiting_data"
    # Histogram instrumentation may be available even when the request counter is absent.
    latency_only = {**SNAPSHOT, "p95_latency_ms": 15}
    assert (
        client.post(path, headers=bearer(token), json=latency_only).status_code == 200
    )
    assert observation(client, project_id, owner)["snapshot"] == latency_only
