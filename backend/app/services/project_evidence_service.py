"""Bounded, read-only investigation evidence; observations are not root causes."""

import asyncio
from datetime import UTC, datetime

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.database import release_connection
from app.core.logging import log_failure
from app.core.telemetry import public_telemetry
from app.models.incident import Incident
from app.models.project import Project
from app.services import argocd_service, logs_service, monitoring_service
from app.services.namespace_service import verify_project_namespace

SAMPLE_LIMIT = 50
EVIDENCE_LIMIT = 10
UNAVAILABLE = {"mode": "unavailable", "items": []}


async def _deployment(project: Project) -> dict:
    try:
        app = await argocd_service.status(project)
    except HTTPException as exc:
        log_failure("Deployment evidence unavailable", exc)
        return {"mode": "unavailable"}
    if not app.get("registered"):
        return {"mode": "not_connected"}
    return {
        "mode": "observed",
        **{
            key: app.get(key)
            for key in (
                "sync_status",
                "health_status",
                "operation_phase",
                "failure_reason",
                "current_revision",
                "last_synced_revision",
                "last_sync_time",
            )
        },
    }


def _alerts(namespace: str) -> dict:
    if settings.MONITORING_MODE != "prometheus":
        return UNAVAILABLE
    result = monitoring_service._project_alerts(namespace)
    if result["mode"] != "prometheus":
        return UNAVAILABLE
    items = result["items"]
    return {
        "mode": "prometheus",
        "observed_count": len(items),
        "items": [
            {
                key: public_telemetry(str(row.get(key) or ""))[:160]
                for key in ("name", "severity", "service")
            }
            for row in items[:EVIDENCE_LIMIT]
        ],
    }


def _log_sample(namespace: str) -> dict:
    result = logs_service.logs(namespace=namespace, limit=SAMPLE_LIMIT)
    if result["mode"] != "loki":
        return UNAVAILABLE
    rows = [row for row in result["rows"] if row.get("namespace") == namespace]
    errors = [row for row in rows if row.get("severity") in {"ERROR", "CRITICAL"}]
    return {
        "mode": "loki",
        "sample_limit": SAMPLE_LIMIT,
        "observed_count": len(rows),
        "error_count": len(errors),
        # Metadata only; raw log messages are not model-safe evidence.
        "items": [
            {
                key: public_telemetry(str(row.get(key) or ""))[:160]
                for key in ("timestamp", "severity", "service", "pod")
            }
            for row in errors[:EVIDENCE_LIMIT]
        ],
    }


def _incidents(db: Session, project_id: int) -> list[dict]:
    records = db.scalars(
        select(Incident)
        .where(Incident.project_id == project_id)
        .order_by(Incident.created_at.desc(), Incident.id.desc())
        .limit(EVIDENCE_LIMIT)
    )
    return [
        {
            "id": incident.id,
            "title": public_telemetry(incident.title)[:160],
            "severity": incident.severity,
            "source": incident.source,
            "status": incident.status,
            "created_at": incident.created_at.isoformat(),
        }
        for incident in records
    ]


async def project_evidence(db: Session, project: Project) -> dict:
    result = {
        "project_id": project.id,
        "mode": "disabled",
        "observed_at": None,
        "deployment": {"mode": "unavailable"},
        "alerts": UNAVAILABLE,
        "logs": UNAVAILABLE,
        "incidents": _incidents(db, project.id),
    }
    if not project.monitoring_enabled:
        return result
    release_connection(db)
    try:
        namespace = await run_in_threadpool(verify_project_namespace, project)
    except HTTPException as exc:
        log_failure("Project evidence scope unavailable", exc)
        return {**result, "mode": "unavailable"}
    deployment, alerts, logs = await asyncio.gather(
        _deployment(project),
        run_in_threadpool(_alerts, namespace),
        run_in_threadpool(_log_sample, namespace),
    )
    return {
        **result,
        "mode": "observed",
        "observed_at": datetime.now(UTC).isoformat(),
        "deployment": deployment,
        "alerts": alerts,
        "logs": logs,
    }
