"""Chatbot phase-one authorization, isolation and fallback regressions."""

from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.chatbot import ChatTurn
from app.models.generated_file import GeneratedFile
from app.models.project import Environment, Project
from app.models.user import User
from app.schemas.chatbot import ModelAnswer
from app.services.chatbot import inference
from app.services.chatbot.context import _safe_file_content, redact


def token_for(client, email):
    client.post(
        "/api/auth/register",
        json={
            "name": "Chatbot Test",
            "email": email,
            "password": "password-123",
        },
    )
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == email))
        user.is_verified = True
        db.commit()
    response = client.post(
        "/api/auth/login", json={"email": email, "password": "password-123"}
    )
    assert response.status_code == 200
    return {"Authorization": "Bearer " + response.json()["data"]["access_token"]}


def make_project(client, headers, name="Chatbot Project"):
    result = client.post(
        "/api/projects",
        headers=headers,
        json={
            "name": name,
            "app_type": "backend",
            "deployment_type": "kubernetes",
            "environment": "dev",
        },
    )
    assert result.status_code == 201
    return result.json()["data"]["id"]


def make_file(
    project_id, path="Dockerfile", body="FROM python:3.13-slim\nEXPOSE 8000\n"
):
    with SessionLocal() as db:
        file = GeneratedFile(
            project_id=project_id,
            file_name=path,
            file_path=path,
            file_type="docker",
            content=body,
        )
        db.add(file)
        db.commit()
        return file.id


@pytest.fixture
def enabled(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_BASE_URL", "")
    monkeypatch.setattr(settings, "CHATBOT_MODEL_NAME", "")


def start(client, headers, **scope):
    response = client.post("/api/chatbot/conversations", headers=headers, json=scope)
    assert response.status_code == 201, response.text
    return response.json()["data"]


def ask(client, headers, conversation_id, message, key=None):
    return client.post(
        f"/api/chatbot/conversations/{conversation_id}/messages",
        headers=headers,
        json={
            "message": message,
            "client_message_id": str(key or uuid4()),
        },
    )


def test_disabled_feature_is_independent(client, monkeypatch, admin_token):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", False)
    headers = {"Authorization": f"Bearer {admin_token}"}
    response = client.get("/api/chatbot/capabilities", headers=headers)
    canonical = client.get("/api/opsmind/capabilities", headers=headers)
    assert canonical.status_code == response.status_code == 200
    assert canonical.json()["data"] == response.json()["data"]
    assert response.json()["data"]["enabled"] is False
    assert (
        client.post("/api/chatbot/conversations", headers=headers, json={}).status_code
        == 404
    )
    assert client.get("/api/projects", headers=headers).status_code == 200
    assert client.get("/api/chatbot/capabilities").status_code == 401


def test_scope_idempotency_history_and_delete(client, enabled, monkeypatch):
    owner = token_for(client, "chat-owner@example.com")
    other = token_for(client, "chat-other@example.com")
    project = make_project(client, owner)
    other_project = make_project(client, other)
    file_id = make_file(project)
    other_file = make_file(other_project)
    assert (
        client.post(
            "/api/chatbot/conversations", headers=other, json={"project_id": project}
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/chatbot/conversations",
            headers=owner,
            json={
                "project_id": project,
                "file_id": other_file,
            },
        ).status_code
        == 404
    )
    assert (
        client.post(
            "/api/chatbot/conversations", headers=owner, json={"file_id": file_id}
        ).status_code
        == 400
    )

    conversation = start(client, owner, project_id=project, file_id=file_id)
    key = conversation["id"]
    assert (
        client.get(
            f"/api/chatbot/conversations/{key}/messages", headers=other
        ).status_code
        == 404
    )
    assert ask(client, other, key, "Read file").status_code == 404

    calls = []

    def answer(question, context, history):
        calls.append((question, context, history))
        assert context[1]["content"].startswith("FROM python")
        return ModelAnswer(
            answer="The stored file exposes port 8000.", evidence_ids=["file"]
        )

    monkeypatch.setattr(inference, "get_answer", answer)
    message_key = uuid4()
    first = ask(client, owner, key, "Explain the file", message_key)
    assert first.status_code == 201, first.text
    first_data = first.json()["data"]
    assert first_data["status"] == "completed"
    assert first_data["response"]["evidence"][1]["sha256"]
    assert first_data["response"]["validation_status"] == "not_run"
    assert "content" not in first_data["response"]["evidence"][1]
    again = ask(client, owner, key, "Explain the file", message_key)
    assert again.status_code == 200 and again.json()["data"]["id"] == first_data["id"]
    assert len(calls) == 1
    assert ask(client, owner, key, "Different", message_key).status_code == 409
    second = ask(client, owner, key, "Any next steps?")
    assert second.status_code == 201
    assert calls[1][2][0]["question"] == "Explain the file"
    messages = client.get(
        f"/api/chatbot/conversations/{key}/messages", headers=owner
    ).json()["data"]
    assert len(messages) == 2
    assert (
        client.delete(f"/api/chatbot/conversations/{key}", headers=other).status_code
        == 404
    )
    assert (
        client.delete(f"/api/chatbot/conversations/{key}", headers=owner).status_code
        == 200
    )
    assert (
        client.get(f"/api/chatbot/conversations/{key}", headers=owner).status_code
        == 404
    )


def test_unconfigured_model_is_honest_and_secret_content_withheld(
    client, enabled, monkeypatch
):
    owner = token_for(client, "chat-safe@example.com")
    project = make_project(client, owner)
    file_id = make_file(
        project, "config.yaml", "kind: Secret\ndata:\n  value: c2FtcGxl\n"
    )
    conversation = start(client, owner, project_id=project, file_id=file_id)
    real = inference.get_answer
    observed = []

    def spy(question, context, history):
        observed.extend(context)
        assert "demo-private-value" not in question
        return real(question, context, history)

    monkeypatch.setattr(inference, "get_answer", spy)
    response = ask(
        client, owner, conversation["id"], "password=demo-private-value explain config"
    )
    assert response.status_code == 201, response.text
    result = response.json()["data"]
    assert result["status"] == "degraded"
    assert "demo-private-value" not in result["question"]
    assert "content" not in observed[1] and observed[1]["status"] == "sensitive_file"
    assert "unavailable" in result["response"]["answer"]
    assert result["response"]["validation_status"] == "not_run"


def test_project_environment_change_invalidates_conversation(client, enabled):
    owner = token_for(client, "chat-env@example.com")
    project = make_project(client, owner)
    conversation = start(client, owner, project_id=project)
    assert (
        client.patch(
            f"/api/projects/{project}", headers=owner, json={"environment": "staging"}
        ).status_code
        == 409
    )
    # Isolated projects cannot change environments through the public API.
    # Simulate out-of-band legacy/admin data drift to exercise OpsMind's
    # independent stale-scope guard without weakening project isolation.
    with SessionLocal() as db:
        db.get(Project, project).environment = Environment.staging
        db.commit()
    response = ask(client, owner, conversation["id"], "What changed?")
    assert response.status_code == 409
    assert response.json()["error_code"] == "CONFLICT"
    with SessionLocal() as db:
        assert (
            db.scalar(
                select(ChatTurn).where(ChatTurn.conversation_id == conversation["id"])
            )
            is None
        )


def test_file_context_safety_and_redaction():
    for path, content in [
        (".env.example", "PORT=8000"),
        ("test.json", '{"kind":"Secret","data":{"key":"opaque"}}'),
        ("ci.yml", "password: |\n  multiline sensitive value\n"),
        ("Dockerfile", "ENV TOKEN=opaque-demo-value"),
        ("script.sh", "curl -H 'Authorization: Bearer opaque-demo-value'"),
    ]:
        assert _safe_file_content(path, content)[0] is None, path
    assert "opaque-demo-value" not in redact("Authorization: Bearer opaque-demo-value")
    assert _safe_file_content("Dockerfile", "FROM python:3.13-slim")[0]
    assert _safe_file_content("Dockerfile", "a" * 12001)[1] == "file_too_large"


def test_model_adapter_contract_no_network(monkeypatch):
    import httpx
    import json

    monkeypatch.setattr(settings, "CHATBOT_MODEL_BASE_URL", "http://model.invalid/v1")
    monkeypatch.setattr(settings, "CHATBOT_MODEL_NAME", "test-model")
    response_content = {
        "answer": "Available project context.",
        "evidence_ids": ["project"],
    }
    requests = []
    original_client = httpx.Client

    def handler(request):
        requests.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(response_content)}}]},
        )

    monkeypatch.setattr(
        inference.httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handler), **kwargs
        ),
    )
    context = [{"id": "project", "source_type": "project", "status": "ok"}]
    answer = inference.get_answer("Explain it", context, [])
    assert answer.answer == "Available project context."
    assert requests[0]["model"] == "test-model"
    assert requests[0]["response_format"]["type"] == "json_schema"
    response_content["evidence_ids"] = ["invented"]
    assert inference.get_answer("Explain it", context, []) is None
    response_content["evidence_ids"] = ["project"]
    response_content["repair_suggestions"] = [
        {
            "title": "Review probe",
            "guidance": "Compare health endpoints",
            "evidence_ids": ["unavailable"],
        }
    ]
    assert inference.get_answer("Explain it", context, []) is None
    response_content["repair_suggestions"][0]["evidence_ids"] = ["project"]
    monkeypatch.setattr(settings, "CHATBOT_MODEL_JSON_MODE", False)
    answer = inference.get_answer("Explain it", context, [])
    assert answer.repair_suggestions[0].title == "Review probe"
    assert "response_format" not in requests[-1]
    response_content["action_executed"] = True
    assert inference.get_answer("Explain it", context, []) is None


def test_active_turn_rejects_duplicate_concurrent_work(client, enabled):
    from datetime import UTC, datetime, timedelta
    from app.models.chatbot import ChatConversation

    owner = token_for(client, "chat-lease@example.com")
    conversation = start(client, owner)
    with SessionLocal() as db:
        row = db.get(ChatConversation, conversation["id"])
        row.active_turn_id = str(uuid4())
        row.lease_until = datetime.now(UTC) + timedelta(minutes=1)
        db.commit()
    assert (
        ask(client, owner, conversation["id"], "Concurrent question").status_code == 409
    )
    with SessionLocal() as db:
        row = db.get(ChatConversation, conversation["id"])
        row.lease_until = datetime.now(UTC) - timedelta(seconds=5)
        db.commit()
    assert (
        ask(client, owner, conversation["id"], "Recovered after expiry").status_code
        == 201
    )
