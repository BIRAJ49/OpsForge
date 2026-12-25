from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.user import UserRole
from app.services import argocd_service
from app.services.audit_service import record_audit
from app.services.github_repo_analyzer_service import github_repo_parts
from app.services.namespace_service import (
    LEGACY_ISOLATION_REQUIRED,
    is_isolated_project,
)
from app.services.project_service import list_projects

router = APIRouter(tags=["gitops"])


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
def create_application(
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
    result = argocd_service.create_or_update_application(project, path=path)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Argo CD application registration",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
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
    result = await argocd_service.sync(project)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitOps sync",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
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
