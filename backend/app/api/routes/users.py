from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db, release_connection
from app.core.permissions import get_current_user, rate_limit, request_meta
from app.core.response import success_response
from app.models.download import Download
from app.models.project import Project
from app.schemas.user import AccountDeletion, PasswordChange, UserOut
from app.services import account_service
from app.services.argocd_service import deployable_ids
from app.services.audit_service import record_audit
from app.services.github_grant import end_github_token
from app.services.integration_service import get_user_secret
from app.services.project_service import analyzed_project_ids

router = APIRouter(prefix="/users", tags=["users"])
ERRORS = {
    400: {"description": "Wrong password, or not possible for this account"},
    429: {"description": "Rate limit exceeded"},
}


@router.get("/me")
def me(current_user=Depends(get_current_user)):
    return success_response(
        "User profile loaded", UserOut.model_validate(current_user).model_dump()
    )


@router.post(
    "/me/password",
    responses=ERRORS,
    dependencies=[Depends(rate_limit("change-password", 10, 900))],
)
def change_password(
    payload: PasswordChange,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    tokens = account_service.change_password(
        db,
        current_user,
        payload.current_password,
        payload.new_password,
        background.add_task,
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Password change",
        resource_type="user",
        resource_id=current_user.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Password changed",
        {**tokens, "user": UserOut.model_validate(current_user).model_dump()},
    )


@router.post(
    "/me/delete",
    responses={**ERRORS, 409: {"description": "An application is still registered"}},
    dependencies=[Depends(rate_limit("delete-account", 10, 900))],
)
def delete_account(
    payload: AccountDeletion,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    user_id = current_user.id
    github_token = get_user_secret(db, "github", current_user)
    account_service.delete_account(db, current_user, payload.password)
    record_audit(
        db,
        user_id=None,
        action="Account deletion",
        resource_type="user",
        resource_id=user_id,
    )
    db.commit()
    release_connection(db)
    end_github_token(github_token)
    return success_response("Account deleted")


@router.get("/dashboard")
def dashboard(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    projects = db.scalars(
        select(Project)
        .where(Project.owner_id == current_user.id)
        .order_by(Project.created_at.desc())
    ).all()
    downloads = (
        db.scalar(
            select(func.count(Download.id)).where(Download.user_id == current_user.id)
        )
        or 0
    )
    analyzed = analyzed_project_ids(db, projects[:8])
    recent_projects = [
        {
            "id": project.id,
            "name": project.name,
            "title": project.name.replace("-", " ").title(),
            "project_type": project.deployment_type.value,
            "difficulty": project.depth,
            "has_analysis": project.id in analyzed,
            "created_at": project.created_at,
            "downloads": db.scalar(
                select(func.count(Download.id)).where(Download.project_id == project.id)
            )
            or 0,
        }
        for project in projects[:8]
    ]
    deployable = deployable_ids(db, [project.id for project in projects])
    return success_response(
        "User dashboard loaded",
        {
            "total_projects": len(projects),
            "saved_projects": len(projects),
            "downloads": downloads,
            "account_type": current_user.role.value,
            "can_deploy": settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED
            or bool(deployable),
            "recent_projects": recent_projects,
        },
    )
