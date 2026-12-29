from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, project_for_user, request_meta
from app.core.response import success_response
from app.models.download import Download
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.schemas.generated_file import (
    GeneratedFileOptionOut,
    GeneratedFileOut,
    GenerateFilesRequest,
)
from app.services.audit_service import record_audit
from app.services.generator_service import (
    UnsupportedGeneratedFile,
    build_file_options,
    generate_files,
)
from app.services.integration_service import get_user_config_value
from app.services.pdf_service import Block, build_pdf

router = APIRouter(tags=["generated-files"])


def _tools_for(project: Project) -> list[str]:
    base = ["Docker", "GitHub Actions", "README"]
    if project.deployment_type.value in {"kubernetes", "helm", "gitops"}:
        base.extend(["Kubernetes", "Helm", "Argo CD"])
    if project.deployment_type.value == "docker":
        base.append("Docker Compose")
    if project.security_scan_enabled:
        base.append("Trivy")
    if project.monitoring_enabled:
        base.append("Monitoring")
    if project.auto_healing_enabled:
        base.append("Self-Healing Rules")
    return list(dict.fromkeys(base))


def _features_for(project: Project) -> list[str]:
    description = (project.description or "").lower()

    def has(*words: str) -> bool:
        return any(word in description for word in words)

    features = [
        has("auth", "login", "user")
        and "User authentication and account-aware project workflows",
        has("api", "backend", "fastapi", "node", "django")
        and "Backend API service with environment-based configuration",
        has("frontend", "react", "dashboard", "ui")
        and "Frontend application shell ready for deployment",
        has("postgres", "database", "sql")
        and "PostgreSQL database configuration with secure placeholders",
        has("redis", "cache", "queue") and "Redis cache or queue service wiring",
        has("docker", "container", "compose")
        and "Containerized local runtime with Docker files",
        has("kubernetes", "k8s", "helm", "ingress")
        and "Kubernetes manifests and ingress-ready service routing",
        has("monitoring", "prometheus", "grafana", "metrics")
        and "Monitoring-ready configuration and operational checks",
        has("security", "trivy", "scan", "secrets")
        and "Security scanning and secret placeholder handling",
        has("github", "ci", "cd", "pipeline", "workflow")
        and "GitHub Actions workflow for validation and release automation",
        has("aws", "terraform", "ec2", "vpc", "iam")
        and "AWS infrastructure placeholders for Terraform-based provisioning",
        has("self healing", "self-healing", "auto heal", "auto-heal", "rollback")
        and "Self-healing hooks, rollback flow, and incident response notes",
    ]
    cleaned = [feature for feature in features if feature]
    return cleaned or [
        "Application runtime scaffold based on the project description",
        "Deployment-ready DevOps files with secure placeholder values",
        "Step-by-step implementation plan from local development to release",
    ]


def _result_for(project: Project, files: list[GeneratedFile]) -> dict:
    title = project.name.replace("-", " ").title()
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "title": title,
            "project_type": project.deployment_type.value,
            "difficulty": "Intermediate",
            "created_at": project.created_at,
        },
        "title": title,
        "projectType": project.deployment_type.value.title(),
        "difficulty": "Intermediate",
        "requirement": project.description
        or "Generated from OpsForge project settings.",
        "overview": project.description
        or f"A production-style DevOps project for {project.name}.",
        "features": _features_for(project),
        "architecture": "The project separates application runtime, infrastructure manifests, CI/CD automation, GitOps deployment state, and operational documentation.",
        "tools": _tools_for(project),
        "steps": [
            "Review generated application and infrastructure files.",
            "Configure required secrets and environment values.",
            "Push generated files to the source repository.",
            "Run CI/CD to build and publish the container image.",
            "Deploy through Kubernetes or GitOps and verify health signals.",
        ],
        "folderStructure": sorted(
            {
                file.file_path.split("/")[0] + "/"
                if "/" in file.file_path
                else file.file_path
                for file in files
            }
        ),
        "files": {file.file_path or file.file_name: file.content for file in files},
    }


@router.get("/projects/{project_id}/generate/options")
def generate_options(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    options = build_file_options(
        project, get_user_config_value(db, "github", current_user, "login")
    )
    return success_response(
        "Generated file options loaded",
        [GeneratedFileOptionOut(**option).model_dump() for option in options],
    )


@router.post("/projects/{project_id}/generate")
def generate(
    project_id: int,
    request: Request,
    payload: GenerateFilesRequest | None = None,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    selected_file_paths = (payload or GenerateFilesRequest()).selected_file_paths
    if selected_file_paths is not None and not selected_file_paths:
        raise HTTPException(
            status_code=400, detail="Select at least one file to generate"
        )
    try:
        files = generate_files(
            db,
            project,
            get_user_config_value(db, "github", current_user, "login"),
            selected_file_paths,
        )
    except UnsupportedGeneratedFile as exc:
        raise HTTPException(
            status_code=400, detail="Unsupported generated file"
        ) from exc
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="File generation",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "DevOps files generated successfully",
        [
            GeneratedFileOut.model_validate(file).model_dump(exclude={"content"})
            for file in files
        ],
    )


@router.get("/projects/{project_id}/generated-files")
def project_files(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project_for_user(project_id, db, current_user)
    files = db.scalars(
        select(GeneratedFile)
        .where(GeneratedFile.project_id == project_id)
        .order_by(GeneratedFile.file_path)
    ).all()
    return success_response(
        "Generated files loaded",
        [
            GeneratedFileOut.model_validate(file).model_dump(exclude={"content"})
            for file in files
        ],
    )


@router.get("/projects/{project_id}/result")
def project_result(
    project_id: int,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    files = _project_files(db, project.id, current_user)
    db.commit()
    return success_response(
        "Generated project result loaded", _result_for(project, list(files))
    )


@router.get("/generated-files/{file_id}")
def get_file(
    file_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    file = db.get(GeneratedFile, file_id)
    if not file:
        raise HTTPException(status_code=404, detail="Generated file not found")
    project_for_user(file.project_id, db, current_user)
    return success_response(
        "Generated file loaded", GeneratedFileOut.model_validate(file).model_dump()
    )


@router.get("/generated-files/{file_id}/download")
def download_file(
    file_id: int, db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    file = db.get(GeneratedFile, file_id)
    if not file:
        raise HTTPException(status_code=404, detail="Generated file not found")
    project_for_user(file.project_id, db, current_user)
    return Response(
        content=file.content,
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{file.file_name}"'},
    )


def _project_files(db: Session, project_id: int, current_user=None):
    files = db.scalars(
        select(GeneratedFile)
        .where(GeneratedFile.project_id == project_id)
        .order_by(GeneratedFile.file_path)
    ).all()
    if not files:
        project = db.get(Project, project_id)
        if project:
            github_username = (
                get_user_config_value(db, "github", current_user, "login")
                if current_user
                else None
            )
            files = generate_files(db, project, github_username)
    return files


def _record_download(
    db: Session, project: Project, current_user, request: Request, format_: str
) -> None:
    ip, ua = request_meta(request)
    db.add(
        Download(
            user_id=current_user.id,
            project_id=project.id,
            format=format_,
            ip_address=ip,
            user_agent=ua,
        )
    )


@router.get("/projects/{project_id}/download/zip")
def download_project_zip(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    files = _project_files(db, project.id, current_user)
    archive = BytesIO()
    with ZipFile(archive, "w", ZIP_DEFLATED) as zip_file:
        for file in files:
            zip_file.writestr(file.file_path or file.file_name, file.content)
    ip, ua = request_meta(request)
    _record_download(db, project, current_user, request, "zip")
    record_audit(
        db,
        user_id=current_user.id,
        action="Project ZIP download",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    archive.seek(0)
    return Response(
        content=archive.read(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{project.name}.zip"'},
    )


def _plan_for(project: Project, result: dict) -> list[Block]:
    """Everything the result page tells about a project, and the names of its files."""

    def paragraphs(value: str) -> list[Block]:
        return [Block(line) for line in value.splitlines() if line.strip()]

    chapters = {
        "Features": [Block(feature, mark="•") for feature in result["features"]],
        "Architecture": paragraphs(result["architecture"]),
        "Tools": paragraphs(", ".join(result["tools"])),
        "Steps": [
            Block(step, mark=f"{number}.")
            for number, step in enumerate(result["steps"], start=1)
        ],
        "Files": [Block(path, "code") for path in result["files"]],
    }
    blocks = [
        Block(result["title"], "title"),
        *paragraphs(result["requirement"]),
        Block(f"Stack: {project.stack}"),
        Block(f"Deployment: {project.deployment_type.value}"),
        Block(f"Environment: {project.environment.value}"),
    ]
    for heading, content in chapters.items():
        if content:
            blocks += [Block(heading, "heading"), *content]
    return blocks


@router.get("/projects/{project_id}/download/pdf")
def download_project_pdf(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    files = _project_files(db, project.id, current_user)
    result = _result_for(project, files)
    ip, ua = request_meta(request)
    _record_download(db, project, current_user, request, "pdf")
    record_audit(
        db,
        user_id=current_user.id,
        action="Project PDF download",
        resource_type="project",
        resource_id=project.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return Response(
        content=build_pdf(result["title"], _plan_for(project, result)),
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{project.name}.pdf"'},
    )
