from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import pytest
import yaml
from fastapi import HTTPException

from app.core.database import SessionLocal
from app.models.project import Project
from app.services import monitoring_service, project_alert_incident_service as service
from app.tests.test_project_operations import _create_project, _token


def _alert(namespace):
    return {
        "state": "firing",
        "activeAt": "2026-12-25T00:00:00Z",
        "labels": {
            "namespace": namespace,
            "alertname": "ProjectUnavailable",
            "deployment": "api",
            "severity": "warning",
        },
        "annotations": {"summary": "token=do-not-expose"},
    }


def test_alert_occurrence_is_stable_scoped_and_redacted(monkeypatch):
    own = _alert("own")
    foreign = _alert("foreign")
    pending = {**own, "state": "pending"}
    malformed = {**own, "activeAt": "invalid"}
    monkeypatch.setattr(
        monitoring_service,
        "_prometheus_get",
        Mock(return_value={"alerts": [own, foreign, pending, malformed]}),
    )
    result = monitoring_service._project_alerts("own")
    assert result["mode"] == "prometheus"
    assert len(result["items"]) == 2
    row, bad = result["items"]
    assert row["service"] == "api"
    assert row["summary"] == "[REDACTED]"
    assert len(row["id"]) == 64
    assert row["active_at"] == "2026-12-25T00:00:00+00:00"
    assert bad["id"] is None
    assert monitoring_service._project_alert_row(own, "own")["id"] == row["id"]
    changed = deepcopy(own)
    changed["activeAt"] = "2026-12-25T01:00:00Z"
    assert monitoring_service._project_alert_row(changed, "own")["id"] != row["id"]
    assert monitoring_service._project_alert_row(foreign, "foreign")["id"] != row["id"]


def test_alert_recording_authorizes_rechecks_deduplicates_and_filters_history(
    client, monkeypatch
):
    token = _token(client, "alert-owner@example.com")
    other_token = _token(client, "alert-other@example.com")
    project = _create_project(client, token, "checkout")
    other = _create_project(client, other_token, "billing")
    with SessionLocal() as db:
        namespace = db.get(Project, project["id"]).namespace
    alert = monitoring_service._project_alert_row(_alert(namespace), namespace)
    monkeypatch.setattr(service.settings, "MONITORING_MODE", "prometheus")
    proof = Mock(return_value=namespace)
    monkeypatch.setattr(service, "verify_project_namespace", proof)
    live = Mock(return_value={"mode": "prometheus", "items": [alert]})
    monkeypatch.setattr(service, "_project_alerts", live)

    headers = {"Authorization": f"Bearer {token}"}
    path = f"/api/monitoring/projects/{project['id']}"
    action = f"/alerts/{alert['id']}/incident"
    assert (
        client.post(
            f"/api/monitoring/projects/{other['id']}{action}", headers=headers
        ).status_code
        == 404
    )
    proof.assert_not_called()
    first = client.post(path + action, headers=headers)
    assert first.status_code == 201
    incident = first.json()["data"]
    assert incident["project_id"] == project["id"]
    assert incident["severity"] == "medium"
    assert incident["root_cause_summary"] is None
    assert incident["source"] == "prometheus"
    again = client.post(path + action, headers=headers)
    assert again.status_code == 200
    assert again.json()["data"]["id"] == incident["id"]
    history = client.get(path + "/incidents", headers=headers).json()["data"]
    assert [row["id"] for row in history] == [incident["id"]]
    assert (
        client.get(
            path + "/incidents", headers={"Authorization": f"Bearer {other_token}"}
        ).status_code
        == 404
    )

    live.return_value = {"mode": "prometheus", "items": []}
    assert client.post(path + action, headers=headers).status_code == 404
    live.return_value = {"mode": "unavailable", "items": []}
    assert client.post(path + action, headers=headers).status_code == 503
    monkeypatch.setattr(service.settings, "MONITORING_MODE", "mock")
    assert client.post(path + action, headers=headers).status_code == 409
    assert len(client.get(path + "/incidents", headers=headers).json()["data"]) == 1


def test_unverified_alert_scope_never_reads_prometheus(monkeypatch):
    project = Mock(monitoring_enabled=True)
    monkeypatch.setattr(service.settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(
        service,
        "verify_project_namespace",
        Mock(side_effect=HTTPException(409, "scope unavailable")),
    )
    live = Mock()
    monkeypatch.setattr(service, "_project_alerts", live)
    with pytest.raises(HTTPException) as error:
        service._active_alert(project, "a" * 64)
    assert error.value.status_code == 409
    live.assert_not_called()


def test_operator_alert_manifest_keeps_project_scope_and_is_not_live():
    directory = Path(__file__).resolve().parents[3] / "deploy/k8s/monitoring-config"
    manifest = yaml.safe_load((directory / "project-alerts.yaml").read_text())
    assert manifest["kind"] == "PrometheusRule"
    rules = manifest["spec"]["groups"][0]["rules"]
    assert len(rules) == 3
    for rule in rules:
        assert (
            'namespace=~"opsforge-tenant-[a-f0-9]{32}-(dev|staging|prod)"'
            in rule["expr"]
        )
        assert "max by (namespace," in rule["expr"]
        assert rule["for"] == "5m"
    kustomization = yaml.safe_load((directory / "kustomization.yaml").read_text())
    assert "project-alerts.yaml" not in kustomization["resources"]
