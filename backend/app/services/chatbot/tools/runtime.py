"""Project-scoped live evidence from an explicitly registered Argo CD application.

No namespace-wide telemetry, no cluster-wide listing, no mutations. Reuse the
existing Kubernetes configuration but verify application and owner-chain scope
before querying a workload. Runtime is separately opt-in.
"""

import json
import math
import re
from datetime import UTC, datetime, timedelta
from time import monotonic

import httpx
from kubernetes import client as kube_client

from app.core.config import settings
from app.core.telemetry import public_telemetry
from app.services import argocd_service
from app.services.chatbot.tools.operations import text, stamp
from app.services.chatbot.context import redact
from app.services.kubernetes_service import kubernetes_service
from app.services.namespace_service import is_isolated_project, verify_project_namespace

MAX_DEPLOYMENTS = 3
MAX_PODS = 4
MAX_LIST = 50
MAX_LOG_LINES = 20
MAX_RESPONSE = 512_000
RUNTIME_DISABLED = "Live chatbot evidence is disabled"
MONITORING_DISABLED = "Monitoring is disabled for this project"
RUNS_ELSEWHERE = "This server does not run the app of this project"
RUNTIME_UNAVAILABLE = "Live integration unavailable"
DNS_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?$")
LABEL_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-/]{0,252}$")
LABEL_VALUE = re.compile(r"^[A-Za-z0-9_.-]{0,63}$")


class ScopeUnavailable(Exception):
    """A source cannot safely establish project identity."""


def _remaining(deadline):
    remaining = deadline - monotonic()
    if remaining < 0.1:
        raise ScopeUnavailable("Runtime evidence budget exhausted")
    return remaining


def _timeout(deadline):
    remaining = _remaining(deadline)
    return (min(2.0, remaining / 2), min(3.0, remaining / 2))


def _name(value):
    return isinstance(value, str) and bool(DNS_NAME.fullmatch(value))


def _metadata(obj):
    return getattr(obj, "metadata", None)


def _record(
    source, project, state, *, reason=None, details=None, minutes=None, origin="live"
):
    result = {
        "id": source,
        "source_type": source,
        "resource_id": project.id if project is not None else None,
        "name": source.title(),
        "environment": project.environment.value if project is not None else None,
        "origin": origin,
        "status": state,
        "reason": reason,
        "observed_at": datetime.now(UTC).isoformat(),
    }
    if minutes is not None:
        result["lookback_minutes"] = minutes
    if details:
        for key in (
            "window_start",
            "window_end",
            "observed_at_source",
            "application",
            "revision",
        ):
            if key in details:
                result[key] = details[key]
    return result, {**result, **(details or {})}


def _read_application(project, deadline):
    if not is_isolated_project(project):
        raise ScopeUnavailable("Project does not have a dedicated deployment namespace")
    namespace = verify_project_namespace(project, request_timeout=_timeout(deadline))
    app_name = argocd_service.app_name(project)
    if not _name(namespace) or not _name(app_name):
        raise ScopeUnavailable("Invalid application or namespace mapping")
    if not kubernetes_service._load_config():
        raise ScopeUnavailable("Kubernetes integration is unavailable")
    api = kube_client.CustomObjectsApi()
    data = api.get_namespaced_custom_object(
        group="argoproj.io",
        version="v1alpha1",
        namespace=settings.ARGOCD_NAMESPACE,
        plural="applications",
        name=app_name,
        _request_timeout=_timeout(deadline),
    )
    metadata = data.get("metadata") or {}
    application = argocd_service._application_from_crd(data)
    if (
        metadata.get("namespace") != settings.ARGOCD_NAMESPACE
        or not application["single_source"]
        or not argocd_service.application_belongs_to_project(application, project)
    ):
        raise ScopeUnavailable(
            "Application ownership or destination could not be verified"
        )
    return app_name, namespace, data


def _tracked(obj, app_name, namespace, name):
    metadata = _metadata(obj)
    if not metadata or metadata.namespace != namespace or metadata.name != name:
        return False
    if not metadata.uid:
        return False
    labels = metadata.labels or {}
    annotations = metadata.annotations or {}
    expected = f"{app_name}:apps/Deployment:{namespace}/{name}"
    # Annotation is stronger than an instance label; reject conflicting tracking.
    tracking = annotations.get("argocd.argoproj.io/tracking-id")
    if tracking is not None:
        return tracking == expected
    instance_values = [
        labels[key]
        for key in ("app.kubernetes.io/instance", "argocd.argoproj.io/instance")
        if key in labels
    ]
    return bool(instance_values) and all(value == app_name for value in instance_values)


def _owned_by(obj, kind, uids):
    return any(
        reference.kind == kind
        and reference.uid in uids
        and getattr(reference, "controller", False) is True
        for reference in (_metadata(obj).owner_references or [])
    )


def _selector(deployment):
    selector = deployment.spec.selector
    labels = selector.match_labels or {}
    if (
        not labels
        or len(labels) > 8
        or not all(
            LABEL_KEY.fullmatch(key) and LABEL_VALUE.fullmatch(value)
            for key, value in labels.items()
        )
    ):
        raise ScopeUnavailable("Workload selector cannot be safely resolved")
    return ",".join(f"{key}={value}" for key, value in sorted(labels.items()))


def _pod_info(pod):
    statuses = pod.status.container_statuses or []
    reasons = []
    for item in statuses[:8]:
        state = item.state
        if state:
            detail = state.waiting or state.terminated
            if detail and detail.reason:
                reasons.append(text(detail.reason))
    return {
        "name": pod.metadata.name,
        "created_at": stamp(pod.metadata.creation_timestamp),
        "phase": text(pod.status.phase),
        "restarts": sum(item.restart_count or 0 for item in statuses),
        "ready": sum(bool(item.ready) for item in statuses),
        "containers": len(statuses),
        "reasons": reasons,
    }


def _inventory_names(application, namespace):
    resources = (application.get("status") or {}).get("resources") or []
    names = sorted(
        {
            row.get("name")
            for row in resources
            if row.get("kind") == "Deployment"
            and row.get("group") == "apps"
            and row.get("namespace") == namespace
            and _name(row.get("name"))
        }
    )
    partial = len(names) > MAX_DEPLOYMENTS or any(
        row.get("kind") in {"StatefulSet", "DaemonSet", "Job", "Pod"}
        and row.get("namespace") == namespace
        for row in resources
    )
    return names[:MAX_DEPLOYMENTS], partial


def _deployment_pods(deployment, namespace, deadline):
    selector = _selector(deployment)
    replica_sets = kubernetes_service.apps.list_namespaced_replica_set(
        namespace,
        label_selector=selector,
        limit=MAX_LIST,
        _request_timeout=_timeout(deadline),
    )
    owned_rs = {
        rs.metadata.uid
        for rs in replica_sets.items
        if rs.metadata.namespace == namespace
        and rs.metadata.uid
        and _owned_by(rs, "Deployment", {deployment.metadata.uid})
    }
    partial = bool(getattr(replica_sets.metadata, "_continue", None))
    if not owned_rs:
        return {}, partial
    result = kubernetes_service.core.list_namespaced_pod(
        namespace,
        label_selector=selector,
        limit=MAX_LIST,
        _request_timeout=_timeout(deadline),
    )
    pods = {
        pod.metadata.name: _pod_info(pod)
        for pod in result.items
        if pod.metadata.namespace == namespace
        and _name(pod.metadata.name)
        and pod.metadata.uid
        and _owned_by(pod, "ReplicaSet", owned_rs)
        and pod.metadata.creation_timestamp is not None
    }
    return pods, partial or bool(getattr(result.metadata, "_continue", None))


def _inventory(app_name, namespace, application, deadline):
    names, partial = _inventory_names(application, namespace)
    workloads, pods = [], {}
    for name in names:
        try:
            deployment = kubernetes_service.apps.read_namespaced_deployment(
                name,
                namespace,
                _request_timeout=_timeout(deadline),
            )
            if not _tracked(deployment, app_name, namespace, name):
                partial = True
                continue
            workloads.append(
                {
                    "name": name,
                    "replicas": deployment.spec.replicas or 0,
                    "ready": deployment.status.ready_replicas or 0,
                    "available": deployment.status.available_replicas or 0,
                }
            )
            tracked, incomplete = _deployment_pods(deployment, namespace, deadline)
            pods.update(tracked)
            partial = partial or incomplete
        except Exception:
            partial = True
    return (
        workloads,
        [pods[name] for name in sorted(pods)[:MAX_PODS]],
        partial or len(pods) > MAX_PODS,
    )


def _http_json(url, params, deadline):
    # Fixed operators' endpoints only; bound response bytes and never follow redirects.
    with httpx.Client(
        timeout=min(_remaining(deadline), 4), follow_redirects=False, trust_env=False
    ) as client:
        with client.stream("GET", url, params=params) as response:
            response.raise_for_status()
            payload = bytearray()
            for chunk in response.iter_bytes():
                _remaining(deadline)
                payload.extend(chunk)
                if len(payload) > MAX_RESPONSE:
                    raise ScopeUnavailable("Telemetry response exceeded budget")
    data = json.loads(payload)
    if data.get("status") != "success":
        raise ScopeUnavailable("Telemetry query did not succeed")
    return data.get("data") or {}


def _window(pods, minutes, *, rate=False):
    if not pods:
        raise ScopeUnavailable("No verified currently running pod identities")
    now = datetime.now(UTC)
    starts = [datetime.fromisoformat(pod["created_at"]) for pod in pods]
    if any(start.tzinfo is None for start in starts):
        raise ScopeUnavailable("Pod creation timestamp is not trustworthy")
    start = max(now - timedelta(minutes=minutes), *starts)
    if rate:
        start += timedelta(minutes=5)
    if start >= now:
        raise ScopeUnavailable(
            "Verified pods are too recent for the requested evidence window"
        )
    return start, now


def _pod_selector(namespace, pods):
    # Names were DNS-validated and originate in the verified owner chain.
    regex = "^(" + "|".join(re.escape(pod["name"]) for pod in pods) + ")$"
    return f"namespace={json.dumps(namespace)},pod=~{json.dumps(regex)}"


def _metric_values(data, namespace, allowed, start, end):
    values = []
    partial = False
    for row in data.get("result") or []:
        labels = row.get("metric") or {}
        if labels.get("namespace") != namespace or labels.get("pod") not in allowed:
            partial = True
            continue
        points = [
            {
                "timestamp": datetime.fromtimestamp(float(ts), UTC).isoformat(),
                "value": round(float(v), 3),
            }
            for ts, v in (row.get("values") or [])[:15]
            if start.timestamp() <= float(ts) <= end.timestamp()
            and math.isfinite(float(v))
        ]
        if points:
            values.append(
                {
                    "pod": labels["pod"],
                    "sample_count": len(points),
                    "minimum": min(point["value"] for point in points),
                    "maximum": max(point["value"] for point in points),
                    "latest": points[-1],
                    "recent_points": points[-3:],
                }
            )
    return values, partial or len({row["pod"] for row in values}) != len(allowed)


def _metrics(namespace, pods, minutes, deadline):
    if settings.MONITORING_MODE != "prometheus":
        raise ScopeUnavailable(
            "Live Prometheus is not configured; sample metrics were not used"
        )
    start, end = _window(pods, minutes, rate=True)
    selector = _pod_selector(namespace, pods)
    container = selector + ',container!="",container!="POD",image!=""'
    queries = {
        "cpu_cores": f"sum by (namespace,pod) (rate(container_cpu_usage_seconds_total{{{container}}}[5m]))",
        "memory_mib": f"sum by (namespace,pod) (container_memory_working_set_bytes{{{container}}}) / 1048576",
        "container_restarts": f"sum by (namespace,pod) (kube_pod_container_status_restarts_total{{{selector}}})",
    }
    allowed = {pod["name"] for pod in pods}
    series = {}
    partial = False
    for metric, query in queries.items():
        try:
            data = _http_json(
                settings.PROMETHEUS_URL.rstrip("/") + "/api/v1/query_range",
                {
                    "query": query,
                    "start": start.timestamp(),
                    "end": end.timestamp(),
                    "step": "300",
                },
                deadline,
            )
            values, incomplete = _metric_values(data, namespace, allowed, start, end)
            if values:
                series[metric] = values[:MAX_PODS]
            partial = partial or incomplete
        except Exception:
            partial = True
    if not series:
        raise ScopeUnavailable("No scoped metric samples were returned")
    return {
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "series": series,
    }, partial


def _safe_log(value):
    value = str(value)
    sanitized = public_telemetry(value)
    if sanitized != value or redact(value) != value:
        return "[REDACTED]"
    return text(value, 400)


def _logs(namespace, pods, minutes, deadline):
    if settings.LOGS_MODE != "loki":
        raise ScopeUnavailable("Live Loki is not configured; sample logs were not used")
    start, end = _window(pods, minutes)
    allowed = {pod["name"] for pod in pods}
    data = _http_json(
        settings.LOKI_URL.rstrip("/") + "/loki/api/v1/query_range",
        {
            "query": "{" + _pod_selector(namespace, pods) + "}",
            "start": int(start.timestamp() * 1e9),
            "end": int(end.timestamp() * 1e9),
            "limit": MAX_LOG_LINES,
            "direction": "BACKWARD",
        },
        deadline,
    )
    rows = []
    partial = False
    for row in data.get("result") or []:
        stream = row.get("stream") or {}
        if stream.get("namespace") != namespace or stream.get("pod") not in allowed:
            partial = True
            continue
        for ts, message in row.get("values") or []:
            observed = datetime.fromtimestamp(int(ts) / 1e9, UTC)
            if not start <= observed <= end:
                partial = True
                continue
            rows.append(
                {
                    "pod": stream["pod"],
                    "timestamp": observed.isoformat(),
                    "message": _safe_log(message),
                }
            )
    rows.sort(key=lambda row: row["timestamp"], reverse=True)
    return {
        "window_start": start.isoformat(),
        "window_end": end.isoformat(),
        "logs": rows[:MAX_LOG_LINES],
    }, partial


def collect_runtime(project, source, minutes, here=True):
    """One requested source per turn. Never substitute mock or other project data."""
    if project is None:
        return _record(source, project, "unavailable", reason="Select a project")
    if not settings.CHATBOT_RUNTIME_ENABLED:
        return _record(source, project, "unavailable", reason=RUNTIME_DISABLED)
    if not here:
        return _record(source, project, "unavailable", reason=RUNS_ELSEWHERE)
    if source in {"monitoring", "logs"} and not project.monitoring_enabled:
        return _record(
            source,
            project,
            "unavailable",
            reason=MONITORING_DISABLED,
        )
    deadline = monotonic() + settings.CHATBOT_RUNTIME_BUDGET_SECONDS
    try:
        app_name, namespace, application = _read_application(project, deadline)
        if source == "gitops":
            status = application.get("status") or {}
            operation = status.get("operationState") or {}
            return _record(
                source,
                project,
                "ok",
                details={
                    "application": app_name,
                    "namespace": namespace,
                    "sync": text((status.get("sync") or {}).get("status")) or "unknown",
                    "health": text((status.get("health") or {}).get("status"))
                    or "unknown",
                    "revision": text((status.get("sync") or {}).get("revision")),
                    "operation_phase": text(operation.get("phase")),
                    "observed_at_source": text(status.get("reconciledAt")),
                },
            )
        workloads, pods, partial = _inventory(
            app_name, namespace, application, deadline
        )
        if source == "kubernetes":
            if not workloads:
                raise ScopeUnavailable("No verified supported tracked deployments")
            return _record(
                source,
                project,
                "partial" if partial else "ok",
                details={
                    "namespace": namespace,
                    "workloads": workloads,
                    "pods": pods,
                },
                reason="Inventory incomplete" if partial else None,
            )
        if source not in {"monitoring", "logs"}:
            raise ScopeUnavailable("Unsupported live evidence source")
        return _scoped_source(
            project, source, namespace, pods, minutes, partial, deadline
        )
    except ScopeUnavailable as exc:
        return _record(source, project, "unavailable", reason=str(exc), minutes=minutes)
    except Exception:
        # Do not expose upstream response bodies, credentials or resource names.
        return _record(
            source,
            project,
            "unavailable",
            reason=RUNTIME_UNAVAILABLE,
            minutes=minutes,
        )


def _scoped_source(project, source, namespace, pods, minutes, partial, deadline):
    try:
        collector = _metrics if source == "monitoring" else _logs
        details, incomplete = collector(namespace, pods, minutes, deadline)
        return _record(
            source,
            project,
            "partial" if partial or incomplete else "ok",
            minutes=minutes,
            details=details,
            reason="Only verified available samples are shown"
            if partial or incomplete
            else None,
        )
    except ScopeUnavailable as exc:
        return _record(source, project, "unavailable", reason=str(exc), minutes=minutes)
    except Exception:
        return _record(
            source,
            project,
            "unavailable",
            reason=RUNTIME_UNAVAILABLE,
            minutes=minutes,
        )


def _diagnosis_unavailable(project, minutes, reason):
    return [
        _record(source, project, "unavailable", minutes=minutes, reason=reason)
        for source in ("monitoring", "logs")
    ]


def collect_runtime_diagnosis(project, minutes):
    """Reuse one verified inventory and a single runtime budget for both sources."""
    if not settings.CHATBOT_RUNTIME_ENABLED:
        return _diagnosis_unavailable(project, minutes, RUNTIME_DISABLED)
    if not project.monitoring_enabled:
        return _diagnosis_unavailable(project, minutes, MONITORING_DISABLED)
    deadline = monotonic() + settings.CHATBOT_RUNTIME_BUDGET_SECONDS
    try:
        app_name, namespace, application = _read_application(project, deadline)
        _, pods, partial = _inventory(app_name, namespace, application, deadline)
    except ScopeUnavailable as exc:
        return _diagnosis_unavailable(project, minutes, str(exc))
    except Exception:
        return _diagnosis_unavailable(project, minutes, RUNTIME_UNAVAILABLE)
    # Reserve part of the remaining budget for logs even when Prometheus is slow.
    metric_deadline = (monotonic() + deadline) / 2
    return [
        _scoped_source(
            project, "monitoring", namespace, pods, minutes, partial, metric_deadline
        ),
        _scoped_source(project, "logs", namespace, pods, minutes, partial, deadline),
    ]
