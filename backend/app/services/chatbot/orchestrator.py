"""Phase-one conversational orchestration with evidence-first, read-only answers."""

from app.services.chatbot import inference
from app.services.chatbot.context import collect_context


def answer_question(question: str, project, file, history: list[dict]) -> dict:
    evidence, context = collect_context(project, file)
    result = inference.get_answer(question, context, history)
    if result is not None:
        return {
            **result.model_dump(),
            "evidence": evidence,
            "status": "completed",
            "model_version": inference.settings.CHATBOT_MODEL_NAME,
            "prompt_version": inference.PROMPT_VERSION,
            "validation_status": "not_run",
        }

    observations = []
    if project is not None:
        observations.append(
            f"Selected project: {evidence[0]['name']} ({evidence[0]['environment']})."
        )
    if file is not None:
        file_evidence = evidence[-1]
        if file_evidence["status"] == "ok":
            observations.append(f"Stored file available: {file_evidence['path']}.")
        else:
            observations.append(
                "File content was withheld because it is sensitive, too large, or contains possible secrets."
            )
    observations.append(
        "The OpsMind model is unavailable or returned an invalid response. "
        "I cannot diagnose or propose a verified fix from this result. No live deployment, monitoring, or validation was run."
    )
    return {
        "answer": "\n\n".join(observations),
        "evidence_ids": [item["id"] for item in evidence if item["status"] == "ok"],
        "missing_evidence": ["A configured and responsive OpsMind model"],
        "evidence": evidence,
        "status": "degraded",
        "model_version": None,
        "prompt_version": inference.PROMPT_VERSION,
        "validation_status": "not_run",
    }
