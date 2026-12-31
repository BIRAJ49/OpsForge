"""Save the files of a project that was described instead of uploaded."""

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.services.described_project_service import build_described_files
from app.services.generate_from_analysis_service import require_template
from app.services.project_analyzer_service import latest_analysis


def build_file_options(
    project: Project, github_username: str | None = None
) -> list[dict[str, str]]:
    return [
        {key: file_spec[key] for key in ("file_name", "file_path", "file_type")}
        for file_spec in build_described_files(
            project, github_username, everything=True
        )
    ]


class UnsupportedGeneratedFile(ValueError):
    pass


def generate_files(
    db: Session,
    project: Project,
    github_username: str | None = None,
    selected_file_paths: list[str] | None = None,
) -> list[GeneratedFile]:
    analysis = latest_analysis(db, project.id)
    if analysis is not None:
        # A repository that OpsForge read says more than the description of the project.
        require_template(analysis)
    specs = build_described_files(project, github_username, selected_file_paths)
    if selected_file_paths is not None:
        selected = set(selected_file_paths)
        available = {
            option["file_path"]
            for option in build_file_options(project, github_username)
        }
        unsupported = selected - available
        if unsupported:
            raise UnsupportedGeneratedFile("Unsupported generated file")

    db.execute(delete(GeneratedFile).where(GeneratedFile.project_id == project.id))
    files = [GeneratedFile(project_id=project.id, **file_spec) for file_spec in specs]
    db.add_all(files)
    db.flush()
    return files
