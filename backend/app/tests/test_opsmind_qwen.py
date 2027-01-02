"""Contract tests for the deployed private CPU-model adapter."""

import json

import httpx

import pytest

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
    with pytest.raises(inference.QuestionTooLong):
        inference.get_answer("x" * 1025, [], [])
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


@pytest.fixture
def model(monkeypatch):
    """A stand-in for the model server: set `reply`, then read `requests`."""
    configure_pilot(monkeypatch)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_AUTH_REQUIRED", False)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_INPUT_BYTES", 6000)

    class Model:
        reply = {"answer": "Hello."}
        requests = []

    def handle(request):
        Model.requests.append(json.loads(request.content))
        content = json.dumps(Model.reply)
        return httpx.Response(
            200, json={"choices": [{"message": {"content": content}}]}
        )

    original_client = httpx.Client
    monkeypatch.setattr(
        inference.httpx,
        "Client",
        lambda **kwargs: original_client(
            transport=httpx.MockTransport(handle), **kwargs
        ),
    )
    return Model


def answer_schema(request):
    return request["response_format"]["json_schema"]["schema"]


def test_general_question_allows_nothing_but_an_answer(model):
    assert inference.get_answer("hello", [], []).answer == "Hello."
    schema = answer_schema(model.requests[0])
    assert list(schema["properties"]) == ["answer"]
    assert schema["additionalProperties"] is False


def test_only_usable_evidence_can_be_cited(model):
    model.reply = {"answer": "Pin the tag.", "evidence_ids": ["file"]}
    context = [
        {"id": "project", "source_type": "project", "status": "ok"},
        {"id": "file", "source_type": "generated_file", "status": "partial"},
        {"id": "logs", "source_type": "logs", "status": "unavailable"},
    ]
    assert inference.get_answer("Review it", context, []).evidence_ids == ["file"]
    schema = answer_schema(model.requests[0])
    assert schema["properties"]["evidence_ids"]["items"]["enum"] == ["project", "file"]
    assert schema["required"] == ["answer", "evidence_ids"]


def test_instructions_contain_no_sample_values(model):
    # The model used to copy "..." from a sample reply into its answers.
    context = [{"id": "project", "source_type": "project", "status": "ok"}]
    inference.get_answer("Review it", context, [])
    inference.get_answer("hello", [], [])
    for request in model.requests[-2:]:
        assert "..." not in request["messages"][0]["content"]


@pytest.mark.parametrize(
    ("start", "end", "expected"),
    [
        ("Check the logs. Then ", "", "Check the logs."),
        ("Check the logs. Then ", ".", "Check the logs."),
        ("Check the logs. Then ", ", ", "Check the logs."),
        ("Do this:\n1. Look\n2. ", "", "Do this:\n1. Look"),
        ("1. ", "", "1. " + "a" * 509 + "…"),
    ],
)
def test_answer_that_fills_its_space_ends_cleanly(model, start, end, expected):
    model.reply = {"answer": start + "a" * (512 - len(start + end)) + end}
    assert inference.get_answer("Explain", [], []).answer == expected


def test_cut_guidance_ends_cleanly(model):
    start = "Pin the tag. Then "
    suggestion = {
        "title": "Fixed image",
        "guidance": start + "a" * (256 - len(start)),
        "evidence_ids": ["project"],
    }
    model.reply = {
        "answer": "One change is needed.",
        "evidence_ids": ["project"],
        "repair_suggestions": [suggestion],
    }
    context = [{"id": "project", "source_type": "project", "status": "ok"}]
    answer = inference.get_answer("Review it", context, [])
    assert answer.repair_suggestions[0].guidance == "Pin the tag."


def test_complete_answers_stay_as_they_are(model):
    for answer in ["Short, without a period", "a" * 508 + "."]:
        model.reply = {"answer": answer}
        assert inference.get_answer("Explain", [], []).answer == answer


def test_rejected_answer_is_logged_without_its_content(model, caplog):
    model.reply = {"answer": "Zebra reply", "evidence_ids": ["invented"]}
    with caplog.at_level("WARNING", logger="opsforge.errors"):
        assert inference.get_answer("Zebra question", [], []) is None
    assert "opsmind_model_answer" in caplog.text
    assert "error=ValueError" in caplog.text
    assert "Zebra" not in caplog.text


def test_oversized_reply_is_rejected(model, monkeypatch):
    monkeypatch.setattr(inference, "MAX_RESPONSE_BYTES", 10)
    assert inference.get_answer("hello", [], []) is None
