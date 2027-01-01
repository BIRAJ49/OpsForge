"""Healing requests: checked when they are made, run once, and followed afterwards."""

from datetime import UTC, datetime

from fastapi import HTTPException, Request
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.database import release_connection
from app.core.permissions import request_meta
from app.models.deployment import Deployment
from app.models.healing_action import HealingAction
from app.models.incident import Incident
from app.models.project import Environment, Project
from app.models.user import User, UserRole
from app.schemas.healing_action import (
    COLLECT_LOGS,
    CREATE_INCIDENT,
    RESTART,
    ROLLBACK,
    SCALE,
    HealingActionOut,
    check_parameters,
)
from app.schemas.incident import IncidentCreate
from app.services import argocd_service, gitops_lifecycle_service
from app.services.audit_service import record_audit
from app.services.deployment_service import record_proposal
from app.services.gitops_proposal_service import propose_scale
from app.services.incident_service import create_incident, resolve_incident
from app.services.kubernetes_service import kubernetes_service
from app.services.namespace_service import verify_project_namespace
from app.services.rule_based_ai_service import analyze_text

PROPOSALS = {SCALE, ROLLBACK}
MUTATIONS = {RESTART, *PROPOSALS}
OPEN_STATUSES = {"requested", "approved"}


def analyze(signal: str) -> dict:
    analysis = analyze_text(signal)
    recommendations = []
    if analysis["severity"] in {"high", "critical"}:
        recommendations.append(COLLECT_LOGS)
        recommendations.append(CREATE_INCIDENT)
    if "Rollback" in analysis["rollback_recommendation"]:
        recommendations.append(ROLLBACK)
    return {
        "analysis": analysis,
        "recommended_actions": recommendations,
        "mode": "manual_approval",
    }


def needs_approval(action_type: str, project: Project | None) -> bool:
    return (
        action_type in MUTATIONS
        and project is not None
        and project.environment == Environment.prod
    )


def public_action(action: HealingAction, project: Project | None) -> dict:
    details = {
        "project_name": project.name if project else None,
        "requires_admin_approval": needs_approval(action.action_type, project),
    }
    output = HealingActionOut.model_validate(action)
    return output.model_copy(update=details).model_dump()


def _restart_target(project: Project, parameters: dict) -> dict:
    """Aim at the Deployment: its pods may be replaced before the request runs."""
    namespace = verify_project_namespace(project)
    if parameters.get("namespace", namespace) != namespace:
        raise HTTPException(409, "Pod is outside the project namespace")
    workload = parameters.get("workload") or kubernetes_service.pod_deployment(
        parameters["pod_name"], namespace
    )
    return {**parameters, "namespace": namespace, "workload": workload}


def request_action(
    db: Session, user: User, payload, project: Project | None
) -> HealingAction:
    if project is None:
        raise HTTPException(409, "A project is required for healing")
    for model, resource_id in (
        (Deployment, payload.deployment_id),
        (Incident, payload.incident_id),
    ):
        if resource_id is not None:
            resource = db.get(model, resource_id)
            if resource is None or resource.project_id != project.id:
                raise HTTPException(404, "Action target not found")
    parameters = payload.parameters
    if payload.action_type == RESTART:
        release_connection(db)
        parameters = _restart_target(project, parameters)
    action = HealingAction(
        project_id=project.id,
        deployment_id=payload.deployment_id,
        incident_id=payload.incident_id,
        action_type=payload.action_type,
        parameters=parameters,
        requested_by=user.id,
        status="requested",
    )
    db.add(action)
    db.flush()
    return action


def submit_request(
    db: Session, user: User, request: Request, payload, project: Project | None
) -> dict:
    """Record a request and its audit entry; nothing runs until it is executed."""
    action = request_action(db, user, payload, project)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action=payload.action_type.title(),
        resource_type="healing_action",
        resource_id=action.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return public_action(action, project)


async def incident_parameters(
    action_type: str, incident: Incident, project: Project, token: str | None
) -> dict:
    """Work out what an incident's restart or rollback button should aim at."""
    if action_type == ROLLBACK:
        history = await argocd_service.history(project)
        versions = [item["revision"] for item in history if item["rollback_candidate"]]
        if not versions:
            raise HTTPException(409, "No earlier synced revision is available")
        preview = await gitops_lifecycle_service.rollback(project, versions[0], token)
        return {
            "revision": preview["revision"],
            "expected_head": preview["head"],
            "expected_path": preview["path"],
            "expected_repo": preview["repository"],
            "expected_branch": preview["branch"],
        }
    # The incident names a service or a pod: <deployment>-<replicaset>-<suffix>.
    service = incident.affected_service.rsplit("/", 1)[-1]
    app = await argocd_service.status(project)
    deployments = {
        item["name"]
        for item in app.get("resources", [])
        if item["kind"] == "Deployment"
    }
    for name in (service, service.rsplit("-", 2)[0]):
        if name in deployments:
            return {"workload": name}
    raise HTTPException(409, "No deployment matches this incident")


def approve_action(action: HealingAction, admin: User) -> HealingAction:
    if admin.role != UserRole.ADMIN:
        raise HTTPException(403, "Admin role required")
    if action.status != "requested":
        raise HTTPException(409, "Only requested actions may be approved")
    action.status = "approved"
    action.approved_by = admin.id
    action.approved_at = datetime.now(UTC)
    return action


def close_action(action: HealingAction, status: str) -> HealingAction:
    """Decline or cancel a request, which is only possible until somebody runs it."""
    if action.status not in OPEN_STATUSES:
        raise HTTPException(409, "Only open actions may be declined or cancelled")
    action.status = status
    return action


def validate_execution(
    action: HealingAction, project: Project | None, token: str | None
) -> None:
    """Check what can be fixed first, because a claimed action runs only once."""
    if action.status not in OPEN_STATUSES:
        raise HTTPException(409, "Action is no longer eligible for execution")
    if project is None:
        raise HTTPException(409, "A project is required for healing")
    if needs_approval(action.action_type, project) and action.status != "approved":
        raise HTTPException(
            403, "Production workload remediation requires ADMIN approval"
        )
    if action.action_type in PROPOSALS and not token:
        raise HTTPException(409, "Connect GitHub to continue")


def _restart(project: Project, parameters: dict) -> dict:
    target = _restart_target(project, parameters)
    result = kubernetes_service.restart_deployment(
        target["workload"], target["namespace"]
    )
    return {**result, "status": "restart_requested"}


async def _propose(
    db: Session,
    action: HealingAction,
    project: Project,
    user: User,
    token: str,
    parameters: dict,
) -> dict:
    if action.action_type == SCALE:
        proposal = await propose_scale(project, token, **parameters)
    else:
        revision = parameters.pop("revision")
        proposal = await gitops_lifecycle_service.rollback(
            project, revision, token, **parameters
        )
    deployment = record_proposal(
        db, project, user, proposal, replicas=parameters.get("replicas")
    )
    action.deployment_id = deployment.id
    return proposal


def _collect_logs(project: Project, parameters: dict) -> dict:
    namespace = verify_project_namespace(project)
    # Never retain raw log lines in a healing action record.
    kubernetes_service.pod_logs(parameters["pod_name"], {namespace})
    return {
        "status": "executed",
        "message": "Pod logs retrieved; view log evidence in Kubernetes",
    }


def _update_incident(
    db: Session, action: HealingAction, project: Project, user: User, parameters: dict
) -> dict:
    if action.action_type == CREATE_INCIDENT:
        incident = create_incident(
            db, IncidentCreate(project_id=project.id, **parameters)
        )
        action.incident_id = incident.id
        return {"status": "executed", "message": "Incident created"}
    incident = db.get(Incident, action.incident_id) if action.incident_id else None
    if incident is None:
        raise HTTPException(409, "Incident no longer exists")
    resolve_incident(incident, user)
    return {"status": "executed", "message": "Incident resolved"}


async def perform_action(
    db: Session,
    action: HealingAction,
    project: Project,
    user: User,
    token: str | None,
) -> dict:
    try:
        parameters = check_parameters(action.action_type, action.parameters)
    except ValidationError as exc:
        # Older requests were recorded without these checks.
        raise HTTPException(409, "Healing request is incomplete") from exc
    if action.action_type == RESTART:
        return await run_in_threadpool(_restart, project, parameters)
    if action.action_type in PROPOSALS:
        return await _propose(db, action, project, user, token, parameters)
    if action.action_type == COLLECT_LOGS:
        return await run_in_threadpool(_collect_logs, project, parameters)
    return _update_incident(db, action, project, user, parameters)
