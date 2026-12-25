from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.user import UserRole
from app.models.gitops_operation import GitOpsOperation
from app.services import argocd_service, gitops_lifecycle_service
from app.services.integration_service import get_user_secret
from app.services.audit_service import record_audit
from app.services.github_repo_analyzer_service import github_repo_parts
from app.services.namespace_service import (
    LEGACY_ISOLATION_REQUIRED,
    is_isolated_project,
)
from app.services.project_service import list_projects

router = APIRouter(tags=["gitops"])


def _start_operation(db, project, user, request, kind, **details):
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
    db.commit()
    return operation, audit


def _finish_operation(db, operation, audit, result=None, error=None):
    if result is not None:
        status = result["status"]
    elif error is not None and error.status_code < 500:
        status = "rejected"
    else:
        status = "not_confirmed"
    operation.status = audit.status = status
    if result is not None and operation.kind == "rollback proposal":
        operation.commit_sha = result.get("commit")
        operation.pull_request_url = result.get("pull_request_url")
    db.commit()


@router.get("/projects/{project_id}/gitops/operations")
def operations(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    rows = db.scalars(
        select(GitOpsOperation)
        .where(GitOpsOperation.project_id == project.id)
        .order_by(GitOpsOperation.id.desc())
        .limit(100)
    )
    return success_response(
        "GitOps action history loaded",
        [
            {
                field: getattr(row, field)
                for field in (
                    "id",
                    "kind",
                    "status",
                    "revision",
                    "base_revision",
                    "path",
                    "commit_sha",
                    "pull_request_url",
                    "created_at",
                )
            }
            for row in rows
        ],
    )


@router.get("/gitops/applications")
async def applications(
    db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    result = await argocd_service.list_applications()
    if current_user.role != UserRole.ADMIN:
        projects = {
            str(project.id): project for project in list_projects(db, current_user)
        }
        result = {
            **result,
            "items": [
                app
                for app in result.get("items", [])
                if app.get("project_id") in projects
                and argocd_service.application_belongs_to_project(
                    app, projects[app["project_id"]]
                )
            ],
        }
    return success_response("Argo CD applications loaded", result)


@router.post(
    "/projects/{project_id}/gitops/application",
    responses={
        409: {"description": "Project deployment scope or application conflict"}
    },
)
async def create_application(
    project_id: int,
    request: Request,
    path: str = Query(default="k8s", pattern="^(k8s|helm)$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not is_isolated_project(project):
        raise HTTPException(409, LEGACY_ISOLATION_REQUIRED)
    if not project.github_repo_url:
        raise HTTPException(
            409, "Link a GitHub repository before registering an application"
        )
    github_repo_parts(project.github_repo_url)
    evidence = await gitops_lifecycle_service.registration_preflight(
        project, path, get_user_secret(db, "github", current_user)
    )
    operation, audit = _start_operation(
        db,
        project,
        current_user,
        request,
        "registration",
        revision=evidence.get("revision"),
        path=path,
    )
    db.refresh(project)
    try:
        result = await run_in_threadpool(
            argocd_service.create_or_update_application, project, path=path
        )
    except HTTPException as error:
        _finish_operation(db, operation, audit, error=error)
        raise
    result["repository_evidence"] = evidence
    _finish_operation(db, operation, audit, result=result)
    return success_response("Argo CD application registration requested", result)


@router.get("/projects/{project_id}/gitops/status")
async def status(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "GitOps status loaded", await argocd_service.status(project)
    )


@router.post(
    "/projects/{project_id}/gitops/sync",
    responses={
        409: {"description": "Project deployment scope or application conflict"}
    },
)
async def sync(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not is_isolated_project(project) and current_user.role != UserRole.ADMIN:
        raise HTTPException(409, LEGACY_ISOLATION_REQUIRED)
    operation, audit = _start_operation(db, project, current_user, request, "sync")
    try:
        result = await argocd_service.sync(project)
    except HTTPException as error:
        _finish_operation(db, operation, audit, error=error)
        raise
    _finish_operation(db, operation, audit, result=result)
    return success_response("GitOps sync requested", result)


@router.post(
    "/projects/{project_id}/gitops/refresh",
    responses={
        409: {"description": "Project deployment scope or application conflict"}
    },
)
def refresh(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not is_isolated_project(project) and current_user.role != UserRole.ADMIN:
        raise HTTPException(409, LEGACY_ISOLATION_REQUIRED)
    result = argocd_service.refresh(project)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitOps refresh",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
    return success_response("GitOps refresh requested", result)


@router.get("/projects/{project_id}/gitops/history")
async def history(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "GitOps history loaded", await argocd_service.history(project)
    )


class RollbackRequest(BaseModel):
    revision: str = Field(pattern=r"^[a-f0-9]{40}$")
    expected_head: str = Field(pattern=r"^[a-f0-9]{40}$")
    expected_path: str = Field(pattern=r"^(k8s|helm)$")
    expected_repo: str = Field(min_length=1, max_length=500)
    expected_branch: str = Field(min_length=1, max_length=255)
    confirmed: bool = False


@router.get(
    "/projects/{project_id}/gitops/rollback-preview",
    responses={409: {"description": "Rollback prerequisites not satisfied"}},
)
async def rollback_preview(
    project_id: int,
    revision: str = Query(pattern=r"^[a-f0-9]{40}$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    result = await gitops_lifecycle_service.rollback(
        project, revision, get_user_secret(db, "github", current_user)
    )
    return success_response("Rollback preview loaded", result)


@router.post(
    "/projects/{project_id}/gitops/rollback",
    responses={
        400: {"description": "Explicit confirmation required"},
        409: {"description": "GitOps prerequisites not satisfied"},
    },
)
async def rollback(
    project_id: int,
    payload: RollbackRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not payload.confirmed:
        raise HTTPException(400, "Review and confirm the rollback proposal")
    operation, audit = _start_operation(
        db,
        project,
        current_user,
        request,
        "rollback proposal",
        revision=payload.revision,
        base_revision=payload.expected_head,
        path=payload.expected_path,
    )
    try:
        result = await gitops_lifecycle_service.rollback(
            project,
            payload.revision,
            get_user_secret(db, "github", current_user),
            expected_head=payload.expected_head,
            expected_path=payload.expected_path,
            expected_repo=payload.expected_repo,
            expected_branch=payload.expected_branch,
        )
    except HTTPException as error:
        _finish_operation(db, operation, audit, error=error)
        raise
    _finish_operation(db, operation, audit, result=result)
    return success_response(
        "Rollback pull request created; review and merge in GitHub", result
    )


@router.post(
    "/projects/{project_id}/gitops/retry",
    responses={
        400: {"description": "Explicit confirmation required"},
        409: {"description": "GitOps prerequisites not satisfied"},
    },
)
async def retry(
    project_id: int,
    request: Request,
    confirmed: bool = Query(default=False),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if not confirmed:
        raise HTTPException(400, "Confirm retry of the latest desired Git state")
    operation, audit = _start_operation(db, project, current_user, request, "retry")
    try:
        result = await argocd_service.retry(project)
    except HTTPException as error:
        _finish_operation(db, operation, audit, error=error)
        raise
    _finish_operation(db, operation, audit, result=result)
    return success_response("GitOps retry requested", result)
