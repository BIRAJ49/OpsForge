"""Contract tests for the deployed private CPU-model adapter."""

import json

import httpx

from app.core.config import settings
from app.services.chatbot import inference


def configure_pilot(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_MODEL_BASE_URL", "http://model.invalid/v1")
    monkeypatch.setattr(settings, "CHATBOT_MODEL_NAME", "opsforge-sft")
    monkeypatch.setattr(settings, "CHATBOT_MODEL_AUTH_REQUIRED", True)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_INPUT_BYTES", 1024)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_MAX_TOKENS", 256)


def test_missing_required_authentication_disables_model(monkeypatch):
    configure_pilot(monkeypatch)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_API_KEY", " \n")
    assert not inference.model_configured()
    assert inference.get_answer("Diagnose this", [], []) is None


def test_qwen_auth_budget_and_citations(monkeypatch):
    configure_pilot(monkeypatch)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_API_KEY", "test-key\n")
    requests = []
    citation = ["deployment"]
    original_client = httpx.Client

    def handle(request):
        payload = json.loads(request.content)
        requests.append(payload)
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.path == "/v1/chat/completions"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "answer": "Check the rollout.",
                                    "evidence_ids": citation,
                                }
                            )
                        }
                    }
                ]
            },
        )

    monkeypatch.setattr(
        inference.httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )
    operational = {
        "id": "deployment",
        "source_type": "kubernetes",
        "status": "ok",
        "origin": "live",
    }
    long_reference = {
        "id": "omitted",
        "source_type": "knowledge",
        "status": "ok",
        "content": "a" * 1200,
    }
    history = [{"question": "a" * 1000, "answer": "b" * 1000}]
    answer = inference.get_answer("Diagnose", [long_reference, operational], history)
    assert answer is not None
    payload = requests[0]
    assert payload["model"] == "opsforge-sft"
    assert payload["max_tokens"] == 256
    user_content = payload["messages"][1]["content"]
    assert len(user_content.encode()) <= 1024
    provided = json.loads(user_content)
    assert provided["evidence"] == [operational]
    assert provided["historical_turns"] == []
    assert provided["context_omitted"] is True
    assert provided["capabilities"]["live_telemetry"] is True
    assert "omitted" in answer.missing_evidence[-1]
    citation[:] = ["omitted"]
    assert (
        inference.get_answer("Diagnose", [long_reference, operational], history) is None
    )
    assert inference.get_answer("x" * 1025, [], []) is None
    assert len(requests) == 2


def test_context_keeps_recent_history_in_original_order(monkeypatch):
    configure_pilot(monkeypatch)
    turns = [
        {"question": "First", "answer": "One"},
        {"question": "Second", "answer": "Two"},
    ]
    data = inference._bounded_context("Continue", [], turns)
    assert data["historical_turns"] == turns
    assert not data["context_omitted"]
