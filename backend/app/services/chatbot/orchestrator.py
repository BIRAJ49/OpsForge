"""Evidence-first chatbot orchestration. Model never invokes tools or writes."""

from app.core.logging import log_failure
from app.schemas.chatbot import ContextRequest, ModelAnswer
from app.services.chatbot import inference
from app.services.chatbot.attachments import collect_attachment
from app.services.chatbot.knowledge.retrieval import retrieve
from app.services.chatbot.context import collect_context, redact
from app.services.chatbot.small_talk import without_small_talk
from app.services.chatbot.tools.runtime import (
    collect_runtime,
    collect_runtime_diagnosis,
)
from app.services.chatbot.tools.ci import collect_ci

WITHHELD = {
    "sensitive_file": "it may hold passwords or keys",
    "empty_file": "it is empty",
}
NO_ANSWER = {
    "text": "The model is unavailable or did not return a usable answer.",
    "missing": "A configured and responsive OpsMind model",
}
TOO_LONG = {
    "text": "This question is too long for the model. Ask it in fewer words, or attach"
    " long text as a file.",
    "missing": "A shorter question",
}
LIVE_SOURCES = {"gitops", "kubernetes", "monitoring", "logs"}


def _describe(entry):
    state = entry["status"]
    name = entry.get("name", entry["source_type"])
    if state not in {"ok", "partial"}:
        return f"{name}: {entry.get('reason') or state}."
    if entry["source_type"] in {"deployments", "incidents", "security"}:
        return f"{name}: {entry.get('record_count', 0)} matching stored records (not a live health check)."
    if entry["source_type"] == "ci":
        return f"{len(entry['runs'])} verified GitHub workflow runs and {len(entry['failed_steps'])} failed-step records; full logs were not fetched."
    if entry["source_type"] == "gitops":
        return f"Argo CD snapshot: sync {entry['sync']}, health {entry['health']}."
    if entry["source_type"] == "kubernetes":
        return f"Kubernetes: {len(entry['workloads'])} verified tracked deployments and {len(entry['pods'])} verified pods in a bounded snapshot."
    if entry["source_type"] == "monitoring":
        return (
            "Scoped Prometheus samples available for: "
            + ", ".join(entry["series"])
            + "."
        )
    if entry["source_type"] == "external_metrics":
        metrics = entry["metrics"]
        return (
            f"Self-reported external metrics: {metrics['ready_pods']}/{metrics['pod_count']} "
            f"ready pods; cumulative container restarts: {metrics['container_restarts']}."
        )
    if entry["source_type"] == "external_history":
        return f"Self-reported metric history: {len(entry['points'])} retained readings; no interpolated samples."
    if entry["source_type"] == "external_logs":
        return f"Self-reported external logs: {len(entry['logs'])} bounded lines; no root cause established."
    if entry["source_type"] == "logs":
        return f"{len(entry['logs'])} matching scoped Loki log lines in the bounded window; no root cause was established."
    return f"{name}: {state}."


def _describe_attachment(entry):
    if entry["status"] in WITHHELD:
        return (
            f"Attached file: {entry['name']}, not read because "
            f"{WITHHELD[entry['status']]}."
        )
    return (
        f"Attached file: {entry['name']}, {entry['lines_read']} of "
        f"{entry['line_count']} lines read."
    )


def _from_cluster(project, request: ContextRequest, here: bool) -> list:
    minutes = request.lookback_minutes
    if request.source in LIVE_SOURCES:
        return [collect_runtime(project, request.source, minutes, here)]
    # Otherwise the reports from the cluster of its owner are all there is.
    if request.source == "diagnosis" and here:
        return collect_runtime_diagnosis(project, minutes)
    return []


def _ask_model(
    question: str, context: list, history: list[dict]
) -> tuple[ModelAnswer | None, dict]:
    """The answer of the model, and what to say when there is none."""
    try:
        return inference.get_answer(
            question, context, without_small_talk(history)
        ), NO_ANSWER
    except inference.QuestionTooLong as exc:
        log_failure("opsmind_question_length", exc)
        return None, TOO_LONG


def answer_question(
    question: str,
    project,
    file,
    history: list[dict],
    request: ContextRequest | None = None,
    records: list[tuple[dict, dict]] | None = None,
    ci_access=None,
    attachment: dict | None = None,
    here: bool = True,
) -> dict:
    """`here` says whether the project can run in the cluster of this server."""
    request = request or ContextRequest()
    # Do not retrieve raw file content for operational evidence turns.
    evidence, context = collect_context(
        project, file if request.source == "configuration" else None
    )
    attached = collect_attachment(attachment, question)
    # In front: when space is short, the file that the question is about stays.
    evidence = [
        entry for entry, _ in attached if entry["status"] not in WITHHELD
    ] + evidence
    context = [details for _, details in attached] + context
    references, retrieved_context, knowledge_missing = retrieve(question)
    evidence.extend(references)
    context.extend(retrieved_context)
    extra = list(records or [])
    if request.source == "ci":
        extra.append(collect_ci(project, ci_access, request.record_id))
    extra.extend(_from_cluster(project, request, here))
    for metadata, details in extra:
        evidence.append(metadata)
        context.append(details)

    missing = [
        f"{metadata['name']}: {metadata.get('reason') or metadata['status']}"
        for metadata, _ in extra
        if metadata["status"] != "ok"
    ]
    missing.extend(
        f"{entry['name']}, because {WITHHELD[entry['status']]}"
        for entry, _ in attached
        if entry["status"] in WITHHELD
    )
    missing.extend(knowledge_missing)
    result, problem = _ask_model(question, context, history)
    if result is not None:
        return {
            **result.model_dump(),
            "evidence": evidence,
            "missing_evidence": list(dict.fromkeys(result.missing_evidence + missing)),
            "status": "completed",
            "model_version": inference.settings.CHATBOT_MODEL_NAME,
            "prompt_version": inference.PROMPT_VERSION,
            "validation_status": "not_run",
        }

    observations = []
    if project is not None:
        observations.append(
            f"Selected project: {redact(project.name)[:120]} ({project.environment.value})."
        )
    if file is not None and request.source == "configuration":
        file_evidence = next(item for item in evidence if item["id"] == "file")
        if file_evidence["status"] == "ok":
            observations.append(f"Stored file available: {file_evidence['path']}.")
        else:
            observations.append(
                "File content was withheld because it is sensitive, too large, or contains possible secrets."
            )
    observations.extend(_describe_attachment(entry) for entry, _ in attached)
    observations.extend(_describe(details) for _, details in extra)
    observations.append(
        f"{problem['text']} "
        "This is only what OpsForge found; nothing was run or changed."
    )
    return {
        "answer": "\n\n".join(observations),
        "evidence_ids": [
            item["id"] for item in evidence if item["status"] in {"ok", "partial"}
        ],
        "missing_evidence": [problem["missing"], *missing],
        "evidence": evidence,
        "status": "degraded",
        "model_version": None,
        "prompt_version": inference.PROMPT_VERSION,
        "validation_status": "not_run",
        "repair_suggestions": [],
    }
