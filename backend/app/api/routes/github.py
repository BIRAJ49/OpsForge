import asyncio

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import error_response, success_response
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.schemas.project import GitHubPushRequest
from app.services import github_service
from app.services.argocd_service import deployable_ids
from app.services.audit_service import record_audit
from app.services.described_project_service import build_described_files
from app.services.generate_from_analysis_service import WORKFLOW_MARKER, name_owner
from app.services.ghcr_service import project_images
from app.services.integration_service import get_user_config_value, get_user_secret

router = APIRouter(tags=["github-ghcr"])
WORKFLOW_PATH = ".github/workflows/ci-cd.yml"
PUSH_RUNNING = "Another push is running"


async def _hold_project(db: Session, project: Project) -> None:
    """Reserve the project until this request ends.

    These routes wait for GitHub while they hold it, so they never also wait for the
    database: the server could not go on with the request that has to finish first. The
    lock leaves room for new rows of the project, such as a deployment started meanwhile.
    """
    free = (
        select(Project.id)
        .where(Project.id == project.id)
        .with_for_update(skip_locked=True, key_share=True)
    )
    for _ in range(5):
        if db.scalar(free):
            db.refresh(project)
            return
        await asyncio.sleep(0.2)
    raise HTTPException(409, PUSH_RUNNING)


def _is_legacy_workflow(content: str) -> bool:
    # Generated workflows of today build the real images; never swap those.
    if WORKFLOW_MARKER in content:
        return False
    return (
        "secrets.GHCR_USERNAME" in content
        or "secrets.GHCR_TOKEN" in content
        or "run backend tests here" in content
        or "docker build -t" in content
        and " ." in content
    )


def _upgrade_legacy_workflow(
    project, files: list[GeneratedFile], github_username: str | None
) -> None:
    for file in files:
        if file.file_path == WORKFLOW_PATH and _is_legacy_workflow(file.content):
            [workflow] = build_described_files(
                project, github_username, selected_file_paths=[WORKFLOW_PATH]
            )
            file.content = workflow["content"]


@router.post("/projects/{project_id}/github/create-repo")
async def create_repo(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    await _hold_project(db, project)
    project.github_repo_url, _ = github_service.project_repository(db, project)
    github_username = get_user_config_value(db, "github", current_user, "login")
    result = await github_service.create_repo(
        project, get_user_secret(db, "github", current_user), github_username
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitHub repo creation",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
    return success_response("GitHub repository creation requested", result)


@router.get("/projects/{project_id}/github/push-target")
def push_target(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    repo_url, branch = github_service.project_repository(db, project)
    file_count = db.scalar(
        select(func.count(GeneratedFile.id)).where(
            GeneratedFile.project_id == project.id
        )
    )
    return success_response(
        "Project push target loaded",
        {
            "github_repo_url": repo_url,
            "branch_name": branch,
            "project_name": project.name,
            "environment": project.environment.value,
            "file_count": file_count,
            "can_deploy": bool(deployable_ids(db, [project.id])),
        },
    )


@router.get(
    "/projects/{project_id}/github/branches",
    responses={
        400: {"description": "Invalid GitHub repository URL"},
        404: {"description": "GitHub repository branches are unavailable"},
        409: {
            "description": "GitHub repository or connection is missing or mismatched"
        },
    },
)
async def push_branches(
    project_id: int,
    github_repo_url: str | None = Query(default=None, max_length=500),
    page: int = Query(default=1, ge=1),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    linked_url, _ = github_service.project_repository(db, project)
    repo_url = github_service.resolve_push_repository(linked_url, github_repo_url)
    token = get_user_secret(db, "github", current_user)
    release_connection(db)
    result = await github_service.list_branches(repo_url, token, page)
    return success_response("Repository branches loaded", result)


@router.post(
    "/projects/{project_id}/github/push-generated-files",
    responses={
        400: {
            "description": "Invalid GitHub repository URL or missing branch selection"
        },
        404: {"description": "GitHub branch not found"},
        409: {
            "description": "GitHub connection, generated files, or repository conflict"
        },
    },
)
async def push_files(
    project_id: int,
    request: Request,
    payload: GitHubPushRequest | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    token = get_user_secret(db, "github", current_user)
    if not token:
        raise HTTPException(409, github_service.GITHUB_CONNECT_MESSAGE)
    await _hold_project(db, project)
    files = list(
        db.scalars(select(GeneratedFile).where(GeneratedFile.project_id == project.id))
    )
    if not files:
        return error_response(
            "Generate project files before pushing.", "GITHUB_NO_GENERATED_FILES", 409
        )

    linked_url, _ = github_service.project_repository(db, project)
    repo_url = github_service.resolve_push_repository(
        linked_url, payload.github_repo_url if payload else None
    )
    if not payload or not (payload.branch_name or "").strip():
        raise HTTPException(400, "GitHub branch selection is required")

    github_username = get_user_config_value(db, "github", current_user, "login")
    _upgrade_legacy_workflow(project, files, github_username)
    name_owner(project, files, repo_url, github_username)
    result = await github_service.push_files(
        repo_url,
        files,
        token,
        payload.branch_name,
        new_branch_name=payload.new_branch_name,
    )
    project.github_repo_url = result["repo_url"]
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitHub file push",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
    return success_response("Project files pushed to GitHub", result)


@router.post("/projects/{project_id}/github/create-gitops-repo")
async def create_gitops_repo(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    await _hold_project(db, project)
    github_username = get_user_config_value(db, "github", current_user, "login")
    result = await github_service.create_gitops_repo(
        get_user_secret(db, "github", current_user), github_username
    )
    if result.get("url"):
        project.gitops_repo_url = result["url"]
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitOps repo creation",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
    return success_response("GitOps repository creation requested", result)


@router.get("/projects/{project_id}/images")
def images(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response("Project images loaded", project_images(project))
