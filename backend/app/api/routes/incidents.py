from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import get_db, release_connection
from app.core.permissions import (
    get_current_user,
    project_for_user,
    rate_limit,
    request_meta,
    user_rate_limit,
)
from app.core.response import success_response
from app.schemas.healing_action import RESTART, ROLLBACK, HealingActionRequest
from app.schemas.incident import IncidentCreate, IncidentOut, IncidentUpdate
from app.services.audit_service import record_audit
from app.services.healing_service import incident_parameters, submit_request
from app.services.incident_service import (
    analyze_incident,
    create_incident,
    get_incident,
    list_incidents,
    guard_external_incident_action,
    resolve_incident,
    update_incident,
)
from app.services.integration_service import get_user_secret

router = APIRouter(prefix="/incidents", tags=["incidents"])
EXTERNAL_INCIDENT_CONFLICT = {
    409: {"description": "Self-reported incident operation not permitted"}
}
HEALING_CONFLICT = {
    409: {"description": "Self-reported incident, or no deployment to act on"}
}


@router.get("")
def list_all(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return success_response(
        "Incidents loaded",
        [
            IncidentOut.model_validate(item).model_dump()
            for item in list_incidents(db, current_user)
        ],
    )


@router.post(
    "",
    dependencies=[Depends(user_rate_limit("incident-create", 30, 60))],
    responses={409: {"description": "The account has too many incidents"}},
)
def create(
    payload: IncidentCreate,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(payload.project_id, db, current_user)
    incident = create_incident(db, payload)
    db.commit()
    return success_response(
        "Incident created successfully",
        IncidentOut.model_validate(incident).model_dump(),
        201,
    )


@router.get("/{incident_id}")
def get(
    incident_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return success_response(
        "Incident loaded",
        IncidentOut.model_validate(
            get_incident(db, incident_id, current_user)
        ).model_dump(),
    )


@router.patch("/{incident_id}", responses=EXTERNAL_INCIDENT_CONFLICT)
def patch(
    incident_id: int,
    payload: IncidentUpdate,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    incident = get_incident(db, incident_id, current_user)
    update_incident(incident, payload, current_user)
    db.commit()
    return success_response(
        "Incident updated", IncidentOut.model_validate(incident).model_dump()
    )


@router.post("/{incident_id}/resolve")
def resolve(
    incident_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    incident = resolve_incident(
        get_incident(db, incident_id, current_user), current_user
    )
    db.commit()
    return success_response(
        "Incident resolved", IncidentOut.model_validate(incident).model_dump()
    )


async def _request_healing(db, user, request, incident_id, action_type):
    """Turn an incident button into a healing request that somebody has to execute."""
    incident = get_incident(db, incident_id, user)
    guard_external_incident_action(incident)
    project = project_for_user(incident.project_id, db, user)
    token = get_user_secret(db, "github", user)
    release_connection(db)
    payload = HealingActionRequest(
        project_id=project.id,
        incident_id=incident.id,
        action_type=action_type,
        parameters=await incident_parameters(action_type, incident, project, token),
    )
    action = await run_in_threadpool(
        submit_request, db, user, request, payload, project
    )
    return success_response("Healing action requested", action, 201)


@router.post("/{incident_id}/rollback", responses=HEALING_CONFLICT)
async def rollback(
    incident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return await _request_healing(db, current_user, request, incident_id, ROLLBACK)


@router.post("/{incident_id}/restart", responses=HEALING_CONFLICT)
async def restart(
    incident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return await _request_healing(db, current_user, request, incident_id, RESTART)


@router.post(
    "/{incident_id}/analyze",
    responses=EXTERNAL_INCIDENT_CONFLICT,
    dependencies=[Depends(rate_limit("incident-analysis", 10, 900))],
)
def analyze(
    incident_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    incident = get_incident(db, incident_id, current_user)
    result = analyze_incident(incident)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Incident analysis",
        resource_type="incident",
        resource_id=incident.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("Incident analyzed", result)


@router.get("/{incident_id}/ai-analysis")
def ai_analysis(
    incident_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    incident = get_incident(db, incident_id, current_user)
    return success_response("AI analysis loaded", incident.ai_analysis or {})
