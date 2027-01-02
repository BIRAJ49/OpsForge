from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import get_current_user, namespaces_for_user, project_for_user
from app.core.response import success_response
from app.models.project import Project
from app.schemas.project_logs import PodLogQuery
from app.schemas.request_input import ResourceName, SearchText
from app.services import logs_service, project_pod_logs_service
from app.services.namespace_service import verify_project_namespace

router = APIRouter(prefix="/logs", tags=["logs"])
NAMESPACE_FORBIDDEN = "Namespace is not available for this user"
SCOPE_RESPONSES = {
    403: {"description": NAMESPACE_FORBIDDEN},
    409: {"description": "Project namespace could not be verified"},
}


def _visible_namespace(
    project_id: int | None, namespace: str | None, db: Session, current_user
) -> str | None:
    if project_id:
        project = project_for_user(project_id, db, current_user)
        release_connection(db)
        return verify_project_namespace(project)
    allowed = namespaces_for_user(db, current_user)
    if allowed is None:
        release_connection(db)
        return namespace
    if namespace:
        if namespace not in allowed:
            raise HTTPException(status_code=403, detail=NAMESPACE_FORBIDDEN)
    else:
        namespace = min(allowed) if allowed else None
    if namespace is None:
        return "__no_project_namespace__"
    project = (
        db.query(Project)
        .filter(Project.owner_id == current_user.id, Project.namespace == namespace)
        .one_or_none()
    )
    if project is None:
        raise HTTPException(403, NAMESPACE_FORBIDDEN)
    release_connection(db)
    return verify_project_namespace(project)


@router.get("", responses=SCOPE_RESPONSES)
def logs(
    project_id: int | None = None,
    service: ResourceName | None = None,
    severity: ResourceName | None = None,
    start_time: ResourceName | None = None,
    end_time: ResourceName | None = None,
    search: SearchText | None = None,
    namespace: ResourceName | None = None,
    limit: int = 500,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    visible_namespace = _visible_namespace(project_id, namespace, db, current_user)
    if visible_namespace == "__no_project_namespace__":
        return success_response(
            "No isolated project namespace",
            {"mode": "not_connected", "rows": [], "error": None},
        )
    return success_response(
        "Logs loaded",
        logs_service.logs(
            service=service,
            severity=severity,
            search=search,
            namespace=visible_namespace,
            limit=limit,
        ),
    )


@router.get("/services", responses=SCOPE_RESPONSES)
def services(
    namespace: ResourceName | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    visible_namespace = _visible_namespace(None, namespace, db, current_user)
    return success_response(
        "Log services loaded",
        []
        if visible_namespace == "__no_project_namespace__"
        else logs_service.services(namespace=visible_namespace),
    )


@router.get("/search", responses=SCOPE_RESPONSES)
def search(
    q: SearchText,
    service: ResourceName | None = None,
    severity: ResourceName | None = None,
    namespace: ResourceName | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    visible_namespace = _visible_namespace(None, namespace, db, current_user)
    return success_response(
        "Log search complete",
        {"mode": "not_connected", "rows": [], "error": None}
        if visible_namespace == "__no_project_namespace__"
        else logs_service.logs(
            service=service,
            severity=severity,
            search=q,
            namespace=visible_namespace,
        ),
    )


POD_LOG_RESPONSES = {
    401: {"description": "Authentication required"},
    403: {"description": "Access denied"},
    404: {"description": "Project, pod or container not found"},
    422: {"description": "Invalid log selection"},
}


@router.get("/projects/{project_id}/targets", responses=POD_LOG_RESPONSES)
def project_log_targets(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    release_connection(db)
    response = success_response(
        "Project log targets loaded", project_pod_logs_service.targets(project)
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("/projects/{project_id}/pod", responses=POD_LOG_RESPONSES)
def project_pod_logs(
    project_id: int,
    query: Annotated[PodLogQuery, Query()],
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    release_connection(db)
    response = success_response(
        "Project pod log tail loaded", project_pod_logs_service.pod_logs(project, query)
    )
    response.headers["Cache-Control"] = "no-store"
    return response
