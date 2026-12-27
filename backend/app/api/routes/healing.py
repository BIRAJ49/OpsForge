from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import (
    get_current_user,
    project_for_user,
    request_meta,
    require_admin,
)
from app.core.response import success_response
from app.models.healing_action import HealingAction
from app.models.project import Project
from app.models.user import UserRole
from app.schemas.healing_action import (
    HealingActionOut,
    HealingActionRequest,
    HealingAnalyzeRequest,
)
from app.services.audit_service import record_audit
from app.services.incident_service import get_incident, guard_external_incident_action
from app.services.integration_service import get_user_secret
from app.services.healing_service import (
    analyze,
    approve_action,
    perform_action,
    validate_execution,
    request_action,
)

router = APIRouter(prefix="/healing", tags=["healing"])
ACTION_NOT_FOUND = "Healing action not found"
INCIDENT_ERRORS = {
    404: {"description": "Incident not found"},
    409: {"description": "Incident cannot authorize healing"},
}


def _check_incident_scope(db, user, payload):
    if payload.incident_id is not None:
        incident = get_incident(db, payload.incident_id, user)
        guard_external_incident_action(incident)
        if payload.project_id is not None and incident.project_id != payload.project_id:
            raise HTTPException(409, "Incident belongs to a different project")


@router.post("/analyze", responses=INCIDENT_ERRORS)
def analyze_signal(
    payload: HealingAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _check_incident_scope(db, current_user, payload)
    return success_response("Healing analysis complete", analyze(payload.signal))


@router.get("/actions")
def list_actions(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    query = db.query(HealingAction).order_by(HealingAction.created_at.desc())
    if current_user.role != UserRole.ADMIN:
        user_project_ids = [
            project.id
            for project in db.query(Project.id)
            .filter(Project.owner_id == current_user.id)
            .all()
        ]
        filters = [HealingAction.requested_by == current_user.id]
        if user_project_ids:
            filters.append(HealingAction.project_id.in_(user_project_ids))
        query = query.filter(or_(*filters))
    actions = query.all()
    return success_response(
        "Healing actions loaded",
        [HealingActionOut.model_validate(action).model_dump() for action in actions],
    )


@router.post("/actions", responses=INCIDENT_ERRORS)
def create_action(
    payload: HealingActionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if payload.project_id:
        project_for_user(payload.project_id, db, current_user)
    _check_incident_scope(db, current_user, payload)
    action = request_action(db, current_user, payload)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action=payload.action_type.title(),
        resource_type="healing_action",
        resource_id=action.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Healing action requested",
        HealingActionOut.model_validate(action).model_dump(),
        201,
    )


@router.post(
    "/actions/{action_id}/approve", responses={404: {"description": ACTION_NOT_FOUND}}
)
def approve(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    action = db.get(HealingAction, action_id, with_for_update=True)
    if not action:
        raise HTTPException(status_code=404, detail=ACTION_NOT_FOUND)
    approve_action(action, admin)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=admin.id,
        action="Healing action approval",
        resource_type="healing_action",
        resource_id=action.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Healing action approved", HealingActionOut.model_validate(action).model_dump()
    )


@router.post(
    "/actions/{action_id}/execute", responses={404: {"description": ACTION_NOT_FOUND}}
)
async def execute(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    action = db.get(HealingAction, action_id)
    if not action:
        raise HTTPException(status_code=404, detail=ACTION_NOT_FOUND)
    if current_user.role != UserRole.ADMIN:
        if action.project_id:
            project_for_user(action.project_id, db, current_user)
        elif action.requested_by != current_user.id:
            raise HTTPException(status_code=404, detail=ACTION_NOT_FOUND)
    project = db.get(Project, action.project_id) if action.project_id else None
    validate_execution(action, project)
    token = get_user_secret(db, "github", current_user)
    claimed = db.execute(
        update(HealingAction)
        .where(
            HealingAction.id == action.id,
            HealingAction.status == action.status,
        )
        .values(status="executing")
    )
    if claimed.rowcount != 1:
        raise HTTPException(409, "Action already claimed")
    ip, ua = request_meta(request)
    audit = record_audit(
        db,
        user_id=current_user.id,
        action="Healing action execution",
        resource_type="healing_action",
        resource_id=action.id,
        ip_address=ip,
        user_agent=ua,
        status="executing",
    )
    db.commit()
    try:
        result = await perform_action(action, project, token)
    except HTTPException as exc:
        action.status = "rejected" if exc.status_code < 500 else "not_confirmed"
        audit.status = action.status
        db.commit()
        raise
    except Exception as exc:
        action.status = audit.status = "not_confirmed"
        db.commit()
        raise HTTPException(502, "Healing outcome could not be confirmed") from exc
    action.result = result
    action.status = result["status"]
    action.executed_at = datetime.now(UTC)
    audit.status = action.status
    db.commit()
    return success_response(
        "Healing action submitted; verify rollout or review pull request",
        HealingActionOut.model_validate(action).model_dump(),
    )
