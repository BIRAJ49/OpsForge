from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import error_response, success_response
from app.models.generated_file import GeneratedFile
from app.schemas.project import GitHubPushRequest
from app.services import github_service
from app.services.audit_service import record_audit
from app.services.generator_service import build_files
from app.services.ghcr_service import project_images
from app.services.github_repo_analyzer_service import github_repo_parts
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
    return success_response(
        "Project push target loaded",
        {"github_repo_url": repo_url, "branch_name": branch},
    )


@router.post("/projects/{project_id}/github/push-generated-files")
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
        raise HTTPException(409, "Connect GitHub to continue")
    db.refresh(project, with_for_update=True)
    files = list(
        db.scalars(select(GeneratedFile).where(GeneratedFile.project_id == project.id))
    )
    if not files:
        return error_response(
            "Generate project files before pushing.", "GITHUB_NO_GENERATED_FILES", 409
        )

    repo_url, branch = github_service.project_repository(db, project)
    requested_url = (payload.github_repo_url or "").strip() if payload else ""
    if not repo_url and not requested_url:
        return error_response(
            "Link an existing GitHub repository to push these files.",
            "GITHUB_REPO_REQUIRED",
            409,
        )
    if requested_url:
        try:
            requested = github_repo_parts(requested_url)
        except HTTPException:
            return error_response(
                "Enter a GitHub repository URL such as https://github.com/owner/repo.",
                "GITHUB_REPO_INVALID",
            )
        if repo_url and github_repo_parts(repo_url.lower()) != tuple(
            part.lower() for part in requested
        ):
            return error_response(
                "This project is already linked to a different repository.",
                "GITHUB_REPO_MISMATCH",
                409,
            )

    github_username = get_user_config_value(db, "github", current_user, "login")
    _upgrade_legacy_workflow(project, files, github_username)
    selected_branch = branch or None
    if payload and payload.branch_name is not None:
        selected_branch = payload.branch_name
    result = await github_service.push_files(
        repo_url or requested_url,
        files,
        token,
        selected_branch,
        new_branch_name=payload.new_branch_name if payload else None,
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


@router.post("/projects/{project_id}/github/update-gitops-image")
async def update_gitops_image(
    project_id: int,
    image_tag: str = "latest",
    request: Request = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    result = await github_service.update_gitops_image(
        project, image_tag, get_user_secret(db, "github", current_user)
    )
    db.commit()
    return success_response("GitOps image update requested", result)


@router.get("/projects/{project_id}/images")
def images(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    return success_response("Project images loaded", project_images(project))
