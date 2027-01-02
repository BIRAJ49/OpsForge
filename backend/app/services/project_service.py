from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, defer

from app.core.config import settings
from app.models.project import Project
from app.models.project_analysis import ProjectAnalysis, UploadedProject
from app.models.user import User, UserRole
from app.schemas.project import ProjectCreate, ProjectUpdate
from app.utils.file_builder import normalize_project_name
from app.services.namespace_service import is_isolated_project, new_project_namespace


# Far more than anybody has, and few enough for the disk of the server.
MOST_PROJECTS = 200
REPEATED_WITHIN = timedelta(minutes=2)


def _check_room(db: Session, user: User) -> None:
    count = select(func.count(Project.id)).where(Project.owner_id == user.id)
    if db.scalar(count) >= MOST_PROJECTS:
        raise HTTPException(409, "Project limit reached")


def repeated_project(
    db: Session, payload: ProjectCreate, user: User, **source
) -> Project | None:
    """The project that the same request made a moment ago.

    An answer can get lost on its way, and then people send everything again. `source`
    says what the upload of that project has to look like.
    """
    # The stack was replaced by the one that was found.
    wanted = payload.model_dump(exclude={"name", "stack"})
    same = (
        select(Project)
        .where(
            Project.owner_id == user.id,
            Project.name == normalize_project_name(payload.name),
            Project.created_at > datetime.now(UTC) - REPEATED_WITHIN,
            *(getattr(Project, key) == value for key, value in wanted.items()),
        )
        .order_by(Project.id.desc())
    )
    if source:
        same = same.join(Project.uploaded_projects).where(
            *(getattr(UploadedProject, key) == value for key, value in source.items())
        )
    return db.scalar(same.limit(1))


def create_project(db: Session, payload: ProjectCreate, user: User) -> Project:
    _check_room(db, user)
    slug = normalize_project_name(payload.name)
    namespace = new_project_namespace(payload.environment.value)
    data = payload.model_dump()
    data.pop("name", None)
    project = Project(
        **data,
        name=slug,
        owner_id=user.id,
        namespace=namespace,
        registry_image=settings.GHCR_IMAGE_FORMAT.replace(
            "{project-name}", slug
        ).replace("{tag}", "latest"),
    )
    db.add(project)
    db.flush()
    return project


def stack_text(names: list[str]) -> str:
    """The stack of a project as people read it, within the length of its column."""
    return " + ".join(names)[: Project.stack.type.length]


def every_project() -> Select[tuple[Project]]:
    """For the lists of an administrator, which do not show the long descriptions."""
    newest_first = select(Project).order_by(Project.created_at.desc())
    return newest_first.options(defer(Project.description))


def list_projects(db: Session, user: User) -> list[Project]:
    stmt = select(Project).order_by(Project.created_at.desc())
    if user.role != UserRole.ADMIN:
        stmt = stmt.where(Project.owner_id == user.id)
    return list(db.scalars(stmt))


def analyzed_project_ids(db: Session, projects: list[Project]) -> set[int]:
    """The projects that came from a repository and therefore have an analysis."""
    ids = [project.id for project in projects]
    stmt = select(ProjectAnalysis.project_id).where(ProjectAnalysis.project_id.in_(ids))
    return set(db.scalars(stmt.distinct()))


def update_project(db: Session, project: Project, payload: ProjectUpdate) -> Project:
    if (
        is_isolated_project(project)
        and payload.environment is not None
        and payload.environment != project.environment
    ):
        raise HTTPException(
            409, "Create a separate project to deploy to another environment"
        )
    for key, value in payload.model_dump(exclude_unset=True).items():
        setattr(project, key, value)
    if payload.name:
        project.name = normalize_project_name(payload.name)
    return project
