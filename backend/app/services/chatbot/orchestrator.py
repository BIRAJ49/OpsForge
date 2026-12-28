"""Evidence-first chatbot orchestration. Model never invokes tools or writes."""

from app.schemas.chatbot import ContextRequest
from app.services.chatbot import inference
from app.services.chatbot.knowledge.retrieval import retrieve
from app.services.chatbot.context import collect_context
from app.services.chatbot.tools.runtime import (
    collect_runtime,
    collect_runtime_diagnosis,
)
from app.services.chatbot.tools.ci import collect_ci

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


def answer_question(
    question: str,
    project,
    file,
    history: list[dict],
    request: ContextRequest | None = None,
    records: list[tuple[dict, dict]] | None = None,
    ci_access=None,
) -> dict:
    request = request or ContextRequest()
    # Do not retrieve raw file content for operational evidence turns.
    evidence, context = collect_context(
        project, file if request.source == "configuration" else None
    )
    references, retrieved_context, knowledge_missing = retrieve(question)
    evidence.extend(references)
    context.extend(retrieved_context)
    extra = list(records or [])
    if request.source == "ci":
        extra.append(collect_ci(project, ci_access, request.record_id))
    if request.source in LIVE_SOURCES:
        extra.append(collect_runtime(project, request.source, request.lookback_minutes))
    if request.source == "diagnosis":
        extra.extend(collect_runtime_diagnosis(project, request.lookback_minutes))
    for metadata, details in extra:
        evidence.append(metadata)
        context.append(details)

    missing = [
        f"{metadata['name']}: {metadata.get('reason') or metadata['status']}"
        for metadata, _ in extra
        if metadata["status"] != "ok"
    ]
    missing.extend(knowledge_missing)
    result = inference.get_answer(question, context, history)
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
            f"Selected project: {evidence[0]['name']} ({evidence[0]['environment']})."
        )
    if file is not None and request.source == "configuration":
        file_evidence = next(item for item in evidence if item["id"] == "file")
        if file_evidence["status"] == "ok":
            observations.append(f"Stored file available: {file_evidence['path']}.")
        else:
            observations.append(
                "File content was withheld because it is sensitive, too large, or contains possible secrets."
            )
    observations.extend(_describe(details) for _, details in extra)
    if references:
        observations.append(
            "Matching approved reference documents are listed in the evidence; "
            "they are not proof of the reported incident or a verified repair."
        )
    observations.append(
        "The OpsMind model is unavailable or returned an invalid response. "
        "These are evidence summaries only; no fix, deployment or validation was executed."
    )
    return {
        "answer": "\n\n".join(observations),
        "evidence_ids": [
            item["id"] for item in evidence if item["status"] in {"ok", "partial"}
        ],
        "missing_evidence": ["A configured and responsive OpsMind model", *missing],
        "evidence": evidence,
        "status": "degraded",
        "model_version": None,
        "prompt_version": inference.PROMPT_VERSION,
        "validation_status": "not_run",
        "repair_suggestions": [],
    }
