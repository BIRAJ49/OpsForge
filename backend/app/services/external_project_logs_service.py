"""Project-owner opt-in for one bounded external log tail, never trusted runtime evidence."""

from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.schemas.external_project_logs import ExternalLogReport
from app.services.chatbot.redaction import redact_log_messages
from app.services.project_telemetry_connection_service import (
    authorize_reporter,
    lock_project,
)
from app.utils.clock import as_utc

MIN_LOG_INTERVAL = timedelta(seconds=30)
LOG_STALE_AFTER = timedelta(minutes=5)
MAX_LOOKBACK = timedelta(minutes=65)
MAX_CLOCK_SKEW = timedelta(minutes=5)


def status(db: Session, project: Project) -> dict:
    base = {
        "project_id": project.id,
        "project_name": project.name,
        "mode": "not_connected",
        "received_at": None,
        "snapshot": None,
    }
    if not project.monitoring_enabled:
        return {**base, "mode": "monitoring_disabled"}
    connection = db.get(ProjectTelemetryConnection, project.id)
    if connection is None:
        return base
    if not connection.logs_enabled:
        return {**base, "mode": "disabled"}
    if connection.logs_received_at is None:
        return {**base, "mode": "awaiting_data"}
    received_at = as_utc(connection.logs_received_at)
    if datetime.now(UTC) - received_at >= LOG_STALE_AFTER:
        return {**base, "mode": "stale", "received_at": received_at.isoformat()}
    return {
        **base,
        "mode": "live",
        "received_at": received_at.isoformat(),
        "snapshot": connection.log_snapshot,
    }


def set_enabled(db: Session, project: Project, enabled: bool) -> None:
    if enabled and not project.monitoring_enabled:
        raise HTTPException(409, "Project monitoring disabled")
    lock_project(db, project)
    connection = db.get(ProjectTelemetryConnection, project.id)
    if connection is None:
        raise HTTPException(409, "Connect the external reporter first")
    if connection.logs_enabled != enabled or not enabled:
        connection.logs_enabled = enabled
        connection.logs_received_at = None
        connection.log_snapshot = None
    db.flush()


def _sanitized_snapshot(report: ExternalLogReport, now: datetime) -> dict:
    for row in report.rows:
        if not now - MAX_LOOKBACK <= row.timestamp <= now + MAX_CLOCK_SKEW:
            raise HTTPException(422, "Log timestamps must be recent")
    messages = redact_log_messages([row.message for row in report.rows])
    snapshot = report.model_dump(mode="json")
    for row, message in zip(snapshot["rows"], messages, strict=True):
        row["message"] = message
    return snapshot


def receive(
    db: Session, project_id: int, token: str, report: ExternalLogReport
) -> None:
    digest = authorize_reporter(db, project_id, token)
    connection = db.get(ProjectTelemetryConnection, project_id)
    if not connection.logs_enabled:
        raise HTTPException(403, "External log sharing is disabled")
    now = datetime.now(UTC)
    snapshot = _sanitized_snapshot(report, now)
    # All credential, opt-in, and timing checks participate in the atomic write.
    result = db.execute(
        update(ProjectTelemetryConnection)
        .where(
            ProjectTelemetryConnection.project_id == project_id,
            ProjectTelemetryConnection.token_digest == digest,
            ProjectTelemetryConnection.logs_enabled.is_(True),
            or_(
                ProjectTelemetryConnection.logs_received_at.is_(None),
                ProjectTelemetryConnection.logs_received_at <= now - MIN_LOG_INTERVAL,
            ),
        )
        .values(logs_received_at=now, log_snapshot=snapshot)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise HTTPException(
            429, "Log report not accepted", headers={"Retry-After": "30"}
        )
    db.commit()
