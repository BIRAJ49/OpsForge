from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.healing_action import HealingAction
from app.models.user import User, UserRole
from app.services.kubernetes_service import kubernetes_service
from app.services import gitops_lifecycle_service
from app.services.gitops_proposal_service import propose_scale
from app.models.incident import Incident
from app.models.deployment import Deployment
from app.services.namespace_service import verify_project_namespace
from app.services.rule_based_ai_service import analyze_text


def analyze(signal: str) -> dict:
    analysis = analyze_text(signal)
    recommendations = []
    if analysis["severity"] in {"high", "critical"}:
        recommendations.append("collect logs")
        recommendations.append("create incident")
    if "Rollback" in analysis["rollback_recommendation"]:
        recommendations.append("rollback deployment")
    return {
        "analysis": analysis,
        "recommended_actions": recommendations,
        "mode": "manual_approval",
    }


MUTATIONS = {"restart deployment", "rollback deployment", "scale deployment"}


def request_action(db: Session, user: User, payload) -> HealingAction:
    for model, resource_id in (
        (Deployment, payload.deployment_id),
        (Incident, payload.incident_id),
    ):
        if resource_id is not None:
            resource = db.get(model, resource_id)
            if resource is None or resource.project_id != payload.project_id:
                raise HTTPException(404, "Action target not found")
    if payload.action_type in MUTATIONS and not payload.project_id:
        raise HTTPException(409, "A project is required for workload remediation")
    action = HealingAction(
        project_id=payload.project_id,
        deployment_id=payload.deployment_id,
        incident_id=payload.incident_id,
        action_type=payload.action_type,
        parameters=payload.parameters or {},
        requested_by=user.id,
        status="requested",
    )
    db.add(action)
    db.flush()
    return action


def approve_action(action: HealingAction, admin: User) -> HealingAction:
    if admin.role != UserRole.ADMIN:
        raise HTTPException(403, "Admin role required")
    if action.status != "requested":
        raise HTTPException(409, "Only requested actions may be approved")
    action.status = "approved"
    action.approved_by = admin.id
    action.approved_at = datetime.now(UTC)
    return action


def validate_execution(action, project):
    if action.status not in {"requested", "approved"}:
        raise HTTPException(409, "Action is no longer eligible for execution")
    if project is None:
        raise HTTPException(409, "A project is required")
    if (
        action.action_type in MUTATIONS
        and project.environment.value == "prod"
        and action.status != "approved"
    ):
        raise HTTPException(
            403, "Production workload remediation requires ADMIN approval"
        )


def _restart_pod_owner(project, params: dict) -> dict:
    namespace = verify_project_namespace(project)
    pod = params.get("pod_name")
    if (
        not isinstance(pod, str)
        or not pod
        or params.get("namespace", namespace) != namespace
    ):
        raise HTTPException(400, "Select a pod in the verified project namespace")
    result = kubernetes_service.restart_pod_owner(pod, namespace, {namespace})
    return {
        **result,
        "status": "restart_requested",
        "message": "Restart accepted by Kubernetes; rollout health not yet verified",
    }


async def _propose_rollback(project, params: dict, token) -> dict:
    fields = (
        "revision",
        "expected_head",
        "expected_path",
        "expected_repo",
        "expected_branch",
    )
    if any(not isinstance(params.get(key), str) or not params[key] for key in fields):
        raise HTTPException(400, "Provide the reviewed GitOps rollback preview")
    return await gitops_lifecycle_service.rollback(
        project,
        params["revision"],
        token,
        **{key: params[key] for key in fields[1:]},
    )


async def perform_action(action, project, token):
    params = action.parameters or {}
    if action.action_type == "restart deployment":
        return _restart_pod_owner(project, params)
    if action.action_type == "scale deployment":
        head = params.get("expected_head")
        if not isinstance(head, str) or not head:
            raise HTTPException(400, "Provide the reviewed Git revision")
        return await propose_scale(
            project,
            token,
            workload=params.get("workload"),
            replicas=params.get("replicas"),
            expected_head=head,
        )
    if action.action_type == "rollback deployment":
        return await _propose_rollback(project, params, token)
    if action.action_type == "collect logs":
        namespace = verify_project_namespace(project)
        pod = params.get("pod_name")
        if not isinstance(pod, str) or not pod:
            raise HTTPException(400, "Select a pod to collect logs")
        result = kubernetes_service.pod_logs(pod, {namespace})
        # Never retain raw log lines in a healing action record.
        if result.get("status") == "error":
            raise HTTPException(502, "Pod log collection failed")
        return {
            "status": "executed",
            "message": "Pod logs retrieved; view log evidence in Kubernetes",
        }
    raise HTTPException(409, "Use the incident workflow for this action")
