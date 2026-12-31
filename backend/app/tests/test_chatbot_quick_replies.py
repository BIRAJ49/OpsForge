"""Answers that need no model: small talk and the guides for common questions."""

from collections import Counter
from uuid import uuid4

import pytest

from app.core.config import settings
from app.schemas.chatbot import ModelAnswer
from app.services.chatbot import common_questions, inference, small_talk
from app.services.chatbot.common_questions import FOLLOW_UP, find_guide
from app.services.chatbot.knowledge import guides, index
from app.services.chatbot.knowledge.index import find_document
from app.services.chatbot.redaction import redact
from app.services.chatbot.small_talk import OKAY, small_talk_reply
from app.services.chatbot.spelling import correct
from app.tests.test_chatbot_attachments import ask
from app.tests.test_chatbot_foundation import enabled, make_file, make_project
from app.tests.test_chatbot_foundation import start, token_for
from app.tests.test_chatbot_guides import reviewed_index

__all__ = ["enabled", "reviewed_index"]

RESTARTING = "my pod keeps restarting"
GREETINGS = small_talk.GROUPS[0].replies
FROM_MODEL = "This is from the model."


def said(*answers):
    return [{"question": "Before", "answer": answer} for answer in answers]


@pytest.fixture
def asked(monkeypatch):
    """What the model was asked, with the earlier turns it was given."""
    calls = []

    def answer(question, context, history):
        calls.append((question, [turn["question"] for turn in history]))
        return ModelAnswer(answer=FROM_MODEL)

    monkeypatch.setattr(inference, "get_answer", answer)
    return calls


@pytest.fixture
def with_guides(monkeypatch, reviewed_index):
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_PATH", str(reviewed_index))


@pytest.fixture
def chat(client, enabled):
    """Sends a message in one conversation and returns the saved response."""
    owner = token_for(client, f"quick-{uuid4()}@example.com")
    conversation = start(client, owner)["id"]

    def send(question, **options):
        result = ask(client, owner, conversation, question, **options)
        assert result.status_code == 201, result.text
        return result.json()["data"]["response"]

    return send


@pytest.mark.parametrize(
    ("message", "beginning"),
    [
        ("Hellooo!!", "Hi! What are you working on?"),
        ("hi there", "Hi! What are you working on?"),
        ("Hello, how are you today?", "All good here"),
        ("What’s up", "All good here"),
        ("ok thanks", "You're welcome!"),
        ("Thank you so much for your help!", "You're welcome!"),
        ("Who are you?", "I'm OpsMind"),
        ("hi, what can you do", "I can explain errors"),
        ("can you help me", "I can explain errors"),
        ("What is OpsForge?", "OpsForge writes the files"),
        ("are you a bot?", "I'm an AI assistant"),
        ("who made you", "I'm part of OpsForge."),
        ("can you tell me a joke", "I'm better with broken deployments"),
        ("bye", "Bye!"),
        ("No, that didn't work", "Sorry about that."),
        ("ok", OKAY),
        ("helllo", "Hi! What are you working on?"),
        ("hw r u", "All good here"),
        ("thnaks for yuor help", "You're welcome!"),
        ("wat can u do", "I can explain errors"),
        ("plz help me", "I can explain errors"),
        ("what is ops forge", "OpsForge writes the files"),
        ("taht didnt wrok", "Sorry about that."),
    ],
)
def test_small_talk_has_a_reply(message, beginning):
    assert small_talk_reply(message, []).startswith(beginning)


@pytest.mark.parametrize(
    "message",
    [
        "hello, my pod keeps restarting",
        "thanks, now how do I deploy it to production?",
        "ok do that",
        "help me with this Dockerfile",
        "yes",
        "no",
        "maybe",
        "repeat that",
        "👍",
        "hello " * 40,
    ],
)
def test_everything_else_is_not_small_talk(message):
    assert small_talk_reply(message, []) is None


def test_ok_after_a_question_of_the_model_is_an_answer():
    assert small_talk_reply("ok", said("Do you want the commands?")) is None
    assert small_talk_reply("ok", said("Read the log.")) == OKAY
    assert small_talk_reply("thanks", said("Do you want the commands?")) is not None


def test_yes_and_no_after_a_fixed_reply_are_clear():
    before = said("Happy to help. Is there anything else?")
    assert small_talk_reply("yes", before) == "Go ahead. What is it?"
    assert small_talk_reply("no", before) == OKAY
    assert small_talk_reply("ok", before) == OKAY
    assert small_talk_reply("yes", said("Read the log.")) is None


def test_fixed_replies_are_stored_as_they_are_and_each_phrase_has_one():
    assert [redact(reply) for reply in small_talk.FIXED_REPLIES] == list(
        small_talk.FIXED_REPLIES
    )
    assert redact(FOLLOW_UP) == FOLLOW_UP
    phrases = Counter(phrase for group in small_talk.GROUPS for phrase in group.phrases)
    assert [phrase for phrase, count in phrases.items() if count > 1] == []


def test_hello_gets_other_answers_and_never_reaches_the_model(chat, asked):
    answers = [chat("hello") for _ in range(5)]
    first, second, third = GREETINGS
    assert [answer["answer"] for answer in answers] == [
        first,
        second,
        third,
        second,
        third,
    ]
    assert answers[0]["status"] == "completed"
    assert answers[0]["evidence"] == []
    assert answers[0]["missing_evidence"] == []
    assert asked == []


def test_the_model_does_not_see_small_talk(chat, asked):
    chat("hello")
    chat("Compare two ways to store sessions")
    assert chat("thanks")["answer"] == "You're welcome!"
    assert chat("And which one is faster?")["answer"] == FROM_MODEL
    assert asked == [
        ("Compare two ways to store sessions", []),
        ("And which one is faster?", ["Compare two ways to store sessions"]),
    ]


@pytest.mark.parametrize(
    ("question", "guide"),
    [
        ("Why does my pod keep restarting?", "crash-loop"),
        ("Hello, my backend pod keeps crashing", "crash-loop"),
        ("what does CrashLoopBackOff mean", "crash-loop"),
        ("image pull error", "image-pull"),
        ("ImagePullBackOff on my backend", "image-pull"),
        ("my pod is stuck in pending", "pending-pod"),
        ("container was OOMKilled", "out-of-memory"),
        ("readiness probe failed: connection refused", "probe-failed"),
        ("permission denied when writing a file", "permission-denied"),
        ("CreateContainerConfigError", "missing-settings"),
        ("my app can't connect to the postgres database", "database-connection"),
        ("502 Bad Gateway", "ingress-errors"),
        ("I'm getting a 503 error", "ingress-errors"),
        ("hpa shows <unknown>", "autoscaler-unknown"),
        ("GitHub Actions cannot push the image to ghcr", "ci-publish"),
        ("docker build error", "docker-build"),
        ("application is degraded but synced", "gitops-degraded"),
        ("Argo CD says OutOfSync", "gitops-drift"),
        ("argo is out of sync", "gitops-drift"),
        ("how do I create a project", "opsforge-create"),
        ("how do I push my files to GitHub?", "opsforge-push"),
        ("how do I deploy my project", "opsforge-deploy"),
        ("how do I restart my pod?", "opsforge-rollback"),
        ("how to rollback to the previous version", "opsforge-rollback"),
        ("where can I see the logs of my project", "opsforge-monitoring"),
        ("my pod keeps restaring", "crash-loop"),
        ("my contianer keeps crahsing", "crash-loop"),
        ("imagepulbackoff", "image-pull"),
        ("databse conection eror", "database-connection"),
        ("why my docker biuld faild", "docker-build"),
        ("how to psuh my fiels to git hub", "opsforge-push"),
        ("how do i depoly my porject", "opsforge-deploy"),
    ],
)
def test_common_question_finds_its_guide(question, guide):
    assert find_guide(question) == guide


@pytest.mark.parametrize(
    "question",
    [
        "why does my pod restart after I changed the port",
        "my pod is not pending",
        "it keeps restarting",
        "how do I create a pod",
        "how do I push an image to docker hub",
        "how do I delete a project",
        "what is docker",
        "what is a readiness probe",
        "permission denied",
        "What should I check before deploying?",
        "my pod is restricted",
        "how do I change replies",
        "why is my app starting",
        "how can my pod be restarted",
        "restaurant app",
        "",
        "my pod keeps restarting " * 6,
    ],
)
def test_unclear_question_has_no_guide(question):
    assert find_guide(question) is None


def test_only_unknown_words_are_corrected():
    known = frozenset({"build", "help", "logs", "restarting", "github", "back", "roll"})
    assert correct(["restaring", "hlep", "ehlp"], known) == [
        "restarting",
        "help",
        "help",
    ]
    assert correct(["git", "hub", "roll", "back"], known) == ["github", "roll", "back"]
    other = ["starting", "builds", "helm", "logo", "pod", "log2s"]
    assert correct(other, known) == other


def test_listed_questions_belong_to_one_existing_guide():
    names = {guide.document_id for guide in guides.read_guides()}
    assert set(common_questions.PHRASES) <= names
    owners = {}
    for guide, phrases in common_questions.PHRASES.items():
        for phrase in phrases.split("|"):
            question = phrase.replace("{it}", "my pod")
            owners.setdefault(question, set()).add(find_guide(question) == guide)
    assert [question for question, right in owners.items() if right != {True}] == []


def test_guide_is_shown_then_more_is_asked_for_then_the_model_answers(
    chat, asked, with_guides
):
    guide = next(
        item for item in guides.read_guides() if item.document_id == "crash-loop"
    )
    first = chat(RESTARTING)
    assert first["answer"] == f"**{guide.title}**\n\n{guide.content}"
    assert [source["name"] for source in first["evidence"]] == [guide.title]
    assert first["evidence_ids"] == [first["evidence"][0]["id"]]
    assert guide.content not in str(first["evidence"])

    assert chat("Why does my pod keep restarting?")["answer"] == FOLLOW_UP
    assert asked == []
    assert chat(RESTARTING)["answer"] == FROM_MODEL


def test_without_the_guides_the_model_answers(chat, asked, monkeypatch, tmp_path):
    assert chat(RESTARTING)["answer"] == FROM_MODEL
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_KNOWLEDGE_PATH", str(tmp_path / "none"))
    assert chat(RESTARTING)["answer"] == FROM_MODEL
    assert len(asked) == 2


def test_guide_that_was_not_approved_is_not_shown(
    chat, asked, with_guides, monkeypatch
):
    monkeypatch.setattr(common_questions, "find_guide", lambda _: "not-approved")
    assert chat(RESTARTING)["answer"] == FROM_MODEL


def test_a_file_with_the_message_is_read(chat, asked, with_guides):
    file = {"name": "app.log", "content": "Error: port is taken\n"}
    assert chat("hello", **file)["answer"] == FROM_MODEL
    # The next question is probably about the file, a thank you is not.
    assert chat(RESTARTING)["answer"] == FROM_MODEL
    assert chat("thanks")["answer"] == "You're welcome!"


def test_records_and_files_of_a_project_go_to_the_model(
    client, enabled, asked, with_guides
):
    owner = token_for(client, "quick-project@example.com")
    project = make_project(client, owner)
    general = start(client, owner, project_id=project)["id"]
    about_file = start(client, owner, project_id=project, file_id=make_file(project))[
        "id"
    ]

    def answer(conversation, question, source=None):
        result = ask(client, owner, conversation, question, source=source)
        return result.json()["data"]["response"]["answer"]

    assert answer(general, RESTARTING, "incidents") == FROM_MODEL
    assert answer(general, "hello", "incidents") == GREETINGS[0]
    assert answer(general, RESTARTING).startswith("**Pod restarts")
    assert answer(about_file, RESTARTING) == FROM_MODEL


def test_only_a_document_in_one_piece_is_shown(reviewed_index, monkeypatch, tmp_path):
    matches, version = find_document(reviewed_index, "crash-loop")
    assert [match["document_id"] for match in matches] == ["crash-loop"]
    assert find_document(reviewed_index, "unknown") == ([], version)

    monkeypatch.setenv("OPSMIND_KNOWLEDGE_OUTPUT_ROOT", str(tmp_path.resolve()))
    monkeypatch.setattr("builtins.input", lambda _: "y")
    monkeypatch.setattr(index, "CHUNK_CHARS", 300)
    guides.review("test-reviewer")
    assert find_document(tmp_path / guides.INDEX, "crash-loop")[0] == []
