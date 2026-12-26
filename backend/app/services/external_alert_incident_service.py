"""Review self-reported workload conditions without granting operational authority."""

from hashlib import sha256
from json import dumps

from fastapi import HTTPException
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.models.incident import Incident
from app.models.project import Project
from app.services.project_telemetry_connection_service import status

EXTERNAL_INCIDENT_SOURCE = "external_reporter"


def _condition(snapshot: dict) -> dict | None:
    total, ready = snapshot["pod_count"], snapshot["ready_pods"]
    if total == 0:
        return {
            "rule": "no_active_pods",
            "title": "External reporter observed no active pods",
            "severity": "low",
            "summary": "No active pods reported; this may be intentional scale-to-zero.",
        }
    if ready < total:
        return {
            "rule": "pod_readiness",
            "title": f"External workload readiness: {ready}/{total} pods ready",
            "severity": "medium" if ready else "high",
            "summary": "The reporter observed unready pods; the cause is not verified.",
        }
    return None


def alerts(db: Session, project: Project) -> dict:
    connection = status(db, project)
    result = {
        "mode": connection["mode"],
        "source": EXTERNAL_INCIDENT_SOURCE,
        "received_at": connection["received_at"],
        "items": [],
    }
    if connection["mode"] != "live":
        return result
    snapshot = connection["snapshot"]
    condition = _condition(snapshot)
    if condition is not None:
        occurrence = f"{project.id}:{condition['rule']}:{connection['received_at']}"
        result["items"] = [
            {
                **condition,
                "id": sha256(occurrence.encode()).hexdigest(),
                "pod_count": snapshot["pod_count"],
                "ready_pods": snapshot["ready_pods"],
            }
        ]
    return result


def _evidence(alert: dict, received_at: str) -> str:
    # The rule prefix is fixed by server code and retained for active-incident deduplication.
    return dumps(
        {
            "rule": alert["rule"],
            "alert_id": alert["id"],
            "report_received_at": received_at,
            "pod_count": alert["pod_count"],
            "ready_pods": alert["ready_pods"],
        },
        separators=(",", ":"),
    )


def _existing_incident(db: Session, project_id: int, alert: dict, evidence: str):
    prefix = dumps({"rule": alert["rule"]}, separators=(",", ":"))[:-1] + ","
    return db.scalar(
        select(Incident)
        .where(
            Incident.project_id == project_id,
            Incident.source == EXTERNAL_INCIDENT_SOURCE,
            or_(
                Incident.evidence == evidence,
                Incident.status.in_(("open", "investigating"))
                & Incident.evidence.startswith(prefix, autoescape=True),
            ),
        )
        .order_by(Incident.id.desc())
        .limit(1)
    )


def record(db: Session, project: Project, alert_id: str) -> tuple[Incident, bool]:
    # Serialize with credential rotation/revocation and other incident creation.
    db.execute(
        select(Project.id).where(Project.id == project.id).with_for_update()
    ).scalar_one()
    db.refresh(project)
    latest = alerts(db, project)
    if latest["mode"] != "live":
        raise HTTPException(409, "Fresh external telemetry required")
    alert = next((item for item in latest["items"] if item["id"] == alert_id), None)
    if alert is None:
        raise HTTPException(404, "External alert observation not found")
    evidence = _evidence(alert, latest["received_at"])
    existing = _existing_incident(db, project.id, alert, evidence)
    if existing is not None:
        return existing, False
    incident = Incident(
        project_id=project.id,
        title=alert["title"],
        severity=alert["severity"],
        affected_service="External deployment",
        source=EXTERNAL_INCIDENT_SOURCE,
        evidence=evidence,
        status="open",
    )
    db.add(incident)
    db.flush()
    return incident, True
