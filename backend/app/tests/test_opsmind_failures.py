"""What people read, and what the operator can see, when OpsMind has no answer."""

import pytest
from prometheus_client import REGISTRY

from app.api.routes import chatbot
from app.core.config import settings
from app.schemas.chatbot import ModelAnswer
from app.services.chatbot import inference
from app.tests.test_chatbot_foundation import ask, start, token_for

QUESTION = "Why does my Dockerfile not build?"


@pytest.fixture
def send(client, monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    owner = token_for(client, "asker@example.com")
    conversation = start(client, owner)["id"]
    return lambda question: ask(client, owner, conversation, question)


@pytest.fixture
def counted():
    """How many answers of one kind were counted since the test began."""

    def total(result):
        name, labels = "opsforge_opsmind_answers_total", {"result": result}
        return REGISTRY.get_sample_value(name, labels) or 0

    kinds = ("completed", "degraded", "failed", "ready")
    before = {kind: total(kind) for kind in kinds}
    return lambda: {
        kind: total(kind) - before[kind] for kind in kinds if total(kind) > before[kind]
    }


def test_a_question_that_is_too_long_says_so(send, counted, monkeypatch, caplog):
    monkeypatch.setattr(inference, "model_configured", lambda: True)
    monkeypatch.setattr(settings, "CHATBOT_MODEL_INPUT_BYTES", 3000)
    # Each of these letters takes three bytes.
    response = send("क" * 1500).json()["data"]["response"]
    assert "This question is too long for the model." in response["answer"]
    assert "The model is unavailable" not in response["answer"]
    assert response["missing_evidence"][0] == "A shorter question"
    assert "QuestionTooLong" in caplog.text
    assert counted() == {"degraded": 1}


def test_the_log_names_the_reason_of_a_failure(send, counted, monkeypatch, caplog):
    def fail(*_args):
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(chatbot, "answer_question", fail)
    response = send(QUESTION)
    assert response.status_code == 503
    assert "RuntimeError" in caplog.text
    assert "private diagnostic" not in caplog.text + response.text
    assert counted() == {"failed": 1}


def test_answers_of_the_model_and_ready_ones_are_counted_apart(
    send, counted, monkeypatch
):
    answer = ModelAnswer(answer="Look at the last line of the build.")
    monkeypatch.setattr(inference, "get_answer", lambda *_args: answer)
    send(QUESTION)
    send("hello")
    assert counted() == {"completed": 1, "ready": 1}
