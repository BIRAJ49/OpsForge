"""Receive self-reported project telemetry without remote cluster credentials."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import delete, or_, select, update
from sqlalchemy.orm import Session

from app.models.app_alert import AppAlert
from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection
from app.schemas.project_telemetry import ExternalTelemetry
from app.services import project_telemetry_history as history
from app.services.namespace_service import user_app_namespace

MIN_INTERVAL = timedelta(seconds=30)
STALE_AFTER = timedelta(minutes=2)
TOKEN_LENGTH = 43
INVALID_CREDENTIAL = "Invalid telemetry credential"


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def lock_project(db: Session, project: Project) -> None:
    # Serialize rotation and revocation, including first-time credential issuance.
    db.execute(
        select(Project.id).where(Project.id == project.id).with_for_update()
    ).scalar_one()


def rotate(db: Session, project: Project) -> str:
    if not project.monitoring_enabled:
        raise HTTPException(409, "Project monitoring is disabled")
    lock_project(db, project)
    token = secrets.token_urlsafe(32)
    connection = db.get(ProjectTelemetryConnection, project.id)
    if connection is None:
        connection = ProjectTelemetryConnection(project_id=project.id)
        db.add(connection)
    connection.token_digest = _digest(token)
    connection.received_at = None
    connection.snapshot = None
    connection.logs_enabled = False
    connection.logs_received_at = None
    connection.log_snapshot = None
    db.flush()
    return token


def revoke(db: Session, project: Project) -> None:
    lock_project(db, project)
    connection = db.get(ProjectTelemetryConnection, project.id)
    if connection is not None:
        db.delete(connection)
        # Its silence is wanted, so nobody gets an email about it.
        db.execute(delete(AppAlert).where(AppAlert.project_id == project.id))
        db.flush()


def as_utc(value: datetime) -> datetime:
    # SQLite returns naive timestamps; all stored observations are UTC.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _deployed_namespace(project: Project) -> str:
    """Where the generated files put the app, also in a cluster of its owner."""
    try:
        return user_app_namespace(project.environment.value, project.namespace)
    except HTTPException:
        return project.namespace


def status(db: Session, project: Project) -> dict:
    base = {
        "project_id": project.id,
        "source": "external_reporter",
        "mode": "not_connected",
        "received_at": None,
        "snapshot": None,
        "namespace": _deployed_namespace(project),
    }
    if not project.monitoring_enabled:
        return {**base, "mode": "disabled"}
    connection = db.get(ProjectTelemetryConnection, project.id)
    if connection is None:
        return base
    if connection.received_at is None:
        return {**base, "mode": "awaiting_data"}
    received_at = as_utc(connection.received_at)
    mode = "stale" if datetime.now(UTC) - received_at >= STALE_AFTER else "live"
    return {
        **base,
        "mode": mode,
        "received_at": received_at.isoformat(),
        "snapshot": history.latest_snapshot(connection.snapshot),
    }


def authorize_reporter(db: Session, project_id: int, token: str) -> str:
    if len(token) != TOKEN_LENGTH:
        raise HTTPException(401, INVALID_CREDENTIAL)
    digest = _digest(token)
    connection = db.get(ProjectTelemetryConnection, project_id)
    if connection is None or not secrets.compare_digest(
        connection.token_digest, digest
    ):
        raise HTTPException(401, INVALID_CREDENTIAL)
    project = db.get(Project, project_id)
    if not project or not project.monitoring_enabled:
        raise HTTPException(401, INVALID_CREDENTIAL)
    if not project.owner.is_active or not project.owner.is_verified:
        raise HTTPException(401, INVALID_CREDENTIAL)
    return digest


def receive(
    db: Session, project_id: int, token: str, snapshot: ExternalTelemetry
) -> None:
    digest = authorize_reporter(db, project_id, token)
    now = datetime.now(UTC)
    conditions = (
        ProjectTelemetryConnection.token_digest == digest,
        or_(
            ProjectTelemetryConnection.received_at.is_(None),
            ProjectTelemetryConnection.received_at <= now - MIN_INTERVAL,
        ),
    )
    # Reject ineligible reports before serializing history. Lock and refresh the
    # eligible row so concurrent owner toggles cannot be overwritten.
    connection = history.lock_connection(db, project_id, *conditions)
    if connection is None:
        raise HTTPException(
            429, "Telemetry not accepted", headers={"Retry-After": "30"}
        )
    stored = history.capture(connection.snapshot, snapshot.model_dump(), now)
    result = db.execute(
        update(ProjectTelemetryConnection)
        .where(ProjectTelemetryConnection.project_id == project_id, *conditions)
        .values(received_at=now, snapshot=stored)
        .execution_options(synchronize_session=False)
    )
    if result.rowcount != 1:
        raise HTTPException(
            429, "Telemetry not accepted", headers={"Retry-After": "30"}
        )
    db.commit()
