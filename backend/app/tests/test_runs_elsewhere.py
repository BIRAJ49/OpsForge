"""The cluster of this server is only asked about projects that it runs."""

from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.gitops_operation import GitOpsOperation
from app.services import argocd_service, project_workload_service
from app.services.chatbot import orchestrator
from app.services.chatbot.tools import runtime
from app.tests.test_chatbot_foundation import make_project, start, token_for


@pytest.fixture
def owner(client, monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_BASE_URL", "")
    return token_for(client, "elsewhere@example.com")


@pytest.fixture
def project_id(client, owner):
    return make_project(client, owner)


@pytest.fixture
def cluster(monkeypatch):
    """What would be asked. None of it answers."""
    asked = {
        "status": AsyncMock(return_value={"registered": False}),
        "namespace": Mock(side_effect=argocd_service.HTTPException(503, "private")),
        "application": Mock(side_effect=runtime.ScopeUnavailable("Not found")),
    }
    monkeypatch.setattr(argocd_service, "status", asked["status"])
    monkeypatch.setattr(
        project_workload_service, "verify_project_namespace", asked["namespace"]
    )
    monkeypatch.setattr(runtime, "_read_application", asked["application"])
    return asked


def register(project_id):
    with SessionLocal() as db:
        db.add(
            GitOpsOperation(project_id=project_id, kind="registration", status="synced")
        )
        db.commit()


def modes(client, owner, project_id):
    path = f"/api/monitoring/projects/{project_id}"
    answers = [client.get(path + part, headers=owner) for part in ("", "/workloads")]
    return [answer.json()["data"]["mode"] for answer in answers]


def ask(client, owner, project_id, source):
    """What OpsMind looked at, and what it could not look at."""
    conversation = start(client, owner, project_id=project_id)
    answer = client.post(
        f"/api/opsmind/conversations/{conversation['id']}/messages",
        headers=owner,
        json={
            "message": "Why does my checkout fail with code 7741?",
            "client_message_id": str(uuid4()),
            "context": {"source": source},
        },
    )
    response = answer.json()["data"]["response"]
    names = [entry["source_type"] for entry in response["evidence"]]
    return names, " ".join(response["missing_evidence"])


def test_monitoring_says_at_once_that_a_project_is_not_here(
    client, owner, project_id, cluster
):
    assert modes(client, owner, project_id) == ["not_connected", "not_connected"]
    cluster["status"].assert_not_called()
    cluster["namespace"].assert_not_called()


def test_monitoring_asks_about_a_project_from_before(
    client, owner, project_id, cluster
):
    register(project_id)
    assert modes(client, owner, project_id) == ["not_connected", "unavailable"]
    cluster["status"].assert_called_once()
    cluster["namespace"].assert_called_once()


@pytest.mark.parametrize("source", sorted(orchestrator.LIVE_SOURCES))
def test_opsmind_says_why_there_is_no_live_data(
    client, owner, project_id, cluster, source
):
    names, missing = ask(client, owner, project_id, source)
    assert source in names
    assert runtime.RUNS_ELSEWHERE in missing
    cluster["application"].assert_not_called()


def test_a_diagnosis_only_uses_the_reports_of_the_owner(
    client, owner, project_id, cluster
):
    names, missing = ask(client, owner, project_id, "diagnosis")
    assert "external_metrics" in names
    assert not {"monitoring", "logs"} & set(names)
    assert runtime.RUNS_ELSEWHERE not in missing
    cluster["application"].assert_not_called()


def test_a_diagnosis_asks_about_a_project_from_before(
    client, owner, project_id, cluster
):
    register(project_id)
    names, _ = ask(client, owner, project_id, "diagnosis")
    assert {"monitoring", "logs"} <= set(names)
    cluster["application"].assert_called_once()


@pytest.mark.parametrize("registered", [True, False])
def test_opsmind_offers_live_data_only_where_there_can_be_some(
    client, owner, project_id, registered
):
    if registered:
        register(project_id)
    answer = client.get("/api/opsmind/capabilities", headers=owner)
    assert answer.json()["data"]["live_telemetry"] is registered
