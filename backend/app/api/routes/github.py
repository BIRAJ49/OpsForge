from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import error_response, success_response
from app.models.generated_file import GeneratedFile
from app.schemas.project import GitHubPushRequest
from app.services import github_service
from app.services.audit_service import record_audit
from app.services.generate_from_analysis_service import (
    WORKFLOW_MARKER,
    image_repositories,
)
from app.services.generator_service import build_files
from app.services.ghcr_service import project_images
from app.services.integration_service import get_user_config_value, get_user_secret

router = APIRouter(tags=["github-ghcr"])


def _upgrade_legacy_workflow(
    project, files: list[GeneratedFile], github_username: str | None
) -> None:
    current_workflow = next(
        (
            spec["content"]
            for spec in build_files(project, github_username)
            if spec["file_path"] == ".github/workflows/ci-cd.yml"
        ),
        None,
    )
    if not current_workflow:
        return
    for file in files:
        if file.file_path != ".github/workflows/ci-cd.yml":
            continue
        # Analysis-generated workflows build the real images; never swap them for the starter.
        if WORKFLOW_MARKER in file.content:
            continue
        legacy_manual_workflow = (
            "secrets.GHCR_USERNAME" in file.content
            or "secrets.GHCR_TOKEN" in file.content
            or "run backend tests here" in file.content
            or "docker build -t" in file.content
            and " ." in file.content
        )
        if legacy_manual_workflow:
            file.content = current_workflow


@router.post("/projects/{project_id}/github/create-repo")
async def create_repo(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    db.refresh(project, with_for_update=True)
    project.github_repo_url, _ = github_service.project_repository(db, project)
    github_username = get_user_config_value(db, "github", current_user, "login")
    result = await github_service.create_repo(
        db, project, get_user_secret(db, "github", current_user), github_username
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
    result = await github_service.list_branches(
        repo_url, get_user_secret(db, "github", current_user), page
    )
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
    db.refresh(project, with_for_update=True)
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


@router.post(
    "/projects/{project_id}/github/update-gitops-image",
    responses={
        400: {"description": "Invalid image tag"},
        404: {"description": "GitHub branch or generated manifests not found"},
        409: {"description": "GitHub connection, repository, or branch conflict"},
    },
)
async def update_gitops_image(
    project_id: int,
    request: Request,
    image_tag: str = Query(min_length=1, max_length=128),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    repo_url, _ = github_service.project_repository(db, project)
    result = await github_service.update_gitops_image(
        repo_url,
        image_repositories(
            project, get_user_config_value(db, "github", current_user, "login")
        ),
        image_tag,
        get_user_secret(db, "github", current_user),
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="GitOps image update",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
        status=result["status"],
    )
    db.commit()
    return success_response("GitOps image tag updated", result)


@router.get("/projects/{project_id}/images")
def images(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response("Project images loaded", project_images(project))
