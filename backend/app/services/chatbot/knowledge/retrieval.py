"""Optional, bounded local knowledge retrieval. Never sends private data to a service."""

import sqlite3

from app.core.config import settings
from app.services.chatbot.redaction import redact
from app.services.chatbot.knowledge.index import knowledge_evidence, search


def retrieve(question):
    if not settings.CHATBOT_KNOWLEDGE_ENABLED:
        return [], []
    try:
        if not settings.CHATBOT_KNOWLEDGE_INDEX_PATH:
            raise ValueError("No index configured")
        matches, version = search(
            settings.CHATBOT_KNOWLEDGE_INDEX_PATH,
            redact(question),
            settings.CHATBOT_KNOWLEDGE_TOP_K,
        )
        if matches:
            return knowledge_evidence(matches, version)
        reason = "No matching approved references in the index"
        status = "not_found"
    except (OSError, ValueError, TypeError, KeyError, IndexError, sqlite3.Error):
        reason = "Approved knowledge index is unavailable"
        status = "unavailable"
    metadata = {
        "id": "knowledge_status",
        "name": "Approved knowledge",
        "source_type": "knowledge",
        "origin": "approved_knowledge",
        "status": status,
        "reason": reason,
    }
    return [metadata], [metadata.copy()]
