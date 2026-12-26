"""Bounded, self-reported deployment context; never assert cluster identity."""

from datetime import UTC, datetime, timedelta

from app.services import external_project_logs_service as logs
from app.services import project_telemetry_connection_service as metrics
from app.services import project_telemetry_history as history
from app.services.chatbot.redaction import redact_log_messages

MAX_LOG_LINES = 20
MAX_LOG_CHARS = 400
NAMES = {
    "external_metrics": "External metrics",
    "external_history": "External metric history",
    "external_logs": "External logs",
}


def _record(project, source, mode, *, received_at=None, reason=None, payload=None):
    public = {
        "id": source,
        "source_type": source,
        "name": NAMES[source],
        "resource_id": project.id,
        "environment": "unspecified",
        "origin": "self_reported",
        "status": mode,
        "observed_at": received_at,
        "reason": reason,
    }
    return public, {**public, **(payload or {})}


def _unavailable(project, source, report):
    return _record(
        project,
        source,
        "unavailable",
        received_at=report.get("received_at"),
        reason=report["mode"].replace("_", " "),
    )


def _snapshot(project, report):
    source = "external_metrics"
    if report["mode"] != "live" or report["snapshot"] is None:
        return _unavailable(project, source, report)
    return _record(
        project,
        source,
        "ok",
        received_at=report["received_at"],
        payload={
            "metrics": {
                field: report["snapshot"].get(field) for field in history.METRIC_FIELDS
            }
        },
    )


def _history(project, report, start, end):
    source = "external_history"
    points = [
        point
        for point in report["points"]
        if start.timestamp() <= point["timestamp"] <= end.timestamp()
    ]
    if not points:
        return _record(
            project,
            source,
            "unavailable",
            reason=(
                "No retained samples in requested window"
                if report["enabled"]
                and report["mode"] in {"live", "stale", "awaiting_data"}
                else report["mode"].replace("_", " ")
            ),
        )
    observed = datetime.fromtimestamp(points[-1]["timestamp"], UTC).isoformat()
    stale = report["mode"] == "stale"
    metadata, details = _record(
        project,
        source,
        "partial" if stale else "ok",
        received_at=observed,
        reason="Last retained sample is stale" if stale else None,
        payload={"points": points, "interval_seconds": report["interval_seconds"]},
    )
    window = {
        "window_start": datetime.fromtimestamp(points[0]["timestamp"], UTC).isoformat(),
        "window_end": observed,
    }
    return {**metadata, **window}, {**details, **window}


def _recent_logs(snapshot, start, end):
    # Re-screen all messages before dropping out-of-window lines to preserve
    # multiline private-key redaction boundaries.
    messages = redact_log_messages([row["message"] for row in snapshot["rows"]])
    rows = []
    for row, message in zip(snapshot["rows"], messages, strict=True):
        timestamp = datetime.fromisoformat(row["timestamp"]).astimezone(UTC)
        if start <= timestamp <= end:
            rows.append(
                {
                    "timestamp": timestamp.isoformat(),
                    "message": message[:MAX_LOG_CHARS],
                    "truncated": len(message) > MAX_LOG_CHARS,
                }
            )
    return sorted(rows, key=lambda row: row["timestamp"], reverse=True)


def _log_tail(project, report, start, end):
    source = "external_logs"
    if report["mode"] != "live" or report["snapshot"] is None:
        return _unavailable(project, source, report)
    snapshot = report["snapshot"]
    rows = _recent_logs(snapshot, start, end)
    if not rows:
        return _record(
            project,
            source,
            "not_found",
            received_at=report["received_at"],
            reason="No reported log lines in requested window",
        )
    limited = (
        snapshot["truncated"]
        or len(rows) > MAX_LOG_LINES
        or any(row["truncated"] for row in rows)
    )
    metadata, details = _record(
        project,
        source,
        "partial" if limited else "ok",
        received_at=report["received_at"],
        reason="Reported log tail is truncated" if limited else None,
        payload={
            "pod": snapshot["pod"],
            "container": snapshot["container"],
            "previous": snapshot["previous"],
            "logs": rows[:MAX_LOG_LINES],
        },
    )
    window = {
        "window_start": details["logs"][-1]["timestamp"],
        "window_end": details["logs"][0]["timestamp"],
    }
    return {**metadata, **window}, {**details, **window}


def collect_external(db, project, minutes):
    """Reuse the authorized monitoring views, not credentials or remote access."""
    end = datetime.now(UTC)
    start = end - timedelta(minutes=minutes)
    return [
        _snapshot(project, metrics.status(db, project)),
        _history(project, history.status(db, project), start, end),
        _log_tail(project, logs.status(db, project), start, end),
    ]
