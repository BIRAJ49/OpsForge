from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import (
    get_current_user,
    project_for_user,
    request_meta,
    user_rate_limit,
)
from app.core.response import success_response
from app.schemas.project import ProjectCreate, ProjectOut, ProjectUpdate
from app.services.account_service import forget_healing
from app.services.argocd_service import deployable_ids, require_unregistered
from app.services.audit_service import record_audit
from app.services.described_project_service import read_stack
from app.services.generator_service import generate_files
from app.services.integration_service import get_user_config_value
from app.services.project_service import (
    analyzed_project_ids,
    create_project,
    list_projects,
    repeated_project,
    stack_text,
    update_project,
)

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post(
    "",
    dependencies=[Depends(user_rate_limit("project-create", 30, 60))],
    responses={409: {"description": "The account has too many projects"}},
)
def create(
    payload: ProjectCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    repeated = repeated_project(db, payload, current_user)
    if repeated:
        return success_response(
            "Project was created before",
            ProjectOut.model_validate(repeated).model_dump(),
        )
    project = create_project(db, payload, current_user)
    actions = ["Project creation"]
    if project.depth:
        # Saved together: when the files cannot be made, there is no project either.
        login = get_user_config_value(db, "github", current_user, "login")
        generate_files(db, project, login)
        if project.template != "Terraform":
            # The page only guesses, but the files are for this one.
            project.stack = stack_text(read_stack(project.description or "").names)
        actions.append("File generation")
    ip, ua = request_meta(request)
    for action in actions:
        record_audit(
            db,
            user_id=current_user.id,
            action=action,
            resource_type="project",
            resource_id=project.id,
            ip_address=ip,
            user_agent=ua,
        )
    db.commit()
    return success_response(
        "Project created successfully",
        ProjectOut.model_validate(project).model_dump(),
        201,
    )


@router.get("")
def list_all(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    projects = list_projects(db, current_user)
    analyzed = analyzed_project_ids(db, projects)
    deployable = deployable_ids(db, [project.id for project in projects])
    rows = [
        {
            **ProjectOut.model_validate(project).model_dump(),
            "has_analysis": project.id in analyzed,
            "can_deploy": project.id in deployable,
        }
        for project in projects
    ]
    return success_response("Projects loaded", rows)


@router.get("/{project_id}")
def get(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "Project loaded", ProjectOut.model_validate(project).model_dump()
    )


@router.patch("/{project_id}")
def patch(
    project_id: int,
    payload: ProjectUpdate,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    update_project(db, project, payload)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Project update",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Project updated successfully", ProjectOut.model_validate(project).model_dump()
    )


@router.delete(
    "/{project_id}",
    responses={409: {"description": "The application is still registered"}},
)
def delete(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    require_unregistered(db, project)
    forget_healing(db, project)
    db.delete(project)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Project deletion",
        resource_type="project",
        resource_id=project_id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("Project deleted successfully")
