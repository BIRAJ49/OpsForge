from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.orm import Session

from app.schemas.incident import IncidentOut
from app.services import project_alert_incident_service
from app.services.audit_service import record_audit

from app.core.database import get_db
from app.core.permissions import (
    get_current_user,
    project_for_user,
    require_admin,
    request_meta,
)
from app.core.response import success_response
from app.services import monitoring_service, project_workload_service

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/projects/{project_id}")
async def project_overview(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "Project monitoring loaded", await monitoring_service.project_overview(project)
    )


@router.get("/projects/{project_id}/workloads")
def project_workloads(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response(
        "Project workloads loaded", project_workload_service.project_workloads(project)
    )


@router.get("/overview")
def overview(current_user=Depends(require_admin)):
    return success_response("Monitoring overview loaded", monitoring_service.overview())


@router.get("/cpu")
def cpu(current_user=Depends(require_admin)):
    return success_response("CPU data loaded", monitoring_service.metric("cpu"))


@router.get("/memory")
def memory(current_user=Depends(require_admin)):
    return success_response("Memory data loaded", monitoring_service.metric("memory"))


@router.get("/request-rate")
def request_rate(current_user=Depends(require_admin)):
    return success_response(
        "Request rate loaded", monitoring_service.metric("request-rate")
    )


@router.get("/error-rate")
def error_rate(current_user=Depends(require_admin)):
    return success_response(
        "Error rate loaded", monitoring_service.metric("error-rate")
    )


@router.get("/latency")
def latency(current_user=Depends(require_admin)):
    return success_response("Latency loaded", monitoring_service.metric("latency"))


@router.get("/alerts", responses={503: {"description": "Live alerts unavailable"}})
def alerts(current_user=Depends(require_admin)):
    return success_response("Alerts loaded", monitoring_service.alerts())


@router.get("/projects/{project_id}/incidents")
def project_incidents(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    incidents = project_alert_incident_service.recent_project_incidents(db, project.id)
    return success_response(
        "Project incidents loaded",
        [IncidentOut.model_validate(incident).model_dump() for incident in incidents],
    )


@router.post(
    "/projects/{project_id}/alerts/{alert_id}/incident",
    responses={
        404: {"description": "Project or firing alert occurrence not found"},
        409: {"description": "Project alert scope unavailable"},
        503: {"description": "Live alerts unavailable"},
    },
)
def record_alert_incident(
    project_id: int,
    request: Request,
    alert_id: str = Path(pattern=r"^[a-f0-9]{64}$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    incident, created = project_alert_incident_service.record_alert_incident(
        db, project, alert_id
    )
    if created:
        ip, user_agent = request_meta(request)
        record_audit(
            db,
            user_id=current_user.id,
            action="Record firing project alert",
            resource_type="incident",
            resource_id=incident.id,
            ip_address=ip,
            user_agent=user_agent,
        )
        db.commit()
    return success_response(
        "Project alert incident recorded",
        IncidentOut.model_validate(incident).model_dump(),
        201 if created else 200,
    )
