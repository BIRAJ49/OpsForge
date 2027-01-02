from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, visible_namespaces
from app.core.permissions import request_meta
from app.core.response import success_response
from app.schemas.deployment import PodName
from app.schemas.request_input import ResourceName
from app.services.audit_service import record_audit
from app.services.kubernetes_service import kubernetes_service

router = APIRouter(prefix="/kubernetes", tags=["kubernetes"])


@router.get("/namespaces")
def namespaces(allowed=Depends(visible_namespaces)):
    return success_response("Namespaces loaded", kubernetes_service.namespaces(allowed))


@router.get("/pods")
def pods(allowed=Depends(visible_namespaces)):
    return success_response(
        "Pods loaded", kubernetes_service.list_resource("pods", allowed)
    )


@router.get("/deployments")
def deployments(allowed=Depends(visible_namespaces)):
    return success_response(
        "Kubernetes deployments loaded",
        kubernetes_service.list_resource("deployments", allowed),
    )


@router.get("/services")
def services(allowed=Depends(visible_namespaces)):
    return success_response(
        "Services loaded", kubernetes_service.list_resource("services", allowed)
    )


@router.get("/ingress")
def ingress(allowed=Depends(visible_namespaces)):
    return success_response(
        "Ingress loaded", kubernetes_service.list_resource("ingress", allowed)
    )


@router.get("/configmaps")
def configmaps(allowed=Depends(visible_namespaces)):
    return success_response(
        "ConfigMaps loaded", kubernetes_service.list_resource("configmaps", allowed)
    )


@router.get("/hpa")
def hpa(allowed=Depends(visible_namespaces)):
    return success_response(
        "HPA loaded", kubernetes_service.list_resource("hpa", allowed)
    )


@router.post("/incidents/analyze")
def analyze_cluster_incidents(
    request: Request,
    allowed=Depends(visible_namespaces),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = kubernetes_service.analyze_cluster_incidents(allowed)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Kubernetes incident analysis",
        resource_type="kubernetes",
        resource_id=None,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("Kubernetes incident analysis complete", result)


@router.post("/incidents/{pod_name}/ai-fix")
def analyze_incident_fix(
    pod_name: PodName,
    request: Request,
    namespace: ResourceName | None = None,
    allowed=Depends(visible_namespaces),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    result = kubernetes_service.detailed_pod_ai_fix(pod_name, namespace, allowed)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Kubernetes AI fix analysis",
        resource_type="kubernetes",
        resource_id=pod_name,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("Kubernetes AI fix analysis complete", result)


@router.get("/pods/{pod_name}/logs")
def pod_logs(pod_name: PodName, allowed=Depends(visible_namespaces)):
    return success_response(
        "Pod logs loaded", kubernetes_service.pod_logs(pod_name, allowed)
    )


@router.get("/pods/{pod_name}/events")
def pod_events(pod_name: PodName, allowed=Depends(visible_namespaces)):
    return success_response(
        "Pod events loaded", kubernetes_service.pod_events(pod_name, allowed)
    )
