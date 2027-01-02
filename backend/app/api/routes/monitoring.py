from fastapi import APIRouter, Depends, HTTPException, Path, Request
from sqlalchemy.orm import Session

from app.schemas.incident import IncidentOut
from app.services import external_alert_incident_service, project_alert_incident_service
from app.services.argocd_service import runs_here
from app.services.audit_service import record_audit

from app.core.database import get_db, release_connection
from app.core.permissions import (
    admin_who_waits,
    get_current_user,
    project_for_user,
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
    here = runs_here(db, project)
    release_connection(db)
    return success_response(
        "Project monitoring loaded",
        await monitoring_service.project_overview(project, here),
    )


@router.get("/projects/{project_id}/workloads")
def project_workloads(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    here = runs_here(db, project)
    release_connection(db)
    return success_response(
        "Project workloads loaded",
        project_workload_service.project_workloads(project, here),
    )


@router.get("/overview")
def overview(current_user=Depends(admin_who_waits)):
    return success_response("Monitoring overview loaded", monitoring_service.overview())


@router.get("/cpu")
def cpu(current_user=Depends(admin_who_waits)):
    return success_response("CPU data loaded", monitoring_service.metric("cpu"))


@router.get("/memory")
def memory(current_user=Depends(admin_who_waits)):
    return success_response("Memory data loaded", monitoring_service.metric("memory"))


@router.get("/request-rate")
def request_rate(current_user=Depends(admin_who_waits)):
    return success_response(
        "Request rate loaded", monitoring_service.metric("request-rate")
    )


@router.get("/error-rate")
def error_rate(current_user=Depends(admin_who_waits)):
    return success_response(
        "Error rate loaded", monitoring_service.metric("error-rate")
    )


@router.get("/latency")
def latency(current_user=Depends(admin_who_waits)):
    return success_response("Latency loaded", monitoring_service.metric("latency"))


@router.get("/alerts", responses={503: {"description": "Live alerts unavailable"}})
def alerts(current_user=Depends(admin_who_waits)):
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


def _incident_response(db, request, user, incident, created, *, action, message):
    if created:
        ip, user_agent = request_meta(request)
        record_audit(
            db,
            user_id=user.id,
            action=action,
            resource_type="incident",
            resource_id=incident.id,
            ip_address=ip,
            user_agent=user_agent,
        )
        db.commit()
    return success_response(
        message,
        IncidentOut.model_validate(incident).model_dump(),
        201 if created else 200,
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
    return _incident_response(
        db,
        request,
        current_user,
        incident,
        created,
        action="Record firing project alert",
        message="Project alert incident recorded",
    )


EXTERNAL_ALERTS_PATH = "/projects/{project_id}/external-alerts"


@router.get(
    EXTERNAL_ALERTS_PATH,
    responses={
        401: {"description": "Authentication required"},
        404: {"description": "Project not found"},
    },
)
def external_project_alerts(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    response = success_response(
        "External project alerts loaded",
        external_alert_incident_service.alerts(db, project),
    )
    response.headers["Cache-Control"] = "no-store"
    return response


@router.post(
    EXTERNAL_ALERTS_PATH + "/{alert_id}/incident",
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Project owner required"},
        404: {"description": "Project or external alert observation not found"},
        409: {"description": "Fresh external telemetry required"},
    },
)
def record_external_alert_incident(
    project_id: int,
    request: Request,
    alert_id: str = Path(pattern=r"^[a-f0-9]{64}$"),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    if project.owner_id != current_user.id:
        raise HTTPException(403, "Only the project owner can record external alerts")
    incident, created = external_alert_incident_service.record(db, project, alert_id)
    response = _incident_response(
        db,
        request,
        current_user,
        incident,
        created,
        action="Record self-reported external alert",
        message="External alert incident recorded",
    )
    response.headers["Cache-Control"] = "no-store"
    return response
