"""Project-scoped incident history and explicit recording of a firing alert."""

from json import dumps

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import release_connection
from app.models.incident import Incident
from app.models.project import Project
from app.services.monitoring_service import _project_alerts
from app.services.namespace_service import verify_project_namespace

ALERT_SOURCE = "prometheus"


def recent_project_incidents(db: Session, project_id: int) -> list[Incident]:
    return list(
        db.scalars(
            select(Incident)
            .where(Incident.project_id == project_id)
            .order_by(Incident.created_at.desc(), Incident.id.desc())
            .limit(100)
        )
    )


def _active_alert(project: Project, alert_id: str) -> dict:
    if not project.monitoring_enabled or settings.MONITORING_MODE != "prometheus":
        raise HTTPException(409, "Live project alert monitoring is disabled")
    namespace = verify_project_namespace(project)
    result = _project_alerts(namespace)
    if result["mode"] != "prometheus":
        raise HTTPException(503, "Project alerts unavailable")
    alert = next((item for item in result["items"] if item.get("id") == alert_id), None)
    if alert is None:
        raise HTTPException(404, "Firing alert occurrence not found")
    return alert


def record_alert_incident(
    db: Session, project: Project, alert_id: str
) -> tuple[Incident, bool]:
    release_connection(db)
    alert = _active_alert(project, alert_id)
    evidence = dumps(
        {"alert_id": alert_id, "active_at": alert["active_at"]}, sort_keys=True
    )
    # Serialize incident creation for this project in PostgreSQL. Existing incidents
    # are reused for the same occurrence, including after it has been resolved.
    db.scalar(select(Project.id).where(Project.id == project.id).with_for_update())
    existing = db.scalar(
        select(Incident).where(
            Incident.project_id == project.id,
            Incident.source == ALERT_SOURCE,
            Incident.evidence == evidence,
        )
    )
    if existing is not None:
        return existing, False
    severity = {
        "critical": "critical",
        "high": "high",
        "warning": "medium",
        "low": "low",
    }
    incident = Incident(
        project_id=project.id,
        title=alert["name"],
        severity=severity.get(alert["severity"], "medium"),
        affected_service=alert["service"],
        source=ALERT_SOURCE,
        evidence=evidence,
        status="open",
    )
    db.add(incident)
    db.flush()
    return incident, True
