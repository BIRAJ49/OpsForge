"""Feature-flagged runtime knowledge and reference-only conversation records."""

import json
import sqlite3
from contextlib import closing
from uuid import uuid4

import pytest

from app.core.config import settings
from app.schemas.chatbot import ModelAnswer
from app.services.chatbot import inference, orchestrator
from app.services.chatbot.knowledge.retrieval import retrieve
from app.services.chatbot.knowledge.pipeline import build_index
from app.tests.test_chatbot_knowledge import approval, candidate, document, write_rows


@pytest.fixture
def approved_index(tmp_path):
    doc = document()
    candidates = write_rows(tmp_path / "candidates.jsonl", [candidate(doc)])
    reviews = write_rows(tmp_path / "reviews.jsonl", [approval(doc)])
    index = tmp_path / "index.sqlite"
    report = build_index(candidates, reviews, index)
    return index, doc, report["index_version"]


def test_runtime_read_only_and_unavailable(approved_index, monkeypatch):
    path, doc, version = approved_index
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", False)
    assert retrieve("CrashLoopBackOff") == ([], [])
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", "")
    assert retrieve("CrashLoopBackOff")[0][0]["status"] == "unavailable"
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", str(path))
    refs, context = retrieve("CrashLoopBackOff")
    assert refs[0]["index_version"] == version and "content" not in refs[0]
    assert context[0]["content"] == doc.content
    assert retrieve("unmatchableword")[0][0]["status"] == "not_found"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE chunks SET content = 'tampered'")
    assert retrieve("CrashLoopBackOff")[0][0]["status"] == "unavailable"
    monkeypatch.setattr(
        settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", str(path) + ".missing"
    )
    assert retrieve("CrashLoopBackOff")[0][0]["status"] == "unavailable"


def test_retrieval_only_receives_redacted_question(monkeypatch):
    from app.services.chatbot.knowledge import retrieval

    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(
        settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", "/operator/index.sqlite"
    )
    calls = []

    def search(path, question, top_k):
        calls.append((path, question, top_k))
        return [], "test-version"

    monkeypatch.setattr(retrieval, "search", search)
    retrieve("CrashLoopBackOff authorization: Bearer sample-opaque-value")
    assert len(calls) == 1
    assert "sample-opaque-value" not in calls[0][1]
    assert "CrashLoopBackOff" in calls[0][1]


def test_chatbot_api_cites_knowledge_without_persisting_raw_text(
    client, admin_token, approved_index, monkeypatch
):
    path, doc, version = approved_index
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", str(path))

    def model(question, context, history):
        reference = next(item for item in context if item["source_type"] == "knowledge")
        assert reference["content"] == doc.content
        return ModelAnswer(
            answer="Check the prior termination reason.", evidence_ids=[reference["id"]]
        )

    monkeypatch.setattr(inference, "get_answer", model)
    headers = {"Authorization": f"Bearer {admin_token}"}
    caps = client.get("/api/chatbot/capabilities", headers=headers).json()["data"]
    assert caps["knowledge_enabled"] and caps["knowledge_index_configured"]
    assert str(path) not in json.dumps(caps)
    key = client.post("/api/chatbot/conversations", headers=headers, json={}).json()[
        "data"
    ]["id"]
    reply = client.post(
        f"/api/chatbot/conversations/{key}/messages",
        headers=headers,
        json={"message": "CrashLoopBackOff", "client_message_id": str(uuid4())},
    )
    assert reply.status_code == 201, reply.text
    response = reply.json()["data"]["response"]
    evidence = next(
        item for item in response["evidence"] if item["source_type"] == "knowledge"
    )
    assert (
        evidence["id"] in response["evidence_ids"]
        and evidence["index_version"] == version
    )
    assert "content" not in evidence and doc.content not in json.dumps(response)
    assert response["validation_status"] == "not_run"
    assert response["prompt_version"] == "chatbot-v3"
    persisted = client.get(
        f"/api/chatbot/conversations/{key}/messages", headers=headers
    ).json()
    assert evidence["id"] in json.dumps(persisted)
    assert doc.content not in json.dumps(persisted)


def test_degraded_answers_separate_approved_reference_and_missing_index(
    approved_index, monkeypatch
):
    path, doc, _ = approved_index
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", str(path))
    monkeypatch.setattr(inference, "get_answer", lambda *_: None)
    answer = orchestrator.answer_question("CrashLoopBackOff", None, None, [])
    assert answer["status"] == "degraded"
    assert "Approved reference:" in answer["answer"]
    assert "no fix, deployment or validation was executed" in answer["answer"]
    assert doc.content not in json.dumps(answer)
    missing = orchestrator.answer_question("unmatchableword", None, None, [])
    assert "No matching approved references" in missing["answer"]
    assert any(
        "No matching approved references" in item
        for item in missing["missing_evidence"]
    )
    assert "knowledge_status" not in missing["evidence_ids"]
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", "")
    unavailable = orchestrator.answer_question("CrashLoopBackOff", None, None, [])
    assert "Approved knowledge index is unavailable" in unavailable["answer"]


def test_model_completion_with_missing_knowledge_is_not_live_evidence(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_INDEX_PATH", "")

    def model(question, context, history):
        item = next(item for item in context if item["source_type"] == "knowledge")
        assert item["status"] == "unavailable"
        assert "content" not in item
        return ModelAnswer(answer="Need an approved runbook.", evidence_ids=[])

    monkeypatch.setattr(inference, "get_answer", model)
    answer = orchestrator.answer_question("Help", None, None, [])
    assert answer["status"] == "completed"
    assert not answer["evidence_ids"]
    assert any("index is unavailable" in item for item in answer["missing_evidence"])
