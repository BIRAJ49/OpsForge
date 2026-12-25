from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException

from app.core.database import SessionLocal
from app.models.incident import Incident
from app.models.project import Project
from app.services import project_evidence_service as service
from app.tests.test_project_operations import _create_project, _token


def test_evidence_returns_only_owned_observations_and_no_raw_logs(client, monkeypatch):
    token = _token(client, "evidence-owner@example.com")
    other_token = _token(client, "evidence-other@example.com")
    own = _create_project(client, token, "checkout")
    other = _create_project(client, other_token, "billing")
    with SessionLocal() as db:
        namespace = db.get(Project, own["id"]).namespace
        for project, title in ((own, "Own incident"), (other, "Foreign incident")):
            db.add(
                Incident(
                    project_id=project["id"],
                    title=title,
                    severity="high",
                    affected_service="api",
                )
            )
        db.commit()
    proof = Mock(return_value=namespace)
    monkeypatch.setattr(service, "verify_project_namespace", proof)
    monkeypatch.setattr(service.settings, "MONITORING_MODE", "prometheus")
    deployment = AsyncMock(
        return_value={
            "registered": True,
            "health_status": "Degraded",
            "operation_phase": "Failed",
            "failure_reason": "Sync failed",
            "last_synced_revision": "1" * 40,
            "raw": "private diagnostic",
        }
    )
    monkeypatch.setattr(service.argocd_service, "status", deployment)
    alerts = Mock(
        return_value={
            "mode": "prometheus",
            "items": [
                {
                    "name": "ReplicaUnavailable",
                    "severity": "warning",
                    "service": "api",
                    "summary": "private diagnostic",
                }
            ],
        }
    )
    monkeypatch.setattr(service.monitoring_service, "_project_alerts", alerts)
    log_rows = [
        {
            "namespace": namespace,
            "severity": "ERROR",
            "service": "api",
            "pod": "api-1",
            "timestamp": "2026-12-25T00:00:00Z",
            "message": "private diagnostic",
        },
        {"namespace": namespace, "severity": "INFO", "message": "other"},
        {"namespace": "foreign", "severity": "ERROR", "service": "foreign-service"},
    ]
    logs = Mock(return_value={"mode": "loki", "rows": log_rows})
    monkeypatch.setattr(service.logs_service, "logs", logs)
    headers = {"Authorization": f"Bearer {token}"}
    assert (
        client.get(
            f"/api/monitoring/projects/{other['id']}/evidence", headers=headers
        ).status_code
        == 404
    )
    proof.assert_not_called()
    response = client.get(
        f"/api/monitoring/projects/{own['id']}/evidence", headers=headers
    )
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["mode"] == "observed"
    assert data["deployment"]["health_status"] == "Degraded"
    assert data["alerts"]["observed_count"] == 1
    assert data["logs"]["observed_count"] == 2
    assert data["logs"]["error_count"] == 1
    assert [row["title"] for row in data["incidents"]] == ["Own incident"]
    assert "private diagnostic" not in str(data)
    assert "foreign-service" not in str(data)
    logs.assert_called_once_with(namespace=namespace, limit=50, allow_mock=False)
    alerts.assert_called_once_with(namespace)


@pytest.mark.parametrize("disabled", [True, False])
def test_disabled_or_unverified_evidence_never_fetches_live_sources(
    client, monkeypatch, disabled
):
    token = _token(client, f"evidence-disabled-{str(disabled).lower()}@example.com")
    project = _create_project(client, token, "checkout")
    with SessionLocal() as db:
        db.get(Project, project["id"]).monitoring_enabled = not disabled
        db.commit()
    proof = Mock(side_effect=HTTPException(409, "unverified"))
    deployment = AsyncMock()
    alerts = Mock()
    logs = Mock()
    monkeypatch.setattr(service, "verify_project_namespace", proof)
    monkeypatch.setattr(service.argocd_service, "status", deployment)
    monkeypatch.setattr(service.monitoring_service, "_project_alerts", alerts)
    monkeypatch.setattr(service.logs_service, "logs", logs)
    response = client.get(
        f"/api/monitoring/projects/{project['id']}/evidence",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert response.json()["data"]["mode"] == (
        "disabled" if disabled else "unavailable"
    )
    deployment.assert_not_called()
    alerts.assert_not_called()
    logs.assert_not_called()


@pytest.mark.parametrize("configured,registered", [(False, False), (True, True)])
def test_unavailable_sources_do_not_fabricate_evidence(
    client, monkeypatch, configured, registered
):
    token = _token(client, f"evidence-down-{str(configured).lower()}@example.com")
    project = _create_project(client, token, "checkout")
    monkeypatch.setattr(
        service, "verify_project_namespace", Mock(return_value=project["namespace"])
    )
    monkeypatch.setattr(
        service.settings, "MONITORING_MODE", "prometheus" if configured else "mock"
    )
    status = (
        AsyncMock(side_effect=HTTPException(502, "offline"))
        if registered
        else AsyncMock(return_value={"registered": False})
    )
    monkeypatch.setattr(service.argocd_service, "status", status)
    monkeypatch.setattr(
        service.monitoring_service,
        "_project_alerts",
        Mock(return_value={"mode": "unavailable", "items": []}),
    )
    monkeypatch.setattr(
        service.logs_service,
        "logs",
        Mock(return_value={"mode": "unavailable", "rows": []}),
    )
    packet = client.get(
        f"/api/monitoring/projects/{project['id']}/evidence",
        headers={"Authorization": f"Bearer {token}"},
    ).json()["data"]
    assert packet["deployment"]["mode"] == (
        "unavailable" if registered else "not_connected"
    )
    for key in ("alerts", "logs"):
        assert packet[key] == {"mode": "unavailable", "items": []}
