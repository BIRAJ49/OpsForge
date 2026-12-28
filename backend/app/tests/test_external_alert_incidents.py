from json import loads

import pytest
from sqlalchemy import func, select

from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.healing_action import HealingAction
from app.models.incident import Incident
from app.models.project import Project
from app.services.external_alert_incident_service import EXTERNAL_INCIDENT_SOURCE
from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    age_snapshot,
    bearer,
    connection_path,
    ingest_path,
    issue,
)
from app.tests.test_project_operations import _create_project, _token


@pytest.fixture
def scope(client):
    token = _token(client, "external-alert-owner@example.com")
    project = _create_project(client, token, "external-alert-checkout")
    return project["id"], bearer(token)


def alert_path(project_id):
    return f"/api/monitoring/projects/{project_id}/external-alerts"


def current(client, project_id, owner):
    result = client.get(alert_path(project_id), headers=owner)
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    return result.json()["data"]


def report(client, project_id, token, *, total, ready):
    response = client.post(
        ingest_path(project_id),
        headers=bearer(token),
        json={**SNAPSHOT, "pod_count": total, "ready_pods": ready},
    )
    assert response.status_code == 200


def record(client, project_id, owner, alert_id):
    return client.post(f"{alert_path(project_id)}/{alert_id}/incident", headers=owner)


def test_conditions_are_derived_only_from_fresh_readiness_reports(client, scope):
    project_id, owner = scope
    assert current(client, project_id, owner)["mode"] == "not_connected"
    assert record(client, project_id, owner, "a" * 64).status_code == 409
    token = issue(client, project_id, owner)
    assert current(client, project_id, owner)["mode"] == "awaiting_data"
    report(client, project_id, token, total=3, ready=3)
    # The numeric snapshot has cumulative restarts, not a measured restart rate.
    healthy = current(client, project_id, owner)
    assert healthy["mode"] == "live"
    assert healthy["items"] == []
    age_snapshot(project_id, 31)
    report(client, project_id, token, total=0, ready=0)
    empty = current(client, project_id, owner)["items"][0]
    assert empty["rule"] == "no_active_pods"
    assert empty["severity"] == "low"
    assert "may be intentional" in empty["summary"]
    age_snapshot(project_id, 31)
    report(client, project_id, token, total=3, ready=0)
    unready = current(client, project_id, owner)["items"][0]
    assert unready["rule"] == "pod_readiness"
    assert unready["severity"] == "high"
    assert unready["pod_count"] == 3
    assert unready["ready_pods"] == 0
    assert unready["id"] != empty["id"]
    assert record(client, project_id, owner, empty["id"]).status_code == 404
    assert current(client, project_id, owner)["items"] == [unready]
    age_snapshot(project_id, 121)
    stale = current(client, project_id, owner)
    assert stale["mode"] == "stale"
    assert stale["items"] == []
    assert record(client, project_id, owner, unready["id"]).status_code == 409
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(Incident)) == 0
        db.get(Project, project_id).monitoring_enabled = False
        db.commit()
    assert current(client, project_id, owner)["mode"] == "disabled"
    assert record(client, project_id, owner, unready["id"]).status_code == 409


def test_external_incident_retains_original_report_and_deduplicates(client, scope):
    project_id, owner = scope
    token = issue(client, project_id, owner)
    report(client, project_id, token, total=3, ready=2)
    live = current(client, project_id, owner)
    alert = live["items"][0]
    assert alert["severity"] == "medium"
    first = record(client, project_id, owner, alert["id"])
    assert first.status_code == 201
    incident = first.json()["data"]
    assert incident["project_id"] == project_id
    assert incident["source"] == EXTERNAL_INCIDENT_SOURCE
    assert incident["root_cause_summary"] is None
    assert incident["status"] == "open"
    assert incident["title"] == "External workload readiness: 2/3 pods ready"
    duplicate = record(client, project_id, owner, alert["id"])
    assert duplicate.status_code == 200
    assert duplicate.json()["data"]["id"] == incident["id"]

    age_snapshot(project_id, 31)
    report(client, project_id, token, total=4, ready=1)
    newer = current(client, project_id, owner)["items"][0]
    assert newer["id"] != alert["id"]
    assert record(client, project_id, owner, alert["id"]).status_code == 404
    assert (
        record(client, project_id, owner, newer["id"]).json()["data"]["id"]
        == incident["id"]
    )
    path = f"/api/incidents/{incident['id']}"
    assert (
        client.patch(path, headers=owner, json={"status": "investigating"}).status_code
        == 200
    )
    assert (
        record(client, project_id, owner, newer["id"]).json()["data"]["id"]
        == incident["id"]
    )
    with SessionLocal() as db:
        stored = db.get(Incident, incident["id"])
        assert loads(stored.evidence) == {
            "rule": "pod_readiness",
            "alert_id": alert["id"],
            "report_received_at": live["received_at"],
            "pod_count": 3,
            "ready_pods": 2,
        }
        assert (
            db.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(AuditLog.action == "Record self-reported external alert")
            )
            == 1
        )

    # Resolution is manual. A later unhealthy observation can be recorded again.
    resolved = client.post(path + "/resolve", headers=owner)
    assert resolved.json()["data"]["status"] == "resolved"
    assert resolved.json()["data"]["resolved_at"] is not None
    second = record(client, project_id, owner, newer["id"])
    assert second.status_code == 201
    second_id = second.json()["data"]["id"]
    assert second_id != incident["id"]
    client.post(f"/api/incidents/{second_id}/resolve", headers=owner)
    assert record(client, project_id, owner, newer["id"]).status_code == 200
    assert (
        len(
            client.get(
                f"/api/monitoring/projects/{project_id}/incidents", headers=owner
            ).json()["data"]
        )
        == 2
    )
    assert client.delete(connection_path(project_id), headers=owner).status_code == 200
    assert current(client, project_id, owner)["mode"] == "not_connected"
    assert record(client, project_id, owner, newer["id"]).status_code == 409
    assert (
        client.get(path, headers=owner).json()["data"]["source"]
        == EXTERNAL_INCIDENT_SOURCE
    )


def test_owner_only_record_and_no_remediation_authority(client, scope, admin_token):
    project_id, owner = scope
    reporter = issue(client, project_id, owner)
    report(client, project_id, reporter, total=2, ready=0)
    alert = current(client, project_id, owner)["items"][0]
    foreign = bearer(_token(client, "external-alert-foreign@example.com"))
    assert client.get(alert_path(project_id), headers=foreign).status_code == 404
    assert record(client, project_id, foreign, alert["id"]).status_code == 404
    assert (
        client.get(alert_path(project_id), headers=bearer(reporter)).status_code == 401
    )
    assert record(client, project_id, bearer(reporter), alert["id"]).status_code == 401
    admin = bearer(admin_token)
    assert current(client, project_id, admin)["items"] == [alert]
    assert record(client, project_id, admin, alert["id"]).status_code == 403
    incident_id = record(client, project_id, owner, alert["id"]).json()["data"]["id"]
    path = f"/api/incidents/{incident_id}"
    assert client.get(path, headers=foreign).status_code == 404
    for action in ("analyze", "restart", "rollback"):
        denied = client.post(f"{path}/{action}", headers=owner)
        assert denied.status_code == 409
    assert client.patch(path, headers=owner, json={"evidence": None}).status_code == 409
    for endpoint, payload in (
        ("/api/healing/analyze", {"signal": "unready"}),
        (
            "/api/healing/actions",
            {"action_type": "restart deployment", "parameters": {"workload": "web"}},
        ),
    ):
        response = client.post(
            endpoint,
            headers=owner,
            json={**payload, "project_id": project_id, "incident_id": incident_id},
        )
        assert response.status_code == 409
    assert client.get(path + "/ai-analysis", headers=owner).json()["data"] == {}
    assert (
        client.post(
            "/api/incidents",
            headers=owner,
            json={
                "project_id": project_id,
                "title": "Spoofed source",
                "severity": "high",
                "affected_service": "checkout",
                "source": EXTERNAL_INCIDENT_SOURCE,
            },
        ).status_code
        == 422
    )
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(HealingAction)) == 0


def test_healing_rejects_mismatched_incident_reference(client, scope):
    project_id, owner = scope
    other = _create_project(client, owner["Authorization"].split()[1], "other-app")[
        "id"
    ]
    response = client.post(
        "/api/incidents",
        headers=owner,
        json={
            "project_id": project_id,
            "title": "Manual incident",
            "severity": "low",
            "affected_service": "checkout",
        },
    )
    incident_id = response.json()["data"]["id"]
    payload = {
        "incident_id": incident_id,
        "signal": "check observation",
        "project_id": other,
    }
    assert (
        client.post("/api/healing/analyze", headers=owner, json=payload).status_code
        == 409
    )
    assert (
        client.post(
            "/api/healing/analyze",
            headers=owner,
            json={**payload, "project_id": project_id},
        ).status_code
        == 200
    )
