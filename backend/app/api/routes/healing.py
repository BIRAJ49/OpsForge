from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import (
    get_current_user,
    project_for_user,
    request_meta,
    require_admin,
)
from app.core.response import success_response
from app.models.healing_action import EXECUTING, NOT_CONFIRMED, HealingAction
from app.models.project import Project
from app.models.user import UserRole
from app.schemas.healing_action import HealingActionRequest, HealingAnalyzeRequest
from app.services.audit_service import record_audit
from app.services.healing_service import (
    analyze,
    approve_action,
    close_action,
    perform_action,
    public_action,
    submit_request,
    validate_execution,
)
from app.services.incident_service import get_incident, guard_external_incident_action
from app.services.integration_service import get_user_secret

router = APIRouter(prefix="/healing", tags=["healing"])
ACTION_NOT_FOUND = "Healing action not found"
REQUEST_ERRORS = {
    404: {"description": "Project, incident or pod not found"},
    409: {"description": "The target cannot be healed"},
}
ACTION_ERRORS = {
    403: {"description": "An administrator has to approve this action"},
    404: {"description": ACTION_NOT_FOUND},
    409: {"description": "The action was already handled or a requirement is not met"},
    502: {"description": "The outcome could not be confirmed"},
}
CLOSE_ERRORS = {
    404: {"description": ACTION_NOT_FOUND},
    409: {"description": "The action was already executed, declined or cancelled"},
}


def _check_incident_scope(db, user, payload):
    if payload.incident_id is not None:
        incident = get_incident(db, payload.incident_id, user)
        guard_external_incident_action(incident)
        if payload.project_id is not None and incident.project_id != payload.project_id:
            raise HTTPException(409, "Incident belongs to a different project")


@router.post("/analyze", responses=REQUEST_ERRORS)
def analyze_signal(
    payload: HealingAnalyzeRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    _check_incident_scope(db, current_user, payload)
    return success_response("Healing analysis complete", analyze(payload.signal))


@router.get("/actions")
def list_actions(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    query = select(HealingAction).order_by(
        HealingAction.created_at.desc(), HealingAction.id.desc()
    )
    if current_user.role != UserRole.ADMIN:
        owned = select(Project.id).where(Project.owner_id == current_user.id)
        query = query.where(
            or_(
                HealingAction.requested_by == current_user.id,
                HealingAction.project_id.in_(owned),
            )
        )
    actions = db.scalars(query).all()
    wanted = {action.project_id for action in actions}
    projects = {
        project.id: project
        for project in db.scalars(select(Project).where(Project.id.in_(wanted)))
    }
    return success_response(
        "Healing actions loaded",
        [public_action(action, projects.get(action.project_id)) for action in actions],
    )


@router.post("/actions", responses=REQUEST_ERRORS)
def create_action(
    payload: HealingActionRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = None
    if payload.project_id:
        project = project_for_user(payload.project_id, db, current_user)
    _check_incident_scope(db, current_user, payload)
    return success_response(
        "Healing action requested",
        submit_request(db, current_user, request, payload, project),
        201,
    )


def _record(db, user, request, action, name, **details):
    ip, ua = request_meta(request)
    return record_audit(
        db,
        user_id=user.id,
        action=name,
        resource_type="healing_action",
        resource_id=action.id,
        ip_address=ip,
        user_agent=ua,
        **details,
    )


def _action_for_user(db, action_id, user, lock=False):
    """Find an action this user may handle, and lock it if its status will change."""
    action = db.get(HealingAction, action_id, with_for_update=lock)
    if not action:
        raise HTTPException(status_code=404, detail=ACTION_NOT_FOUND)
    if user.role != UserRole.ADMIN:
        if action.project_id:
            project_for_user(action.project_id, db, user)
        elif action.requested_by != user.id:
            raise HTTPException(status_code=404, detail=ACTION_NOT_FOUND)
    return action


def _project(db, action):
    return db.get(Project, action.project_id) if action.project_id else None


@router.post("/actions/{action_id}/approve", responses=ACTION_ERRORS)
def approve(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    action = _action_for_user(db, action_id, admin, lock=True)
    approve_action(action, admin)
    _record(db, admin, request, action, "Healing action approval")
    db.commit()
    return success_response(
        "Healing action approved", public_action(action, _project(db, action))
    )


@router.post("/actions/{action_id}/decline", responses=CLOSE_ERRORS)
def decline(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    action = _action_for_user(db, action_id, admin, lock=True)
    close_action(action, "declined")
    _record(db, admin, request, action, "Healing action decline")
    db.commit()
    return success_response(
        "Healing action declined", public_action(action, _project(db, action))
    )


@router.post("/actions/{action_id}/cancel", responses=CLOSE_ERRORS)
def cancel(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    action = _action_for_user(db, action_id, current_user, lock=True)
    close_action(action, "cancelled")
    _record(db, current_user, request, action, "Healing action cancellation")
    db.commit()
    return success_response(
        "Healing action cancelled", public_action(action, _project(db, action))
    )


@router.post("/actions/{action_id}/execute", responses=ACTION_ERRORS)
async def execute(
    action_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    action = _action_for_user(db, action_id, current_user)
    project = _project(db, action)
    token = get_user_secret(db, "github", current_user)
    validate_execution(action, project, token)
    claimed = db.execute(
        update(HealingAction)
        .where(
            HealingAction.id == action.id,
            HealingAction.status == action.status,
        )
        .values(status=EXECUTING, executed_at=datetime.now(UTC))
    )
    if claimed.rowcount != 1:
        raise HTTPException(409, "Action already claimed")
    audit = _record(
        db,
        current_user,
        request,
        action,
        "Healing action execution",
        status=EXECUTING,
    )
    release_connection(db)
    try:
        result = await perform_action(db, action, project, current_user, token)
    except Exception as exc:
        # Drop unfinished changes, but keep the claim and what came of it.
        db.rollback()
        refused = isinstance(exc, HTTPException) and exc.status_code < 500
        action.status = audit.status = "rejected" if refused else NOT_CONFIRMED
        action.executed_at = None
        db.commit()
        if isinstance(exc, HTTPException):
            raise
        raise HTTPException(502, "Healing outcome could not be confirmed") from exc
    action.result = result
    action.status = audit.status = result["status"]
    action.executed_at = datetime.now(UTC)
    db.commit()
    return success_response(
        "Healing action submitted; verify rollout or review pull request",
        public_action(action, project),
    )
