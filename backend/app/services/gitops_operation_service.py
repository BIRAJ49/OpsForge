"""Record GitOps requests before they leave OpsForge, and what came back."""

from collections.abc import Awaitable

from fastapi import Request
from sqlalchemy.orm import Session

from app.core.database import release_connection
from app.core.permissions import request_meta
from app.models.audit_log import AuditLog
from app.models.gitops_operation import GitOpsOperation
from app.models.project import Project
from app.models.user import User
from app.services.audit_service import record_audit


def start_operation(
    db: Session, project: Project, user: User, request: Request, kind: str, **details
) -> tuple[GitOpsOperation, AuditLog]:
    ip, ua = request_meta(request)
    audit = record_audit(
        db,
        user_id=user.id,
        action=f"GitOps {kind}",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status="requested",
    )
    operation = GitOpsOperation(
        project_id=project.id, kind=kind, status="requested", **details
    )
    db.add(operation)
    release_connection(db)
    return operation, audit


async def finish_operation(
    db: Session, operation: GitOpsOperation, audit: AuditLog, outcome: Awaitable[dict]
) -> dict:
    """Await the upstream answer and record it, also when the request fails."""
    status = "not_confirmed"
    try:
        result = await outcome
        status = result["status"]
        operation.commit_sha = result.get("commit")
        operation.pull_request_url = result.get("pull_request_url")
        return result
    except Exception as error:
        if getattr(error, "status_code", 500) < 500:
            status = "rejected"
        raise
    finally:
        operation.status = audit.status = status
        db.commit()
