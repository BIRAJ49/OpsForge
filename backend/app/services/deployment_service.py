"""Deploy reviewed Git state and follow each change until Argo CD confirms it."""

from datetime import UTC, datetime

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models.deployment import Deployment
from app.models.project import Project
from app.models.user import User
from app.services import argocd_service
from app.services import gitops_lifecycle_service as git
from app.services.namespace_service import is_isolated_project

GIT_MANAGED = "Git-managed"
REPOSITORY_CHANGED = "The linked repository changed"
TRACKING_STATES = {
    "requested",
    "sync_requested",
    "pull_request_created",
    "awaiting_sync",
    "progressing",
    "not_confirmed",
}


def _record(db: Session, project: Project, user: User, **details) -> Deployment:
    deployment = Deployment(
        project_id=project.id,
        environment=project.environment.value,
        namespace=project.namespace,
        image_name=GIT_MANAGED,
        deployed_by=user.id,
        **details,
    )
    db.add(deployment)
    db.flush()
    return deployment


async def deploy(db: Session, project: Project, user: User) -> Deployment:
    if not is_isolated_project(project):
        raise HTTPException(409, "Register an isolated GitOps application first")
    app = await argocd_service.status(project)
    revision = app.get("current_revision")
    if (
        not app.get("registered")
        or not app.get("single_source")
        or app.get("operation_active")
        or not argocd_service.SHA_PATTERN.fullmatch(revision or "")
    ):
        raise HTTPException(
            409, "No stable reviewed Git revision is available to deploy"
        )
    return _record(
        db,
        project,
        user,
        image_tag=GIT_MANAGED,
        replicas=0,
        git_revision=revision,
        change_summary="deploy the reviewed Git state",
        status="requested",
    )


def record_proposal(
    db: Session,
    project: Project,
    user: User,
    proposal: dict,
    *,
    image_tag: str | None = None,
    replicas: int | None = None,
) -> Deployment:
    """Keep a pull request as a deployment so that its rollout can be followed."""
    return _record(
        db,
        project,
        user,
        image_tag=image_tag or GIT_MANAGED,
        replicas=replicas or 0,
        change_summary=proposal.get("summary"),
        pull_request_url=proposal["pull_request_url"],
        status=proposal["status"],
    )


async def start_rollout(project: Project, deployment: Deployment) -> None:
    try:
        result = await argocd_service.sync(project, revision=deployment.git_revision)
    except HTTPException as exc:
        deployment.status = "rejected" if exc.status_code < 500 else "not_confirmed"
        raise
    # A commit pushed since the last comparison is what Argo CD really starts.
    deployment.git_revision = result.get("revision") or deployment.git_revision
    deployment.status = "sync_requested"


async def _follow_pull_request(project, deployment, token) -> None:
    owner, repo, base, headers = git._repository(project.github_repo_url, token)
    number = deployment.pull_request_url.removeprefix(
        f"https://github.com/{owner}/{repo}/pull/"
    )
    if not number.isdecimal():
        raise HTTPException(409, REPOSITORY_CHANGED)
    async with httpx.AsyncClient(timeout=20) as client:
        pull = await git._json(client, "GET", f"{base}/pulls/{number}", headers)
    if pull.get("merged"):
        deployment.git_revision = git._sha(pull.get("merge_commit_sha"))
        deployment.status = "awaiting_sync"
    elif pull.get("state") == "closed":
        deployment.status = "closed"


async def _compare(project, requested: str, current: str, token) -> str:
    """Explain why Argo CD reports another commit than the requested one."""
    if not token:
        return "not_confirmed"
    _, _, base, headers = git._repository(project.github_repo_url, token)
    async with httpx.AsyncClient(timeout=20) as client:
        comparison = await git._json(
            client,
            "GET",
            f"{base}/compare/{requested}...{git._sha(current)}",
            headers,
            params={"per_page": 1},
        )
    states = {"ahead": "superseded", "behind": "awaiting_sync"}
    return states.get(comparison.get("status"), "not_confirmed")


async def refresh(project: Project, deployment: Deployment, token: str | None) -> None:
    """Follow a change from its pull request to verified rollout evidence."""
    if deployment.status not in TRACKING_STATES:
        return
    if deployment.pull_request_url and not deployment.git_revision:
        await _follow_pull_request(project, deployment, token)
    if not deployment.git_revision:
        return
    app = await argocd_service.status(project)
    current = app.get("current_revision")
    if app.get("registered") and current and current != deployment.git_revision:
        deployment.status = await _compare(
            project, deployment.git_revision, current, token
        )
    else:
        observe_rollout(deployment, app)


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
