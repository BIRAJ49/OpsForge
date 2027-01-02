from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db, release_connection
from app.core.permissions import (
    count_for_user,
    get_current_user,
    project_for_user,
    request_meta,
    user_rate_limit,
)
from app.core.exceptions import PUBLIC_ERRORS, UPLOAD_ERRORS
from app.core.logging import log_failure
from app.core.places import Places
from app.core.response import error_response, success_response
from app.models.project import AppType, DeploymentType, Environment, Project
from app.models.project_analysis import (
    AnalysisFileSummary,
    ProjectAnalysis,
    UploadedProject,
    UploadStatus,
    UploadType,
)
from app.schemas.generated_file import GeneratedFileOptionOut, GeneratedFileOut
from app.schemas.project_analysis import (
    AnalysisFileSummaryOut,
    AnalyzeGithubRequest,
    GenerateFromAnalysisRequest,
    GithubImportRequest,
    ProjectAnalysisOut,
    ProjectProfileUpdateRequest,
    RegenerateFileRequest,
    UploadedProjectOut,
)
from app.services.audit_service import record_audit
from app.services.generate_from_analysis_service import (
    build_analysis_files,
    generate_from_analysis,
    regenerate_one_file,
)
from app.services.github_repo_analyzer_service import (
    BRANCH_INVALID,
    BRANCH_NOT_FOUND,
    GITHUB_BUSY,
    clone_github_repo,
)
from app.services.github_service import project_repository
from app.services.integration_service import get_user_config_value, get_user_secret
from app.services.project_analyzer_service import (
    Findings,
    latest_analysis,
    read_code,
    save_analysis,
)
from app.services.project_service import create_project, repeated_project, stack_text
from app.services.setup_values import setup_problem
from app.services.upload_service import (
    cleanup_upload_path,
    extract_zip_upload,
    shown_name,
)
from app.schemas.project import ProjectCreate
from app.schemas.request_input import NO_NUL, Description

router = APIRouter(prefix="/projects", tags=["project-analysis"])
# Reading a whole code base is the most work a request can ask for.
READS_CODE = [Depends(user_rate_limit("project-analysis", 20, 600))]
# Each one can have a folder of 50 MB and a program with 300 MB of memory.
ANALYSES = Places(2, wait_seconds=15, busy="Another analysis is running")
IMPORT_FAILED = "GITHUB_IMPORT_FAILED"
IMPORT_FAILED_MESSAGE = "GitHub import failed"
IMPORT_ERRORS = {
    BRANCH_NOT_FOUND: "GITHUB_IMPORT_BRANCH_NOT_FOUND",
    BRANCH_INVALID: "GITHUB_BRANCH_INVALID",
}


def _read_repository(db: Session, user, address: str, branch: str | None) -> Findings:
    """Fetch a repository from GitHub and read it, without waiting for the database."""
    token = get_user_secret(db, "github", user)
    if not token:
        # GitHub counts those of all people together, and allows 60 in an hour.
        count_for_user(user, "github-without-account", 10, 60 * 60, GITHUB_BUSY)
    release_connection(db)
    root = None
    try:
        with ANALYSES.one_for(user.id):
            root = clone_github_repo(address, branch, token)
            return read_code(root)
    finally:
        if root:
            cleanup_upload_path(root)


def _import_problem(exc: HTTPException) -> JSONResponse:
    code, message = PUBLIC_ERRORS.get(
        (exc.status_code, exc.detail), (IMPORT_FAILED, IMPORT_FAILED_MESSAGE)
    )
    # Some of them mean something else when files are pushed.
    return error_response(message, IMPORT_ERRORS.get(exc.detail, code), exc.status_code)


def _analyzed(project: Project, analysis: ProjectAnalysis) -> dict:
    return {
        "project": {"id": project.id, "name": project.name},
        "analysis": ProjectAnalysisOut.model_validate(analysis).model_dump(),
    }


def _again(db: Session, project: Project) -> JSONResponse:
    """The answer to a request that was sent twice."""
    return success_response(
        "Project was analyzed before",
        _analyzed(project, latest_analysis(db, project.id)),
    )


@router.post("/upload", dependencies=READS_CODE)
def upload_project(
    request: Request,
    project_name: str = Form(..., min_length=2, max_length=120, pattern=NO_NUL),
    description: Description | None = Form(None, pattern=NO_NUL),
    upload_type: str = Form("zip", max_length=20, pattern=NO_NUL),
    branch_name: str = Form("main", max_length=255, pattern=NO_NUL),
    environment: Environment = Form(Environment.dev),
    deployment_type: DeploymentType = Form(DeploymentType.gitops),
    monitoring_enabled: bool = Form(True),
    security_scan_enabled: bool = Form(True),
    gitops_enabled: bool = Form(True),
    auto_healing_enabled: bool = Form(False),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    if upload_type != "zip":
        return error_response("Invalid upload type", "INVALID_UPLOAD", 400)
    details = ProjectCreate(
        name=project_name,
        description=description,
        app_type=AppType.fullstack,
        deployment_type=deployment_type,
        environment=environment,
        monitoring_enabled=monitoring_enabled,
        security_scan_enabled=security_scan_enabled,
        auto_healing_enabled=auto_healing_enabled,
    )
    release_connection(db)
    root: Path | None = None
    try:
        with ANALYSES.one_for(current_user.id):
            root, meta = extract_zip_upload(file)
            findings = read_code(root)
        source = {"original_filename": shown_name(file.filename), **meta}
        repeated = repeated_project(db, details, current_user, **source)
        if repeated:
            return _again(db, repeated)
        project = create_project(db, details, current_user)
        project.stack = stack_text(findings.data["detected_stack"])
        upload = UploadedProject(
            project_id=project.id,
            owner_id=current_user.id,
            upload_type=UploadType.zip,
            branch_name=branch_name,
            **source,
            status=UploadStatus.analyzed,
        )
        db.add(upload)
        analysis = save_analysis(db, project.id, current_user.id, findings)
        ip, ua = request_meta(request)
        record_audit(
            db,
            user_id=current_user.id,
            action="Project uploaded",
            resource_type="project",
            resource_id=project.id,
            ip_address=ip,
            user_agent=ua,
        )
        record_audit(
            db,
            user_id=current_user.id,
            action="Project analysis completed",
            resource_type="project",
            resource_id=project.id,
            ip_address=ip,
            user_agent=ua,
        )
        db.commit()
        return success_response(
            "Project analyzed successfully",
            {
                **_analyzed(project, analysis),
                "upload": UploadedProjectOut.model_validate(upload).model_dump(),
            },
            201,
        )
    except HTTPException as exc:
        # Nothing was read, so there is no project to keep either.
        db.rollback()
        message = "Invalid upload" if exc.status_code < 500 else "Analysis unavailable"
        if exc.detail == "ZIP path traversal is not allowed":
            message = "ZIP path traversal is not allowed"
        code = "INVALID_UPLOAD" if exc.status_code < 500 else "ANALYSIS_FAILED"
        code, message = UPLOAD_ERRORS.get(
            (exc.status_code, exc.detail), (code, message)
        )
        return error_response(message, code, exc.status_code)
    except Exception as exc:
        db.rollback()
        log_failure("Project analysis failed", exc)
        return error_response("Analysis failed", "ANALYSIS_FAILED", 500)
    finally:
        if root:
            cleanup_upload_path(root)


@router.get("/{project_id}/upload-status")
def upload_status(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    upload = db.scalar(
        select(UploadedProject)
        .where(UploadedProject.project_id == project_id)
        .order_by(UploadedProject.created_at.desc())
    )
    if not upload:
        raise HTTPException(status_code=404, detail="Upload not found")
    return success_response(
        "Upload status loaded", UploadedProjectOut.model_validate(upload).model_dump()
    )


@router.post("/import-from-github", dependencies=READS_CODE)
def import_from_github(
    payload: GithubImportRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    details = ProjectCreate(
        name=payload.project_name,
        description=payload.description,
        app_type=AppType.fullstack,
        deployment_type=payload.deployment_type,
        environment=payload.environment,
        monitoring_enabled=payload.monitoring_enabled,
        security_scan_enabled=payload.security_scan_enabled,
        auto_healing_enabled=payload.auto_healing_enabled,
    )
    source = {
        "github_repo_url": payload.github_repo_url,
        "branch_name": payload.branch_name,
    }
    repeated = repeated_project(db, details, current_user, **source)
    if repeated:
        return _again(db, repeated)
    try:
        findings = _read_repository(db, current_user, *source.values())
        project = create_project(db, details, current_user)
        project.github_repo_url = payload.github_repo_url
        project.stack = stack_text(findings.data["detected_stack"])
        upload = UploadedProject(
            project_id=project.id,
            owner_id=current_user.id,
            upload_type=UploadType.github,
            **source,
            file_count=findings.data.get("file_count", 0),
            total_size=findings.data.get("total_size", 0),
            status=UploadStatus.analyzed,
        )
        db.add(upload)
        analysis = save_analysis(db, project.id, current_user.id, findings)
        ip, ua = request_meta(request)
        record_audit(
            db,
            user_id=current_user.id,
            action="GitHub repo imported",
            resource_type="project",
            resource_id=project.id,
            ip_address=ip,
            user_agent=ua,
        )
        db.commit()
        return success_response(
            "GitHub repo analyzed successfully",
            _analyzed(project, analysis),
            201,
        )
    except HTTPException as exc:
        db.rollback()
        return _import_problem(exc)
    except Exception as exc:
        db.rollback()
        log_failure(IMPORT_FAILED_MESSAGE, exc)
        return error_response(IMPORT_FAILED_MESSAGE, IMPORT_FAILED, 500)


@router.post("/{project_id}/analyze-github-repo", dependencies=READS_CODE)
def analyze_github_repo(
    project_id: int,
    payload: AnalyzeGithubRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    """Read the repository of a project again, for example after its code has changed."""
    project = project_for_user(project_id, db, current_user)
    known_url, known_branch = project_repository(db, project)
    repo_url = payload.github_repo_url or known_url
    if not repo_url:
        return error_response(
            "GitHub repo URL is required", "GITHUB_REPO_REQUIRED", 400
        )
    branch = payload.branch_name or known_branch
    try:
        findings = _read_repository(db, current_user, repo_url, branch)
        # It may have been deleted in the meantime.
        db.expire(project)
        project = project_for_user(project_id, db, current_user)
        project.stack = stack_text(findings.data["detected_stack"])
        analysis = save_analysis(db, project.id, current_user.id, findings)
        ip, ua = request_meta(request)
        record_audit(
            db,
            user_id=current_user.id,
            action="Project analysis completed",
            resource_type="project",
            resource_id=project.id,
            ip_address=ip,
            user_agent=ua,
        )
        db.commit()
        return success_response(
            "Project analyzed successfully",
            ProjectAnalysisOut.model_validate(analysis).model_dump(),
        )
    except HTTPException as exc:
        db.rollback()
        return _import_problem(exc)


@router.post("/{project_id}/analyze")
def analyze_existing_project(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        return error_response(
            "No uploaded source is available for analysis", "NO_UPLOAD_SOURCE", 400
        )
    return success_response(
        "Project analysis loaded",
        ProjectAnalysisOut.model_validate(analysis).model_dump(),
    )


@router.get("/{project_id}/analysis")
def get_analysis(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Project analysis not found")
    return success_response(
        "Project analysis loaded",
        ProjectAnalysisOut.model_validate(analysis).model_dump(),
    )


@router.put("/{project_id}/analysis/profile")
def update_analysis_profile(
    project_id: int,
    payload: ProjectProfileUpdateRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        return error_response("Project analysis not found", "ANALYSIS_NOT_FOUND", 404)
    problem = setup_problem(payload.project_profile)
    if problem:
        return error_response("This setup is not supported", problem, 400)
    analysis.analysis_json = {
        **(analysis.analysis_json or {}),
        "project_profile": payload.project_profile,
    }
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Project profile update",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    db.refresh(analysis)
    return success_response(
        "Project profile updated",
        ProjectAnalysisOut.model_validate(analysis).model_dump(),
    )


@router.get("/{project_id}/analysis/files")
def get_analysis_files(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Project analysis not found")
    files = db.scalars(
        select(AnalysisFileSummary)
        .where(AnalysisFileSummary.analysis_id == analysis.id)
        .order_by(AnalysisFileSummary.file_path)
    ).all()
    return success_response(
        "Analysis file summaries loaded",
        [AnalysisFileSummaryOut.model_validate(item).model_dump() for item in files],
    )


@router.get("/{project_id}/analysis/generate/options")
def get_analysis_generation_options(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Project analysis not found")
    specs = build_analysis_files(
        project,
        analysis,
        {},
        get_user_config_value(db, "github", current_user, "login"),
    )
    return success_response(
        "Analysis generation options loaded",
        [
            GeneratedFileOptionOut(
                **{key: spec[key] for key in ("file_name", "file_path", "file_type")}
            ).model_dump()
            for spec in specs
        ],
    )


@router.post("/{project_id}/generate-from-analysis")
def generate_files_from_analysis(
    project_id: int,
    request: Request,
    payload: GenerateFromAnalysisRequest | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        return error_response("Project analysis not found", "ANALYSIS_NOT_FOUND", 404)
    options = (payload or GenerateFromAnalysisRequest()).model_dump()
    selected_file_paths = options.get("selected_file_paths")
    if selected_file_paths is not None and not selected_file_paths:
        return error_response(
            "Select at least one file to generate", "NO_FILES_SELECTED", 400
        )
    if options.get("project_profile"):
        analysis.analysis_json = {
            **(analysis.analysis_json or {}),
            "project_profile": options["project_profile"],
        }
    files = generate_from_analysis(
        db,
        project,
        analysis,
        options,
        get_user_config_value(db, "github", current_user, "login"),
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="DevOps files generated from analysis",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "DevOps files generated from analysis",
        [
            GeneratedFileOut.model_validate(file).model_dump(exclude={"content"})
            for file in files
        ],
    )


@router.post("/{project_id}/regenerate-file")
def regenerate_file(
    project_id: int,
    payload: RegenerateFileRequest,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    analysis = latest_analysis(db, project_id)
    if not analysis:
        return error_response("Project analysis not found", "ANALYSIS_NOT_FOUND", 404)
    try:
        file = regenerate_one_file(
            db,
            project,
            analysis,
            payload.file_path,
            get_user_config_value(db, "github", current_user, "login"),
        )
    except ValueError:
        return error_response("Unsupported generated file", "UNSUPPORTED_FILE", 400)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="Generated file regenerated",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Generated file regenerated", GeneratedFileOut.model_validate(file).model_dump()
    )
