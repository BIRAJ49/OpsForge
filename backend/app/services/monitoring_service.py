from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from json import dumps
from math import isfinite
from typing import Any

import httpx
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.logging import log_failure
from app.core.telemetry import public_telemetry
from app.models.project import Project
from app.services import argocd_service
from app.services.namespace_service import is_isolated_project, verify_project_namespace


def _mock_series(name: str, base: int) -> list[dict]:
    now = datetime.now(UTC)
    return [
        {
            "timestamp": (now - timedelta(minutes=(5 - i) * 5)).isoformat(),
            "value": base + ((i * 7) % 18),
        }
        for i in range(6)
    ]


def _mock_metric(metric_name: str) -> dict:
    bases = {
        "cpu": 55,
        "memory": 68,
        "request-rate": 0,
        "error-rate": 0,
        "latency": 0,
        "restarts": 1,
    }
    return {
        "metric": metric_name,
        "mode": "mock",
        "data": _mock_series(metric_name, bases.get(metric_name, 10)),
    }


def _prometheus_get(path: str, params: dict[str, Any]) -> dict:
    response = httpx.get(
        f"{settings.PROMETHEUS_URL.rstrip('/')}{path}",
        params=params,
        timeout=settings.PROMETHEUS_QUERY_TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    payload = response.json()
    if payload.get("status") != "success":
        raise RuntimeError(payload.get("error") or "Prometheus query failed")
    return payload["data"]


def _query_value(query: str) -> float | None:
    data = _prometheus_get("/api/v1/query", {"query": query})
    result = data.get("result") or []
    if len(result) > 1:
        raise ValueError("Expected one aggregate metric")
    if not result:
        return None
    value = float(result[0]["value"][1])
    return round(value, 2) if isfinite(value) else None


def _query_range(metric_name: str, query: str) -> dict:
    return {
        "metric": metric_name,
        **_scoped_range(query, datetime.now(UTC), step="5m"),
    }


PROMETHEUS_QUERIES = {
    "cpu": '100 * sum(rate(container_cpu_usage_seconds_total{container!="",image!=""}[5m])) / sum(machine_cpu_cores)',
    "memory": '100 * sum(container_memory_working_set_bytes{container!="",image!=""}) / sum(machine_memory_bytes)',
    "request-rate": "sum(rate(apiserver_request_total[5m])) * 60",
    # Without errors there is no series to add up. Without requests there is no share.
    "error-rate": '100 * (sum(rate(apiserver_request_total{code=~"5.."}[5m])) or vector(0)) / sum(rate(apiserver_request_total[5m]))',
    "latency": "histogram_quantile(0.95, sum(rate(apiserver_request_duration_seconds_bucket[5m])) by (le)) * 1000",
    "restarts": "sum(increase(kube_pod_container_status_restarts_total[5m]))",
}


SUMMARY_METRICS = {
    "cpu_usage": "cpu",
    "memory_usage": "memory",
    "request_rate": "request-rate",
    "error_rate": "error-rate",
    "api_latency_ms": "latency",
    "pod_restarts": "restarts",
}


def _monitoring_mode() -> str:
    if settings.MONITORING_MODE == "prometheus":
        return "prometheus"
    if settings.MONITORING_MODE == "mock" and settings.APP_ENV in {
        "development",
        "test",
    }:
        return "mock"
    return "disabled"


def _missing_overview(mode: str) -> dict:
    return {
        "mode": mode,
        **dict.fromkeys(SUMMARY_METRICS),
        "active_alerts": None,
        "service_health": [],
    }


def overview() -> dict:
    mode = _monitoring_mode()
    if mode == "mock":
        return {
            "mode": mode,
            "cpu_usage": 63,
            "memory_usage": 71,
            "request_rate": 0,
            "error_rate": 0,
            "api_latency_ms": 0,
            "pod_restarts": 4,
            "active_alerts": 0,
            "service_health": [],
        }
    if mode == "disabled":
        return _missing_overview(mode)
    try:
        summary = {
            field: _query_value(PROMETHEUS_QUERIES[metric_name])
            for field, metric_name in SUMMARY_METRICS.items()
        }
    except Exception as exc:
        log_failure("Prometheus query failed", exc)
        return _missing_overview("unavailable")

    try:
        alert_count = len(alerts())
    except HTTPException:
        alert_count = None
    return {
        "mode": "prometheus"
        if any(v is not None for v in summary.values())
        else "empty",
        **summary,
        "active_alerts": alert_count,
        "service_health": [],
    }


def metric(metric_name: str) -> dict:
    mode = _monitoring_mode()
    query = PROMETHEUS_QUERIES.get(metric_name)
    if mode == "mock" and query:
        return _mock_metric(metric_name)
    if mode == "disabled" or not query:
        return {"metric": metric_name, "mode": "disabled", "data": []}
    return _query_range(metric_name, query)


def alerts() -> list[dict]:
    mode = _monitoring_mode()
    if mode == "mock":
        return []
    if mode == "disabled":
        raise HTTPException(503, "Live alerts unavailable")
    try:
        data = _prometheus_get("/api/v1/alerts", {})
        return [
            {
                "name": alert.get("labels", {}).get("alertname", "PrometheusAlert"),
                "severity": alert.get("labels", {}).get("severity", "warning"),
                "service": alert.get("labels", {}).get("service")
                or alert.get("labels", {}).get("namespace", "cluster"),
                "status": alert.get("state", "firing"),
                "summary": public_telemetry(
                    alert.get("annotations", {}).get("summary") or ""
                ),
            }
            for alert in data.get("alerts", [])
            if alert.get("state") == "firing"
        ]
    except Exception as exc:
        log_failure("Prometheus query failed", exc)
        raise HTTPException(503, "Live alerts unavailable") from None


def _project_queries(namespace: str) -> dict[str, str]:
    selector = f'namespace={dumps(namespace)},container!="",container!="POD",image!=""'
    return {
        "cpu_cores": f"sum(rate(container_cpu_usage_seconds_total{{{selector}}}[5m]))",
        "memory_mib": f"sum(container_memory_working_set_bytes{{{selector}}}) / 1048576",
        "restarts": f"sum(increase(kube_pod_container_status_restarts_total{{namespace={dumps(namespace)}}}[5m]))",
    }


def _project_http_queries(namespace: str) -> dict[str, str]:
    # These labels must be assigned by a trusted scrape configuration, not by
    # the app exporting metrics. The opt-in is disabled until that is verified.
    selector = f'namespace={dumps(namespace)},opsforge_scope="project-http"'
    counter = "opsforge_project_http_requests_total"
    valid_status = ',status_code=~"[1-5][0-9][0-9]"'
    total = f"sum(rate({counter}{{{selector}{valid_status}}}[5m]))"
    failures = f'sum(rate({counter}{{{selector},status_code=~"5.."}}[5m]))'
    buckets = f"opsforge_project_http_request_duration_seconds_bucket{{{selector}}}"
    return {
        "requests_per_minute": f"60 * {total}",
        # A missing 5xx series is zero only if instrumented requests exist.
        # A zero denominator yields no error-rate observation.
        "error_rate_percent": f"100 * ({failures} or 0 * {total}) / ({total} > 0)",
        "p95_latency_ms": f"1000 * histogram_quantile(0.95, sum by (le) (rate({buckets}[5m])))",
    }


def _metrics_mode(metrics: dict) -> str:
    modes = {metric["mode"] for metric in metrics.values()}
    if "prometheus" in modes:
        return "prometheus"
    if "empty" in modes:
        return "empty"
    return "unavailable"


def _scoped_range(query: str, now: datetime, step: str = "2m") -> dict:
    try:
        data = _prometheus_get(
            "/api/v1/query_range",
            {
                "query": query,
                "start": (now - timedelta(minutes=30)).timestamp(),
                "end": now.timestamp(),
                "step": step,
            },
        )
        results = data.get("result") or []
        if len(results) > 1:
            raise ValueError("Expected one aggregate series")
        points = []
        for timestamp, raw in results[0].get("values", []) if results else []:
            value = float(raw)
            if isfinite(value):
                points.append(
                    {
                        "timestamp": datetime.fromtimestamp(
                            float(timestamp), UTC
                        ).isoformat(),
                        "value": round(value, 3),
                    }
                )
        return {"mode": "prometheus" if points else "empty", "data": points}
    except Exception as exc:
        log_failure("Prometheus range unavailable", exc)
        return {"mode": "unavailable", "data": []}


def _alert_occurrence(item: dict, namespace: str) -> tuple[str | None, str | None]:
    """Identify an observed occurrence without returning arbitrary metric labels."""
    try:
        started = datetime.fromisoformat(item.get("activeAt") or "")
    except (TypeError, ValueError):
        return None, None
    if started.tzinfo is None:
        return None, None
    observed = started.astimezone(UTC).isoformat()
    labels = item.get("labels", {})
    identity = {
        key: labels.get(key)
        for key in (
            "alertname",
            "service",
            "deployment",
            "statefulset",
            "pod",
            "container",
        )
    }
    identity.update(namespace=namespace, active_at=observed)
    return sha256(dumps(identity, sort_keys=True).encode()).hexdigest(), observed


def _project_alert_row(item: dict, namespace: str) -> dict:
    labels = item.get("labels", {})
    alert_id, started = _alert_occurrence(item, namespace)
    service = (
        labels.get("service")
        or labels.get("deployment")
        or labels.get("statefulset")
        or labels.get("pod")
        or namespace
    )
    return {
        "id": alert_id,
        "active_at": started,
        "name": public_telemetry(labels.get("alertname") or "PrometheusAlert")[:255],
        "severity": public_telemetry(labels.get("severity") or "warning")[:30],
        "service": public_telemetry(service)[:160],
        "status": "firing",
        "summary": public_telemetry(item.get("annotations", {}).get("summary") or "")[
            :1000
        ],
    }


def _project_alerts(namespace: str) -> dict:
    try:
        data = _prometheus_get("/api/v1/alerts", {})
        return {
            "mode": "prometheus",
            "items": [
                _project_alert_row(item, namespace)
                for item in data.get("alerts", [])
                if item.get("state") == "firing"
                and item.get("labels", {}).get("namespace") == namespace
            ],
        }
    except Exception as exc:
        log_failure("Project alerts unavailable", exc)
        return {"mode": "unavailable", "items": []}


def project_telemetry(project: Project) -> dict:
    unavailable = {
        "metrics_mode": "unavailable",
        "metrics": {},
        "http_metrics_mode": "unavailable",
        "http_metrics": {},
        "alerts_mode": "unavailable",
        "alerts": [],
    }
    if settings.MONITORING_MODE != "prometheus" or not is_isolated_project(project):
        return unavailable
    try:
        namespace = verify_project_namespace(project)
    except HTTPException:
        return unavailable
    now = datetime.now(UTC)
    # A fixed set of scoped queries; no caller/model-supplied PromQL or namespace.
    with ThreadPoolExecutor(max_workers=4) as pool:
        pending = {
            name: pool.submit(_scoped_range, query, now)
            for name, query in _project_queries(namespace).items()
        }
        alert_future = pool.submit(_project_alerts, namespace)
        http_pending = {}
        if settings.PROJECT_HTTP_METRICS_ENABLED:
            http_pending = {
                name: pool.submit(_scoped_range, query, now)
                for name, query in _project_http_queries(namespace).items()
            }
        metrics = {name: future.result() for name, future in pending.items()}
        alert_result = alert_future.result()
        http_metrics = {name: future.result() for name, future in http_pending.items()}
    return {
        "metrics_mode": _metrics_mode(metrics),
        "metrics": metrics,
        "http_metrics_mode": _metrics_mode(http_metrics)
        if settings.PROJECT_HTTP_METRICS_ENABLED
        else "disabled",
        "http_metrics": http_metrics,
        "alerts_mode": alert_result["mode"],
        "alerts": alert_result["items"],
    }


async def project_overview(project: Project, here: bool = True) -> dict:
    """Combine owned Argo health with verified namespace-scoped telemetry only.

    The cluster is not asked about a project that does not run `here`.
    """
    result = {
        "project_id": project.id,
        "mode": "disabled",
        "observed_at": datetime.now(UTC).isoformat(),
        "application": None,
        "resources": [],
        "metrics_mode": "unavailable",
        "metrics": {},
        "http_metrics_mode": "unavailable",
        "http_metrics": {},
        "alerts_mode": "unavailable",
        "alerts": [],
    }
    if not project.monitoring_enabled:
        return result

    application = await argocd_service.status(project) if here else {}
    if not application.get("registered"):
        return {**result, "mode": "not_connected"}
    telemetry = await run_in_threadpool(project_telemetry, project)

    return {
        **result,
        **telemetry,
        "observed_at": datetime.now(UTC).isoformat(),
        "mode": application.get("mode") or "argocd",
        "application": {
            key: application.get(key)
            for key in (
                "app_name",
                "destination_namespace",
                "sync_status",
                "health_status",
                "current_revision",
                "last_synced_revision",
                "failure_reason",
                "operation_phase",
                "last_sync_time",
            )
        },
        "resources": application.get("resources", []),
    }
