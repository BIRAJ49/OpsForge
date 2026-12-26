"""Authorized external metric history reads and owner-only retention controls."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user
from app.core.response import success_response
from app.services import project_telemetry_history as history
from app.services.audit_service import record_audit

router = APIRouter(prefix="/monitoring", tags=["external telemetry history"])
HISTORY_PATH = "/projects/{project_id}/external-history"
READ_ERRORS = {
    401: {"description": "Authentication required"},
    404: {"description": "Project not found"},
}
OWNER_ERRORS = {
    **READ_ERRORS,
    403: {"description": "Project owner required"},
    409: {"description": "External connection and enabled monitoring required"},
}


def _response(db, project):
    response = success_response("External metric history", history.status(db, project))
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get(HISTORY_PATH, responses=READ_ERRORS)
def get_history(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return _response(db, project_for_user(project_id, db, current_user))


def _change_retention(db, user, project_id, enabled):
    project = project_for_user(project_id, db, user)
    if project.owner_id != user.id:
        raise HTTPException(403, "Only the project owner can change history retention")
    history.set_enabled(db, project, enabled)
    record_audit(
        db,
        user_id=user.id,
        action="external_history_enable" if enabled else "external_history_disable",
        resource_type="project",
        resource_id=project_id,
    )
    db.commit()
    return _response(db, project)


@router.post(HISTORY_PATH, responses=OWNER_ERRORS)
def enable_history(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return _change_retention(db, current_user, project_id, True)


@router.delete(HISTORY_PATH, responses=OWNER_ERRORS)
def disable_history(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return _change_retention(db, current_user, project_id, False)
