"""Answers that are ready before the model is asked."""

from app.services.chatbot.common_questions import common_question_reply
from app.services.chatbot.small_talk import small_talk_reply


def _response(answer: str, evidence: list[dict]) -> dict:
    return {
        "answer": answer,
        "evidence_ids": [entry["id"] for entry in evidence],
        "missing_evidence": [],
        "repair_suggestions": [],
        "evidence": evidence,
        "status": "completed",
        "model_version": None,
        "prompt_version": None,
        "validation_status": "not_run",
    }


def quick_reply(question: str, history: list[dict], *, general: bool) -> dict | None:
    """A fixed reply or an approved guide, or nothing when the model has to answer.

    ``general`` says that the question is not about a file or about records of a project.
    """
    reply = small_talk_reply(question, history)
    if reply is not None:
        return _response(reply, [])
    guide = common_question_reply(question, history) if general else None
    return _response(*guide) if guide is not None else None
