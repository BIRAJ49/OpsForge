"""Request reconciliation of reviewed Git state and observe exact rollout evidence."""

import re
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.deployment import Deployment
from app.models.project import Project
from app.models.user import User
from app.services import argocd_service
from app.services.namespace_service import is_isolated_project

TRACKING_STATES = {"requested", "sync_requested", "progressing", "not_confirmed"}


async def deploy(db: Session, project: Project, user: User) -> Deployment:
    if not is_isolated_project(project):
        raise HTTPException(409, "Register an isolated GitOps application first")
    app = await argocd_service.status(project)
    revision = app.get("current_revision")
    if (
        not app.get("registered")
        or not app.get("single_source")
        or app.get("operation_active")
        or not re.fullmatch(r"[a-f0-9]{40}", revision or "")
    ):
        raise HTTPException(
            409, "No stable reviewed Git revision is available to deploy"
        )
    deployment = Deployment(
        project_id=project.id,
        environment=project.environment.value,
        namespace=project.namespace,
        image_name="Git-managed",
        image_tag="Git-managed",
        git_revision=revision,
        status="requested",
        replicas=0,
        deployed_by=user.id,
    )
    db.add(deployment)
    db.flush()
    return deployment


async def start_rollout(project: Project, deployment: Deployment) -> None:
    try:
        await argocd_service.sync(project, revision=deployment.git_revision)
    except HTTPException as exc:
        deployment.status = "rejected" if exc.status_code < 500 else "not_confirmed"
        raise
    deployment.status = "sync_requested"


def observe_rollout(deployment: Deployment, app: dict) -> None:
    if deployment.status not in TRACKING_STATES or not deployment.git_revision:
        return
    revision = deployment.git_revision
    if not app.get("registered"):
        deployment.status = "not_confirmed"
    elif app.get("current_revision") != revision:
        deployment.status = "not_confirmed"
    elif (
        not app.get("operation_active")
        and app.get("sync_status") == "Synced"
        and app.get("health_status") == "Healthy"
        and app.get("last_synced_revision") == revision
    ):
        deployment.status = "healthy"
        deployment.deployed_at = datetime.now(UTC)
    elif app.get("operation_revision") == revision and app.get("operation_phase") in {
        "Failed",
        "Error",
        "Terminated",
    }:
        deployment.status = "failed"
    else:
        deployment.status = "progressing"


def action_response(
    deployment: Deployment, action: str, extra: dict | None = None
) -> dict:
    raise HTTPException(409, "Use Healing Actions or a reviewed GitOps proposal")
