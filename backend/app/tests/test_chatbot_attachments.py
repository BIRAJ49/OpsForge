"""Files that come with a question: what is read, what is stored and what stays out."""

import json
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.chatbot import ChatTurn
from app.schemas.chatbot import MAX_ATTACHMENT_CHARS, MessageAttachment, ModelAnswer
from app.services.chatbot import attachments, inference
from app.services.chatbot.redaction import REDACTED, redact_log_messages
from app.tests.test_chatbot_foundation import enabled, start, token_for

__all__ = ["enabled"]

WHY = "Why does it keep restarting?"
DEPLOYMENT = "kind: Deployment\nspec:\n  replicas: 2\n"
KEY = ("PRIVATE", "KEY")


def read(name, content, question=WHY):
    """The entry for the page and the one for the model."""
    stored = attachments.prepare(
        MessageAttachment(name=name, content=content), question
    )
    return attachments.collect_attachment(stored, question)[0]


def ask(client, headers, conversation, question=WHY, key=None, source=None, **file):
    body = {"client_message_id": str(key or uuid4()), "message": question}
    if file:
        body["attachment"] = file
    if source:
        body["context"] = {"source": source}
    return client.post(
        f"/api/chatbot/conversations/{conversation}/messages",
        headers=headers,
        json=body,
    )


@pytest.fixture
def seen(monkeypatch):
    """What the model gets for each question."""
    contexts = []

    def answer(question, context, history):
        contexts.append(context)
        return ModelAnswer(answer="It is all there.", evidence_ids=["attachment"])

    monkeypatch.setattr(inference, "get_answer", answer)
    return contexts


@pytest.fixture
def small_model(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_MODEL_INPUT_BYTES", 6_000)


def test_short_file_is_read_as_it_is(small_model):
    metadata, details = read("k8s/base\\deployment.yaml", DEPLOYMENT)
    assert metadata == {
        "id": "attachment",
        "source_type": "attachment",
        "name": "deployment.yaml",
        "status": "ok",
        "line_count": 3,
        "lines_read": 3,
    }
    assert details == {**metadata, "content": DEPLOYMENT.rstrip()}


def test_long_name_keeps_its_ending():
    metadata, _ = read(f"{'x' * 200}.log", "ready")
    assert len(metadata["name"]) == 120
    assert metadata["name"].endswith("x.log")


def test_long_log_is_cut_down_to_its_errors_and_its_end(small_model):
    healthy = "".join(
        f"\x1b[32m07:{i // 60:02}:{i % 60:02} GET /health id={i}\x1b[0m\r\n"
        for i in range(1500)
    )
    failed = "".join(
        f"08:00:0{i} connection {i} to db:5432 refused\n" for i in range(9)
    )
    metadata, details = read(
        "api.log", f"{healthy}{failed}{healthy}shutting down with code 137\n"
    )
    assert metadata["status"] == "partial"
    assert metadata["line_count"] == 3010
    assert metadata["lines_read"] < 30
    lines = details["content"].splitlines()
    assert lines[0].endswith("lines left out]")
    # One error of its kind is enough, and the last of them tells the most.
    assert "08:00:08 connection 8 to db:5432 refused" in lines
    assert "08:00:01 connection 1 to db:5432 refused" not in lines
    assert lines[-1] == "shutting down with code 137"
    assert len(lines) > 20
    assert "left out" not in "".join(lines[-20:])
    assert "\x1b" not in details["content"]


def test_long_configuration_starts_at_its_top_and_has_what_was_asked_about(
    small_model,
):
    filler = "".join(f"  setting{i}: value{i}\n" for i in range(4000))
    content = f"apiVersion: v1\n{filler}livenessProbe: /ready\n{filler}"
    metadata, details = read("values.yaml", content, "What does livenessProbe do?")
    assert metadata["status"] == "partial"
    assert details["content"].startswith("apiVersion: v1\n  setting0: value0\n")
    assert "livenessProbe: /ready" in details["content"]
    assert details["content"].endswith("lines left out]")


@pytest.mark.parametrize("question", [WHY, "é" * 1000])
def test_a_file_never_takes_all_the_space_of_the_model(small_model, question):
    content = "\n".join(f'level=error id={i} text="é\\"{i}"' for i in range(5000))
    _, details = read("api.log", content, question)
    sent = inference._bounded_context(question, [details], [])
    assert sent["evidence"] == [details]
    assert not sent["context_omitted"]


def test_very_long_line_is_cut_and_says_so(small_model):
    metadata, details = read("one.log", "x" * MAX_ATTACHMENT_CHARS)
    assert metadata["status"] == "partial"
    assert details["content"].endswith(attachments.CUT)
    assert len(details["content"]) < 700


def test_secrets_are_removed_and_the_rest_of_their_lines_stays():
    password = "-".join(["not", "a", "real", "one"])
    _, details = read(
        "app.log",
        f"connecting to postgres://shop:{password}@db:5432/shop\n"
        f"retry with password={password} in 5 seconds\n"
        f"Authorization: Token {password}\n"
        "gave up\n",
    )
    assert password not in str(details)
    assert details["content"].endswith("gave up")
    assert "in 5 seconds" in details["content"]
    assert REDACTED in details["note"]


@pytest.mark.parametrize("beginning", [True, False])
def test_every_line_of_a_private_key_is_removed(beginning):
    label = " ".join(KEY)
    body = ["MIIEvQIBADANBg" + "Qx" * 20, "c2hvcnQ="]
    first = [f"-----BEGIN {label}-----"] if beginning else []
    lines = ["starting up", *first, *body, f"-----END {label}-----", "ready"]
    _, details = read("app.log", "\n".join(lines))
    hidden = [REDACTED] * (len(lines) - 2)
    assert details["content"].splitlines() == ["starting up", *hidden, "ready"]
    assert redact_log_messages(lines) == ["starting up", *hidden, "ready"]


@pytest.mark.parametrize(
    ("name", "content", "status"),
    [
        (".env", "DEBUG=1", "sensitive_file"),
        ("server.pem", "anything", "sensitive_file"),
        ("all.yaml", f"{DEPLOYMENT}---\nkind: Secret\ndata: {{}}\n", "sensitive_file"),
        ("empty.log", " \n\x00\n", "empty_file"),
    ],
)
def test_unreadable_files_are_neither_stored_nor_sent(name, content, status):
    stored = attachments.prepare(MessageAttachment(name=name, content=content), WHY)
    assert stored["status"] == status
    assert stored["lines"] == []
    entry = {
        "id": "attachment",
        "source_type": "attachment",
        "name": name,
        "status": status,
    }
    assert attachments.collect_attachment(stored, WHY) == [(entry, entry)]


def test_file_is_answered_shown_and_kept_for_the_next_questions(client, enabled, seen):
    owner = token_for(client, "attach-owner@example.com")
    conversation = start(client, owner)["id"]
    key = uuid4()
    file = {"name": "deployment.yaml", "content": DEPLOYMENT}
    first = ask(client, owner, conversation, key=key, **file)
    assert first.status_code == 201, first.text
    turn = first.json()["data"]
    assert turn["attachment"] == {
        "name": "deployment.yaml",
        "status": "ok",
        "line_count": 3,
    }
    assert turn["response"]["evidence"][0]["name"] == "deployment.yaml"
    assert "replicas" not in str(turn["response"])
    assert seen[0][0]["content"] == DEPLOYMENT.rstrip()

    # The same message again is not answered twice, with another file it is refused.
    again = ask(client, owner, conversation, key=key, **file)
    assert again.json()["data"]["id"] == turn["id"]
    changed = {**file, "content": DEPLOYMENT.replace("2", "3")}
    assert ask(client, owner, conversation, key=key, **changed).status_code == 409
    assert ask(client, owner, conversation, key=key).status_code == 409
    assert len(seen) == 1

    follow_up = ask(client, owner, conversation, "And how many replicas?")
    assert follow_up.json()["data"]["attachment"] is None
    assert seen[1][0]["content"] == DEPLOYMENT.rstrip()
    for question in ("Two", "Three", "Four"):
        ask(client, owner, conversation, question)
    assert [bool(context) for context in seen[2:]] == [True, True, False]


def test_looking_at_something_else_leaves_the_file_out(client, enabled, seen):
    owner = token_for(client, "attach-source@example.com")
    project = client.post(
        "/api/projects",
        headers=owner,
        json={
            "name": "Attachments",
            "app_type": "backend",
            "deployment_type": "kubernetes",
            "environment": "dev",
        },
    ).json()["data"]["id"]
    conversation = start(client, owner, project_id=project)["id"]
    ask(client, owner, conversation, name="a.yaml", content=DEPLOYMENT)
    ask(client, owner, conversation, "Any incidents?", source="incidents")
    ids = [[entry["id"] for entry in context] for context in seen]
    assert "attachment" in ids[0]
    assert "attachment" not in ids[1]


def test_without_a_model_the_answer_says_what_was_read(client, enabled):
    owner = token_for(client, "attach-degraded@example.com")
    conversation = start(client, owner)["id"]
    read_file = ask(client, owner, conversation, name="a.yaml", content=DEPLOYMENT)
    response = read_file.json()["data"]["response"]
    assert "Attached file: a.yaml, 3 of 3 lines read." in response["answer"]
    withheld = ask(client, owner, conversation, name=".env", content="DEBUG=1")
    turn = withheld.json()["data"]
    assert turn["attachment"]["status"] == "sensitive_file"
    reason = "because it may hold passwords or keys"
    assert f"Attached file: .env, not read {reason}." in turn["response"]["answer"]
    assert f".env, {reason}" in turn["response"]["missing_evidence"]
    assert turn["response"]["evidence"] == []


def test_stored_part_is_limited_and_goes_with_the_conversation(client, enabled, seen):
    owner = token_for(client, "attach-stored@example.com")
    conversation = start(client, owner)["id"]
    content = "\n".join(f"error {'word ' * (i % 90)}" for i in range(800))
    created = ask(client, owner, conversation, name="a.log", content=content)
    assert created.status_code == 201, created.text
    with SessionLocal() as db:
        turn = db.get(ChatTurn, created.json()["data"]["id"])
        size = sum(len(text) for _, text in turn.attachment["lines"])
        assert 0 < size <= attachments.STORED_BYTES
    client.delete(f"/api/chatbot/conversations/{conversation}", headers=owner)
    with SessionLocal() as db:
        turns = select(ChatTurn).where(ChatTurn.conversation_id == conversation)
        assert db.scalar(turns) is None


@pytest.mark.parametrize(
    "file",
    [
        {"name": "a.log", "content": "x" * (MAX_ATTACHMENT_CHARS + 1)},
        {"name": "", "content": "x"},
        {"name": "a.log"},
        {"name": "a.log", "content": "x", "path": "/etc/passwd"},
    ],
)
def test_wrong_attachments_are_refused(client, enabled, file):
    owner = token_for(client, "attach-wrong@example.com")
    conversation = start(client, owner)["id"]
    assert ask(client, owner, conversation, **file).status_code == 422


def test_half_a_character_is_refused(client, enabled):
    owner = token_for(client, "attach-half@example.com")
    conversation = start(client, owner)["id"]
    body = {
        "client_message_id": str(uuid4()),
        "message": WHY,
        "attachment": {"name": "a.log", "content": "\ud800"},
    }
    response = client.post(
        f"/api/chatbot/conversations/{conversation}/messages",
        headers={**owner, "Content-Type": "application/json"},
        content=json.dumps(body),
    )
    assert response.status_code == 422
