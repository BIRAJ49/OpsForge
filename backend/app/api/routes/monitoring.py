from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, require_admin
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


@router.get("/alerts")
def alerts(current_user=Depends(require_admin)):
    return success_response("Alerts loaded", monitoring_service.alerts())
