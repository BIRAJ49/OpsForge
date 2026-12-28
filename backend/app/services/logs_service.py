from datetime import UTC, datetime, timedelta
from json import dumps
from typing import Any

import httpx

from app.core.config import settings
from app.core.logging import log_failure
from app.core.telemetry import public_telemetry


UNAVAILABLE = {"mode": "unavailable", "rows": [], "error": "LOGS_UNAVAILABLE"}


def _severity_from_line(line: str) -> str:
    upper = line.upper()
    if "CRITICAL" in upper or "FATAL" in upper:
        return "CRITICAL"
    if "ERROR" in upper or "EXCEPTION" in upper or "TRACEBACK" in upper:
        return "ERROR"
    if "WARNING" in upper or "WARN" in upper:
        return "WARNING"
    return "INFO"


def _service_from_stream(stream: dict[str, Any]) -> str:
    return (
        stream.get("app")
        or stream.get("app_kubernetes_io_name")
        or stream.get("container")
        or stream.get("pod")
        or stream.get("job")
        or stream.get("namespace")
        or "cluster"
    )


def _build_query(namespace: str | None, search: str | None) -> str:
    selector = 'namespace=~".+"'
    if namespace:
        selector = f"namespace={dumps(namespace, ensure_ascii=False)}"
    query = f"{{{selector}}}"
    if search:
        query += " |= " + dumps(search, ensure_ascii=False)
    return query


def _loki_query(
    namespace: str | None, service: str | None, search: str | None, limit: int
) -> list[dict]:
    now = datetime.now(UTC)
    response = httpx.get(
        f"{settings.LOKI_URL.rstrip('/')}/loki/api/v1/query_range",
        params={
            "query": _build_query(namespace, search),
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

    rows = []
    for result in payload.get("data", {}).get("result", []):
        stream = result.get("stream", {})
        if namespace and stream.get("namespace") != namespace:
            continue
        service_name = _service_from_stream(stream)
        for timestamp_ns, message in result.get("values", []):
            detected_severity = _severity_from_line(message)
            if service and service_name != service:
                continue
            rows.append(
                {
                    "timestamp": datetime.fromtimestamp(
                        int(timestamp_ns) / 1_000_000_000, UTC
                    ).isoformat(),
                    "namespace": stream.get("namespace"),
                    "pod": stream.get("pod"),
                    "container": stream.get("container"),
                    "service": service_name,
                    "severity": detected_severity,
                    "message": public_telemetry(message),
                    "source": "loki",
                }
            )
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
        rows = _loki_query(selected_namespace, service, search, limit)
        if severity:
            rows = [row for row in rows if row["severity"].lower() == severity.lower()]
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
