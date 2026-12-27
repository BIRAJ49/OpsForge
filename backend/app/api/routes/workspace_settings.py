"""Authenticated, no-store workspace settings with explicit ownership."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, rate_limit, request_meta
from app.core.response import success_response
from app.schemas.workspace_settings import WorkspaceSettingsUpdate
from app.services import workspace_settings_service as service
from app.services.audit_service import record_audit

router = APIRouter(prefix="/users/me/settings", tags=["workspace settings"])
ERRORS = {
    401: {"description": "Authentication required"},
    403: {"description": "Verified account required"},
}


def _response(db, user):
    response = success_response("Workspace settings", service.view(db, user))
    response.headers["Cache-Control"] = "no-store"
    return response


@router.get("", responses=ERRORS)
def get_settings(db: Session = Depends(get_db), user=Depends(get_current_user)):
    return _response(db, user)


@router.put(
    "",
    responses={
        **ERRORS,
        422: {"description": "Invalid settings"},
        429: {"description": "Rate limit exceeded"},
    },
    dependencies=[Depends(rate_limit("workspace-settings", 20, 60))],
)
def put_settings(
    payload: WorkspaceSettingsUpdate,
    request: Request,
    db: Session = Depends(get_db),
    user=Depends(get_current_user),
):
    service.update(db, user, payload)
    ip, agent = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action="Workspace settings updated",
        resource_type="user",
        resource_id=user.id,
        ip_address=ip,
        user_agent=agent,
    )
    db.commit()
    return _response(db, user)
