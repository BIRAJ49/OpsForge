"""Bounded project/file context with explicit authorization and redaction.

Only selected, stored generated artifacts are supported in phase one. No live
integrations, arbitrary file paths, repository network requests or file writes.
"""

import hashlib
import re
from pathlib import PurePosixPath

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.permissions import project_for_user
from app.models.chatbot import ChatConversation
from app.models.generated_file import GeneratedFile
from app.services.chatbot.redaction import _SECRET_STRUCTURE, redact as redact
from app.services.secret_scanner_service import scan_text_for_secrets

MAX_FILE_CHARS = 12_000
MAX_FILE_BYTES = 48_000


def resolve_scope(db: Session, user, project_id: int | None, file_id: int | None):
    if file_id is not None and project_id is None:
        raise HTTPException(400, "Select a project before selecting a file")
    project = project_for_user(project_id, db, user) if project_id is not None else None
    file = db.get(GeneratedFile, file_id) if file_id is not None else None
    if file_id is not None and (file is None or file.project_id != project_id):
        raise HTTPException(404, "File not found")
    return project, file


def conversation_scope(db: Session, user, conversation: ChatConversation):
    project, file = resolve_scope(
        db, user, conversation.project_id, conversation.file_id
    )
    if project is not None and project.environment.value != conversation.environment:
        raise HTTPException(
            409, "Project environment changed; start a new conversation"
        )
    return project, file


def _safe_file_content(path: str, content: str) -> tuple[str | None, str]:
    name = PurePosixPath(path).name.lower()
    if len(content) > MAX_FILE_CHARS or len(content.encode("utf-8")) > MAX_FILE_BYTES:
        return None, "file_too_large"
    if (
        name.startswith(".env")
        or any(
            part in name
            for part in ("secret", "credential", "kubeconfig", "id_rsa", "dockerconfig")
        )
        or name.endswith((".pem", ".key", ".p12", ".pfx"))
        or _SECRET_STRUCTURE.search(content)
        or re.search(r'(?i)["\']kind["\']\s*:\s*["\']Secret["\']', content)
    ):
        return None, "sensitive_file"
    masked, warnings = scan_text_for_secrets(content, path)
    # Withhold whole artifacts flagged by a scanner, rather than risk leaking
    # multi-line credentials or issuing misleading advice from masked values.
    if warnings or redact(content) != content:
        return None, "possible_secret"
    return masked, "ok"


def collect_context(project, file) -> tuple[list[dict], list[dict]]:
    """Return public evidence metadata plus ephemeral model inputs."""
    evidence: list[dict] = []
    context: list[dict] = []
    if project is not None:
        public = {
            "id": "project",
            "source_type": "project",
            "resource_id": project.id,
            "name": redact(project.name)[:120],
            "environment": project.environment.value,
            "status": "ok",
            "observed_at": project.updated_at.isoformat(),
        }
        evidence.append(public)
        context.append(
            {
                **public,
                "stack": redact(project.stack)[:255],
                "app_type": project.app_type.value,
                "deployment_type": project.deployment_type.value,
            }
        )
    if file is not None:
        content, reason = _safe_file_content(file.file_path, file.content)
        public = {
            "id": "file",
            "source_type": "generated_file",
            "resource_id": file.id,
            "path": redact(file.file_path)[:500],
            "status": reason,
            "observed_at": file.updated_at.isoformat(),
        }
        if content is not None:
            public["sha256"] = hashlib.sha256(file.content.encode("utf-8")).hexdigest()
        evidence.append(public)
        context.append(
            {**public, **({"content": content} if content is not None else {})}
        )
    return evidence, context
