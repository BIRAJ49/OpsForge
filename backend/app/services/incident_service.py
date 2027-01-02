from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, defer

from app.models.incident import Incident
from app.models.project import Project
from app.models.user import User, UserRole
from app.schemas.incident import IncidentCreate, IncidentUpdate
from app.services.external_alert_incident_service import EXTERNAL_INCIDENT_SOURCE
from app.services.rule_based_ai_service import analyze_text


RESOLVED = "resolved"
# In all projects of one person. Alerts of applications do not count.
MOST_INCIDENTS = 1_000


def every_incident() -> Select[tuple[Incident]]:
    """For lists, which do not show the long evidence."""
    newest_first = select(Incident).order_by(Incident.created_at.desc())
    return newest_first.options(defer(Incident.evidence))


def list_incidents(db: Session, user: User) -> list[Incident]:
    stmt = every_incident().join(Project, Incident.project_id == Project.id)
    if user.role != UserRole.ADMIN:
        stmt = stmt.where(Project.owner_id == user.id)
    return list(db.scalars(stmt))


def get_incident(db: Session, incident_id: int, user: User) -> Incident:
    incident = db.get(Incident, incident_id)
    if not incident:
        raise HTTPException(status_code=404, detail="Incident not found")
    project = db.get(Project, incident.project_id)
    if user.role != UserRole.ADMIN and project.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Incident not found")
    return incident


def _check_room(db: Session, project_id: int) -> None:
    owner = select(Project.owner_id).where(Project.id == project_id).scalar_subquery()
    count = (
        select(func.count(Incident.id))
        .join(Project, Incident.project_id == Project.id)
        .where(Project.owner_id == owner, Incident.source != EXTERNAL_INCIDENT_SOURCE)
    )
    if db.scalar(count) >= MOST_INCIDENTS:
        raise HTTPException(409, "Incident limit reached")


def create_incident(db: Session, payload: IncidentCreate) -> Incident:
    _check_room(db, payload.project_id)
    incident = Incident(**payload.model_dump())
    db.add(incident)
    db.flush()
    return incident


def guard_external_incident_action(incident: Incident) -> None:
    if incident.source == EXTERNAL_INCIDENT_SOURCE:
        raise HTTPException(
            409, "Self-reported incidents do not authorize diagnosis or remediation"
        )


def update_incident(incident: Incident, payload: IncidentUpdate, user: User) -> None:
    fields = payload.model_dump(exclude_unset=True)
    if incident.source == EXTERNAL_INCIDENT_SOURCE and "evidence" in fields:
        raise HTTPException(409, "External alert evidence cannot be edited")
    before = incident.status
    for key, value in fields.items():
        setattr(incident, key, value)
    if incident.status == before:
        return
    if incident.status == RESOLVED:
        resolve_incident(incident, user)
    else:
        incident.resolved_at = incident.resolved_by = None


def resolve_incident(incident: Incident, user: User) -> Incident:
    incident.status = RESOLVED
    incident.resolved_at = datetime.now(UTC)
    incident.resolved_by = user.id
    return incident


def analyze_incident(incident: Incident) -> dict:
    guard_external_incident_action(incident)
    evidence = "\n".join(
        [incident.title, incident.root_cause_summary or "", incident.evidence or ""]
    )
    analysis = analyze_text(evidence)
    incident.ai_analysis = analysis
    incident.root_cause_summary = analysis["root_cause"]
    return analysis
