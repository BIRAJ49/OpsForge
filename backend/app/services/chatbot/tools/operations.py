"""Bounded project-owned operational records. No cluster calls or mutations."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.deployment import Deployment
from app.models.incident import Incident
from app.models.security_scan import SecurityScan
from app.services.chatbot.context import redact
from app.services.namespace_service import user_app_namespace


def text(value, limit=160):
    return redact(str(value or ""))[:limit]


def stamp(value):
    return value.isoformat() if value else None


def record_evidence(source, project, rows, *, environment_scoped):
    metadata = {
        "id": source,
        "source_type": source,
        "resource_id": project.id,
        "name": source.replace("_", " ").title(),
        "status": "ok" if rows else "not_found",
        "observed_at": datetime.now(UTC).isoformat(),
        "environment": project.environment.value
        if environment_scoped
        else "unspecified",
        "record_count": len(rows),
        "record_ids": [row["id"] for row in rows],
        "origin": "stored_records",
        "reason": None if rows else "No matching stored records",
    }
    context = {**metadata, "records": rows}
    return metadata, context


def collect_records(db: Session, project, source: str, resource_id: int | None = None):
    if project is None:
        return None
    if source == "deployments":
        namespace = user_app_namespace(project.environment.value, project.namespace)
        query = select(Deployment).where(
            Deployment.project_id == project.id,
            Deployment.environment == project.environment.value,
            Deployment.namespace == namespace,
        )
        if resource_id is not None:
            query = query.where(Deployment.id == resource_id)
        rows = [
            {
                "id": row.id,
                "environment": text(row.environment),
                "status": text(row.status),
                "image": text(row.image_name, 300),
                "tag": text(row.image_tag),
                "replicas": row.replicas,
                "deployed_at": stamp(row.deployed_at),
                "updated_at": stamp(row.updated_at),
                "previous_image_tag": text(row.previous_image_tag),
                "rollback_available": row.rollback_available,
            }
            for row in db.scalars(
                query.order_by(
                    Deployment.created_at.desc(), Deployment.id.desc()
                ).limit(3)
            )
        ]
        return record_evidence(source, project, rows, environment_scoped=True)
    if source == "incidents":
        query = select(Incident).where(Incident.project_id == project.id)
        if resource_id is not None:
            query = query.where(Incident.id == resource_id)
        rows = [
            {
                "id": row.id,
                "title": text(row.title),
                "severity": text(row.severity),
                "service": text(row.affected_service),
                "status": text(row.status),
                "source": text(row.source),
                "created_at": stamp(row.created_at),
                "resolved_at": stamp(row.resolved_at),
            }
            for row in db.scalars(
                query.order_by(Incident.created_at.desc(), Incident.id.desc()).limit(3)
            )
        ]
        return record_evidence(source, project, rows, environment_scoped=False)
    if source == "security":
        query = select(SecurityScan).where(SecurityScan.project_id == project.id)
        if resource_id is not None:
            query = query.where(SecurityScan.id == resource_id)
        rows = [
            {
                "id": row.id,
                "scan_type": text(row.scan_type),
                "status": text(row.status),
                "critical": row.critical_count,
                "high": row.high_count,
                "medium": row.medium_count,
                "low": row.low_count,
                "created_at": stamp(row.created_at),
            }
            for row in db.scalars(
                query.order_by(
                    SecurityScan.created_at.desc(), SecurityScan.id.desc()
                ).limit(3)
            )
        ]
        return record_evidence(source, project, rows, environment_scoped=False)
    return None
