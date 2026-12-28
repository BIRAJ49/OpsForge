"""Runtime access to the existing operator-approved immutable knowledge index."""

import sqlite3

from app.core.config import settings
from app.services.chatbot.knowledge.index import knowledge_evidence, search


def configured() -> bool:
    return bool(settings.CHATBOT_KNOWLEDGE_ENABLED and settings.CHATBOT_KNOWLEDGE_PATH)


def retrieve(question: str):
    if not settings.CHATBOT_KNOWLEDGE_ENABLED:
        return [], [], []
    if not configured():
        return [], [], ["An operator-configured approved OpsMind knowledge index"]
    try:
        matches, version = search(settings.CHATBOT_KNOWLEDGE_PATH, question, top_k=3)
        evidence, context = knowledge_evidence(matches, version)
    except (OSError, ValueError, sqlite3.Error):
        return [], [], ["A readable, integrity-checked OpsMind knowledge index"]
    return evidence, context, []
