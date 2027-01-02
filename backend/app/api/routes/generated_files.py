import re
from io import BytesIO
from urllib.parse import quote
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
from app.services.described_project_service import included
from app.services.generator_service import (
    UnsupportedGeneratedFile,
    build_file_options,
    generate_files,
)
from app.services.integration_service import get_user_config_value
from app.services.pdf_service import Block, build_pdf
from app.services.project_analyzer_service import latest_analysis

router = APIRouter(tags=["generated-files"])


TOOLS = {
    "Dockerfile": "Docker",
    "docker-compose.yml": "Docker Compose",
    ".github/": "GitHub Actions",
    "README.md": "README",
    "k8s/": "Kubernetes",
    "helm/": "Helm",
    "argocd/": "Argo CD",
    "terraform/": "Terraform",
    "security/": "Trivy",
}
CLUSTER_FOLDERS = ("k8s/", "helm/")
NO_FILES = {409: {"description": "The files of the project were not generated yet"}}


def _tools_for(project: Project, paths: list[str]) -> list[str]:
    tools = included(paths, TOOLS)
    if project.monitoring_enabled:
        tools.append("Monitoring")
    if project.auto_healing_enabled:
        tools.append("Self-Healing Rules")
    return tools


def _steps_for(paths: list[str]) -> list[str]:
    steps = [
        "Review generated application and infrastructure files.",
        "Configure required secrets and environment values.",
        "Push generated files to the source repository.",
    ]
    if any(path.startswith(".github/") for path in paths):
        steps.append("Run CI/CD to build and publish the container image.")
    if any(path.startswith(CLUSTER_FOLDERS) for path in paths):
        steps.append("Deploy through Kubernetes or GitOps and verify health signals.")
    return steps


def _result_for(project: Project, files: list[GeneratedFile]) -> dict:
    title = project.name.replace("-", " ").title()
    contents = {file.file_path or file.file_name: file.content for file in files}
    paths = list(contents)
    return {
        "project": {
            "id": project.id,
            "name": project.name,
            "title": title,
            "project_type": project.deployment_type.value,
            "difficulty": project.depth,
            "created_at": project.created_at,
        },
        "title": title,
        "projectType": project.deployment_type.value.title(),
        "difficulty": project.depth,
        "requirement": project.description
        or "Generated from OpsForge project settings.",
        "overview": project.description
        or f"A production-style DevOps project for {project.name}.",
        "features": included(paths),
        "architecture": "The application code, the files that run it and the files that deploy it are kept apart, so each can change on its own.",
        "tools": _tools_for(project, paths),
        "steps": _steps_for(paths),
        "folderStructure": sorted(
            {path.split("/")[0] + "/" if "/" in path else path for path in paths}
        ),
        "files": contents,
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
        headers=_attachment(file.file_name),
    )


def _attachment(name: str, kind: str = "") -> dict[str, str]:
    """A header can only hold plain letters, so the real name comes along encoded."""
    plain = re.sub(r"[^\w.]+", "-", name, flags=re.ASCII)
    if not re.search(r"[^\W_]", plain, re.ASCII):
        plain = "project"
    value = f'attachment; filename="{plain}{kind}"'
    if plain != name:
        value += f"; filename*=UTF-8''{quote(name + kind, safe='')}"
    return {"Content-Disposition": value}


def _project_files(db: Session, project_id: int, current_user=None):
    """The saved files. Those of a described project are made when there are none."""
    files = db.scalars(
        select(GeneratedFile)
        .where(GeneratedFile.project_id == project_id)
        .order_by(GeneratedFile.file_path)
    ).all()
    # What a repository needs comes from its analysis, when somebody has chosen it.
    if not files and not latest_analysis(db, project_id):
        project = db.get(Project, project_id)
        if project:
            github_username = (
                get_user_config_value(db, "github", current_user, "login")
                if current_user
                else None
            )
            files = generate_files(db, project, github_username)
    return files


def _files_to_download(db: Session, project_id: int, current_user):
    files = _project_files(db, project_id, current_user)
    if not files:
        raise HTTPException(status_code=409, detail="Project has no files yet")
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


@router.get("/projects/{project_id}/download/zip", responses=NO_FILES)
def download_project_zip(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    files = _files_to_download(db, project.id, current_user)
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
        headers=_attachment(project.name, ".zip"),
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


@router.get("/projects/{project_id}/download/pdf", responses=NO_FILES)
def download_project_pdf(
    project_id: int,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    project = project_for_user(project_id, db, current_user)
    files = _files_to_download(db, project.id, current_user)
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
        headers=_attachment(project.name, ".pdf"),
    )
