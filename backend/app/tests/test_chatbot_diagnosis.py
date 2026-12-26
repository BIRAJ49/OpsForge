"""Combined diagnosis uses only selected project evidence and retains metadata."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.incident import Incident
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.schemas.chatbot import ModelAnswer
from app.services.chatbot import inference
from app.services.chatbot.tools import runtime
from app.services import project_telemetry_history as history
from app.tests.test_chatbot_foundation import make_project, start, token_for
from app.tests.test_external_project_telemetry import (
    SNAPSHOT,
    bearer,
    ingest_path,
    issue,
)
from app.tests.test_external_project_logs import logs_path, submit_path, tail


@pytest.fixture
def scope(client, monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", False)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_BASE_URL", "")
    owner = token_for(client, "diagnosis-owner@example.com")
    project_id = make_project(client, owner)
    conversation = start(client, owner, project_id=project_id)
    return owner, project_id, conversation["id"]


def ask(client, owner, conversation_id, record_id=None, minutes=15):
    return client.post(
        f"/api/opsmind/conversations/{conversation_id}/messages",
        headers=owner,
        json={
            "message": "Diagnose the deployment",
            "client_message_id": str(uuid4()),
            "context": {
                "source": "diagnosis",
                "record_id": record_id,
                "lookback_minutes": minutes,
            },
        },
    )


def incident(project_id, title):
    with SessionLocal() as db:
        row = Incident(
            project_id=project_id,
            title=title,
            severity="medium",
            affected_service="External deployment",
            source="external_reporter",
        )
        db.add(row)
        db.commit()
        return row.id


def connect(client, owner, project_id):
    token = issue(client, project_id, owner)
    assert client.post(logs_path(project_id), headers=owner).status_code == 200
    assert (
        client.post(
            f"/api/monitoring/projects/{project_id}/external-history", headers=owner
        ).status_code
        == 200
    )
    assert (
        client.post(
            ingest_path(project_id),
            headers=bearer(token),
            json={**SNAPSHOT, "cpu_cores": 0, "memory_mib": None},
        ).status_code
        == 200
    )
    return token


def test_combined_context_is_bounded_redacted_and_not_persisted(
    client, scope, monkeypatch
):
    owner, project_id, conversation_id = scope
    token = connect(client, owner, project_id)
    selected = incident(project_id, "Readiness below target")
    incident(project_id, "Unselected incident")
    now = datetime.now(UTC)
    messages = ["Long diagnostic " + "x" * 500, "password=secret-log-value"]
    report = tail(*messages, timestamp=(now - timedelta(minutes=1)).isoformat())
    report["previous"] = True
    report["rows"] += [
        {
            "timestamp": (now - timedelta(seconds=90 + index)).isoformat(),
            "message": f"line {index}",
        }
        for index in range(25)
    ]
    report["rows"] += [
        {"timestamp": (now - timedelta(minutes=20)).isoformat(), "message": "too old"},
        {
            "timestamp": (now + timedelta(minutes=1)).isoformat(),
            "message": "future line",
        },
    ]
    assert (
        client.post(
            submit_path(project_id), headers=bearer(token), json=report
        ).status_code
        == 200
    )
    captured = {}

    def model(question, context, previous):
        captured.update({item["id"]: item for item in context})
        return ModelAnswer(
            answer="Check readiness probes and error logs.",
            evidence_ids=["external_metrics", "incidents", "external_logs"],
        )

    monkeypatch.setattr(inference, "get_answer", model)
    response = ask(client, owner, conversation_id, selected)
    assert response.status_code == 201, response.text
    result = response.json()["data"]["response"]
    assert result["status"] == "completed"
    assert captured["external_metrics"]["metrics"]["cpu_cores"] == 0
    assert captured["external_metrics"]["metrics"]["memory_mib"] is None
    assert captured["external_history"]["points"][0]["cpu_cores"] == 0
    assert captured["incidents"]["record_ids"] == [selected]
    assert captured["incidents"]["records"][0]["source"] == "external_reporter"
    logs = captured["external_logs"]
    assert logs["origin"] == "self_reported" and logs["environment"] == "unspecified"
    assert logs["status"] == "partial" and logs["previous"] is True
    assert len(logs["logs"]) == 20
    assert max(len(row["message"]) for row in logs["logs"]) <= 400
    assert "[REDACTED]" in str(logs)
    for value in (
        "secret-log-value",
        "too old",
        "future line",
        token,
        "Unselected incident",
    ):
        assert value not in str(captured)
    assert "Long diagnostic" not in str(result)
    assert "metrics" not in next(
        item for item in result["evidence"] if item["id"] == "external_metrics"
    )
    assert result["validation_status"] == "not_run"
    assert result["missing_evidence"]


def test_unavailable_stale_and_opted_out_evidence(client, scope, monkeypatch):
    owner, project_id, conversation_id = scope
    captured = {}

    def no_model(question, context, previous):
        captured.clear()
        captured.update({item["id"]: item for item in context})
        return None

    monkeypatch.setattr(inference, "get_answer", no_model)
    response = ask(client, owner, conversation_id)
    assert response.status_code == 201, response.text
    assert captured["external_metrics"]["reason"] == "not connected"
    token = connect(client, owner, project_id)
    # An empty but fresh log report is not proof of healthy service.
    assert (
        client.post(
            submit_path(project_id), headers=bearer(token), json=tail()
        ).status_code
        == 200
    )
    response = ask(client, owner, conversation_id)
    assert response.status_code == 201
    assert captured["external_logs"]["status"] == "not_found"
    assert (
        "Self-reported external metrics"
        in response.json()["data"]["response"]["answer"]
    )
    assert (
        "Self-reported metric history" in response.json()["data"]["response"]["answer"]
    )
    # Simulate a recent, non-truncated tail and an absent history window.
    with SessionLocal() as db:
        row = db.get(ProjectTelemetryConnection, project_id)
        row.logs_received_at = datetime.now(UTC) - timedelta(minutes=1)
        db.commit()
    assert (
        client.post(
            submit_path(project_id), headers=bearer(token), json=tail("Startup error")
        ).status_code
        == 200
    )
    response = ask(client, owner, conversation_id)
    assert response.status_code == 201
    assert (
        "Self-reported external logs" in response.json()["data"]["response"]["answer"]
    )
    assert captured["external_logs"]["status"] == "ok"
    now = datetime.now(UTC)
    with SessionLocal() as db:
        row = db.get(ProjectTelemetryConnection, project_id)
        point = row.snapshot[history.HISTORY_KEY][-1]
        row.snapshot = {
            **row.snapshot,
            history.HISTORY_KEY: [
                [int((now - timedelta(minutes=20)).timestamp()), *point[1:]],
                [int((now - timedelta(minutes=6)).timestamp()), *point[1:]],
            ],
        }
        row.received_at = row.logs_received_at = now - timedelta(minutes=6)
        db.commit()
    response = ask(client, owner, conversation_id)
    assert response.status_code == 201
    assert captured["external_metrics"]["reason"] == "stale"
    assert "metrics" not in captured["external_metrics"]
    assert captured["external_logs"]["reason"] == "stale"
    assert "logs" not in captured["external_logs"]
    assert captured["external_history"]["status"] == "partial"
    assert len(captured["external_history"]["points"]) == 1
    assert "stale" in captured["external_history"]["reason"]
    with SessionLocal() as db:
        row = db.get(ProjectTelemetryConnection, project_id)
        row.snapshot = {
            **row.snapshot,
            history.HISTORY_KEY: row.snapshot[history.HISTORY_KEY][:1],
        }
        db.commit()
    assert ask(client, owner, conversation_id).status_code == 201
    assert (
        captured["external_history"]["reason"]
        == "No retained samples in requested window"
    )
    assert client.delete(logs_path(project_id), headers=owner).status_code == 200
    assert (
        client.delete(
            f"/api/monitoring/projects/{project_id}/external-history", headers=owner
        ).status_code
        == 200
    )
    assert ask(client, owner, conversation_id).status_code == 201
    assert captured["external_logs"]["reason"] == "disabled"
    assert captured["external_history"]["reason"] == "disabled"
    with SessionLocal() as db:
        db.get(Project, project_id).monitoring_enabled = False
        db.commit()
    assert ask(client, owner, conversation_id).status_code == 201
    assert all(
        captured[source]["status"] == "unavailable"
        for source in ("external_metrics", "external_history", "external_logs")
    )


def test_diagnosis_rejects_foreign_incident_and_general_chat(
    client, scope, monkeypatch
):
    owner, _, conversation_id = scope
    other = token_for(client, "diagnosis-other@example.com")
    foreign_project = make_project(client, other, "Foreign app")
    foreign_incident = incident(foreign_project, "Foreign record")
    monkeypatch.setattr(
        inference, "get_answer", lambda *_: pytest.fail("Unexpected inference")
    )
    assert ask(client, owner, conversation_id, foreign_incident).status_code == 404
    assert ask(client, other, conversation_id).status_code == 404
    general = start(client, owner)
    assert ask(client, owner, general["id"]).status_code == 400


def test_managed_diagnosis_reuses_scope_and_budget(monkeypatch):
    project = SimpleNamespace(
        id=1, monitoring_enabled=True, environment=SimpleNamespace(value="prod")
    )
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", True)
    calls = []

    def read(*args):
        calls.append("read")
        return "app", "namespace", {}

    monkeypatch.setattr(runtime, "_read_application", read)
    monkeypatch.setattr(
        runtime, "_inventory", lambda *_: ([], [{"name": "verified"}], True)
    )

    def metrics(namespace, pods, minutes, deadline):
        calls.append(deadline)
        assert (
            namespace == "namespace"
            and pods == [{"name": "verified"}]
            and minutes == 30
        )
        return {"series": {"cpu_cores": []}}, False

    def logs(namespace, pods, minutes, deadline):
        calls.append(deadline)
        assert namespace == "namespace" and pods == [{"name": "verified"}]
        return {"logs": []}, False

    monkeypatch.setattr(runtime, "_metrics", metrics)
    monkeypatch.setattr(runtime, "_logs", logs)
    result = runtime.collect_runtime_diagnosis(project, 30)
    assert calls[0] == "read" and len(calls) == 3 and calls[1] < calls[2]
    assert [meta["status"] for meta, _ in result] == ["partial", "partial"]
    assert all(meta["origin"] == "live" for meta, _ in result)
    project.monitoring_enabled = False
    assert all(
        meta["status"] == "unavailable"
        for meta, _ in runtime.collect_runtime_diagnosis(project, 30)
    )


def test_managed_diagnosis_independent_errors_and_scope_failure(monkeypatch):
    project = SimpleNamespace(
        id=1, monitoring_enabled=True, environment=SimpleNamespace(value="prod")
    )
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", True)
    monkeypatch.setattr(
        runtime, "_read_application", lambda *_: ("app", "namespace", {})
    )
    monkeypatch.setattr(runtime, "_inventory", lambda *_: ([], [], False))

    def scope_failure(*args):
        raise runtime.ScopeUnavailable("No verified pods")

    def upstream_failure(*args):
        raise RuntimeError("private upstream")

    monkeypatch.setattr(runtime, "_metrics", scope_failure)
    monkeypatch.setattr(runtime, "_logs", upstream_failure)
    result = runtime.collect_runtime_diagnosis(project, 30)
    assert result[0][0]["reason"] == "No verified pods"
    assert result[1][0]["reason"] == "Live integration unavailable"
    assert "private upstream" not in str(result)
    monkeypatch.setattr(runtime, "_read_application", scope_failure)
    assert all(
        meta["reason"] == "No verified pods"
        for meta, _ in runtime.collect_runtime_diagnosis(project, 30)
    )
    monkeypatch.setattr(runtime, "_read_application", upstream_failure)
    assert all(
        meta["reason"] == "Live integration unavailable"
        for meta, _ in runtime.collect_runtime_diagnosis(project, 30)
    )
