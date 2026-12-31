from datetime import UTC, datetime, timedelta
from json import dumps
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import log_failure
from app.core.telemetry import public_telemetry


UNAVAILABLE = {"mode": "unavailable", "rows": [], "error": "LOGS_UNAVAILABLE"}
# A line has the first severity that one of its words stands for.
SEVERITY_WORDS = {
    "CRITICAL": ("CRITICAL", "FATAL"),
    "ERROR": ("ERROR", "EXCEPTION", "TRACEBACK"),
    "WARNING": ("WARN",),
}
OTHER_SEVERITY = "INFO"
# The first of these labels that a stream has names its service.
SERVICE_LABELS = (
    "app",
    "app_kubernetes_io_name",
    "container",
    "pod",
    "job",
    "namespace",
)


def _severity_from_line(line: str) -> str:
    upper = line.upper()
    for severity, words in SEVERITY_WORDS.items():
        if any(word in upper for word in words):
            return severity
    return OTHER_SEVERITY


def _service_from_stream(stream: dict[str, Any]) -> str:
    named = (stream.get(label) for label in SERVICE_LABELS)
    return next(filter(None, named), "cluster")


def _quoted(text: str) -> str:
    return dumps(text, ensure_ascii=False)


def _service_filter(service: str) -> str:
    """Lines of the streams that `_service_from_stream` gives this name."""
    choices = []
    for position, label in enumerate(SERVICE_LABELS):
        without = [f'{earlier}=""' for earlier in SERVICE_LABELS[:position]]
        choices.append(" and ".join([*without, f"{label}={_quoted(service)}"]))
    return " | " + " or ".join(f"({choice})" for choice in choices)


def _severity_filter(severity: str) -> str:
    """Lines that `_severity_from_line` gives this severity."""
    query = ""
    for known, words in SEVERITY_WORDS.items():
        pattern = _quoted(f"(?i)({'|'.join(words)})")
        if known == severity:
            return f"{query} |~ {pattern}"
        query += f" !~ {pattern}"
    return query


def _build_query(
    namespace: str | None,
    search: str | None,
    service: str | None = None,
    severity: str | None = None,
) -> str:
    """The log store has to filter, because it only returns the newest lines."""
    selector = f"namespace={_quoted(namespace)}" if namespace else 'namespace=~".+"'
    query = f"{{{selector}}}"
    if service:
        query += _service_filter(service)
    if search:
        query += f" |= {_quoted(search)}"
    if severity:
        query += _severity_filter(severity)
    return query


def _rows(stream: dict[str, Any], lines: list[list[str]]) -> list[dict]:
    return [
        {
            "timestamp": datetime.fromtimestamp(
                int(timestamp_ns) / 1_000_000_000, UTC
            ).isoformat(),
            "namespace": stream.get("namespace"),
            "pod": stream.get("pod"),
            "container": stream.get("container"),
            "service": _service_from_stream(stream),
            "severity": _severity_from_line(message),
            "message": public_telemetry(message),
            "source": "loki",
        }
        for timestamp_ns, message in lines
    ]


def _loki_query(
    namespace: str | None,
    service: str | None,
    search: str | None,
    limit: int,
    severity: str | None = None,
) -> list[dict]:
    now = datetime.now(UTC)
    response = httpx.get(
        f"{settings.LOKI_URL.rstrip('/')}/loki/api/v1/query_range",
        params={
            "query": _build_query(namespace, search, service, severity),
            "start": int((now - timedelta(hours=1)).timestamp() * 1_000_000_000),
            "end": int(now.timestamp() * 1_000_000_000),
            "limit": min(max(limit, 1), 2000),
            "direction": "BACKWARD",
        },
        timeout=settings.LOKI_QUERY_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise RuntimeError(payload.get("error") or "Loki query failed")

    asked = {"namespace": namespace, "service": service, "severity": severity}
    wanted = [(key, value) for key, value in asked.items() if value]
    rows = [
        row
        for result in payload.get("data", {}).get("result", [])
        for row in _rows(result.get("stream", {}), result.get("values", []))
        if all(row[key] == value for key, value in wanted)
    ]
    rows.sort(key=lambda row: row["timestamp"], reverse=True)
    return rows[:limit]


def logs(
    service: str | None = None,
    severity: str | None = None,
    search: str | None = None,
    namespace: str | None = None,
    limit: int = 500,
) -> dict:
    if settings.LOGS_MODE != "loki":
        return UNAVAILABLE
    try:
        selected_namespace = namespace or settings.LOKI_DEFAULT_NAMESPACE
        level = severity.upper() if severity else None
        rows = _loki_query(selected_namespace, service, search, limit, level)
        return {"mode": "loki", "rows": rows, "error": None}
    except Exception as exc:
        log_failure("Loki query failed", exc)
        return UNAVAILABLE


def services(namespace: str | None = None) -> list[str]:
    if settings.LOGS_MODE != "loki":
        return []
    try:
        rows = _loki_query(
            namespace or settings.LOKI_DEFAULT_NAMESPACE, None, None, 500
        )
        return sorted({row["service"] for row in rows if row.get("service")})
    except Exception as exc:
        log_failure("Loki service discovery failed", exc)
        return []
