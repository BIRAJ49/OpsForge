"""Small owner-enabled, rolling numeric history in the existing connection record."""

from datetime import UTC, datetime
from json import dumps

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.project import Project
from app.models.project_telemetry import ProjectTelemetryConnection

HISTORY_KEY = "_metrics_history_v1"
BUCKET_SECONDS = 300
MAX_POINTS = 72
WINDOW_SECONDS = BUCKET_SECONDS * MAX_POINTS
MAX_HISTORY_BYTES = 24 * 1024
STALE_SECONDS = 120
METRIC_FIELDS = (
    "pod_count",
    "ready_pods",
    "container_restarts",
    "cpu_cores",
    "memory_mib",
    "requests_per_minute",
    "error_rate_percent",
    "p95_latency_ms",
)


def history_enabled(stored: dict | None) -> bool:
    return stored is not None and isinstance(stored.get(HISTORY_KEY), list)


def latest_snapshot(stored: dict | None) -> dict | None:
    if stored is None:
        return None
    return {key: value for key, value in stored.items() if key != HISTORY_KEY}


def lock_connection(
    db: Session, project_id: int, *conditions
) -> ProjectTelemetryConnection | None:
    """Refresh and lock so an upload cannot undo a concurrent opt-out or opt-in."""
    return db.scalar(
        select(ProjectTelemetryConnection)
        .where(ProjectTelemetryConnection.project_id == project_id, *conditions)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def _recent_points(stored: dict, end: int) -> list[list]:
    return [
        row
        for row in stored.get(HISTORY_KEY, [])[-MAX_POINTS:]
        if end - WINDOW_SECONDS < row[0] <= end
    ]


def _bounded_points(points: list[list]) -> list[list]:
    points = points[-MAX_POINTS:]
    while (
        len(dumps(points, separators=(",", ":"), allow_nan=False).encode())
        > MAX_HISTORY_BYTES
    ):
        points.pop(0)
    return points


def capture(stored: dict | None, current: dict, received_at: datetime) -> dict:
    """Retain the actual latest report per five-minute bucket, never an interpolation."""
    if not history_enabled(stored):
        return current
    stamp = int(received_at.timestamp())
    points = _recent_points(stored, stamp)
    point = [stamp, *[current.get(field) for field in METRIC_FIELDS]]
    if points and points[-1][0] // BUCKET_SECONDS == stamp // BUCKET_SECONDS:
        points[-1] = point
    else:
        points.append(point)
    return {**current, HISTORY_KEY: _bounded_points(points)}


def set_enabled(db: Session, project: Project, enabled: bool) -> None:
    # Coordinate with existing token rotation/revocation (project lock first).
    db.execute(
        select(Project.id).where(Project.id == project.id).with_for_update()
    ).scalar_one()
    db.refresh(project)
    if enabled and not project.monitoring_enabled:
        raise HTTPException(409, "Project monitoring is disabled")
    connection = lock_connection(db, project.id)
    if connection is None:
        raise HTTPException(409, "Connect an external reporter first")
    if enabled == history_enabled(connection.snapshot):
        return
    latest = latest_snapshot(connection.snapshot)
    connection.snapshot = {**(latest or {}), HISTORY_KEY: []} if enabled else latest
    db.flush()


def _expanded_points(points: list[list]) -> list[dict]:
    return [
        {"timestamp": row[0], **dict(zip(METRIC_FIELDS, row[1:], strict=True))}
        for row in points
    ]


def status(db: Session, project: Project) -> dict:
    now = int(datetime.now(UTC).timestamp())
    connection = db.get(ProjectTelemetryConnection, project.id)
    stored = connection.snapshot if connection is not None else None
    enabled = history_enabled(stored)
    result = {
        "enabled": enabled,
        "can_enable": bool(
            connection is not None and project.monitoring_enabled and not enabled
        ),
        "mode": "not_connected",
        "window_end": now,
        "interval_seconds": BUCKET_SECONDS,
        "window_seconds": WINDOW_SECONDS,
        "points": [],
    }
    if not project.monitoring_enabled:
        return {**result, "mode": "monitoring_disabled"}
    if connection is None:
        return result
    if not enabled:
        return {**result, "mode": "disabled"}
    points = _recent_points(stored, now)
    if not points:
        mode = "stale" if stored[HISTORY_KEY] else "awaiting_data"
        return {**result, "mode": mode}
    mode = "live" if now - points[-1][0] < STALE_SECONDS else "stale"
    return {**result, "mode": mode, "points": _expanded_points(points)}
