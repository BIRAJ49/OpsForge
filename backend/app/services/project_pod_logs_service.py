"""Bounded, namespaced Kubernetes pod logs; no Loki or sample fallback."""

import re
from datetime import UTC, datetime

from fastapi import HTTPException
from kubernetes.client import ApiException
from urllib3.exceptions import HTTPError

from app.core.logging import log_failure
from app.core.telemetry import public_telemetry
from app.models.project import Project
from app.schemas.project_logs import PodLogQuery
from app.services.chatbot.context import redact
from app.services.kubernetes_service import kubernetes_service
from app.services.namespace_service import verify_project_namespace

PAGE_LIMIT = 100
MAX_BYTES = 64 * 1024
REQUEST_TIMEOUT = (3, 8)
UNAVAILABLE = "unavailable"
PEM_START = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
PEM_END = re.compile(r"-----END [A-Z ]*PRIVATE KEY-----")


def _verified_scope(project: Project) -> tuple[str | None, str]:
    if not project.monitoring_enabled:
        return None, "disabled"
    try:
        namespace = verify_project_namespace(project, request_timeout=REQUEST_TIMEOUT)
        return namespace, "kubernetes"
    except HTTPException as exc:
        log_failure("Pod log namespace unavailable", exc)
        return None, "not_connected" if exc.status_code == 409 else UNAVAILABLE
    except (ApiException, HTTPError) as exc:
        log_failure("Pod log namespace unavailable", exc)
        return None, UNAVAILABLE


def _container_names(pod) -> list[str]:
    return sorted(
        {
            container.name
            for containers in (pod.spec.containers, pod.spec.init_containers)
            for container in containers or []
        }
    )


def _check_pod(pod, namespace: str, name: str | None = None) -> None:
    if pod.metadata.namespace != namespace or (
        name is not None and pod.metadata.name != name
    ):
        raise HTTPException(502, "Unexpected pod scope")


def targets(project: Project) -> dict:
    namespace, mode = _verified_scope(project)
    base = {"mode": mode, "targets": [], "truncated": False}
    if namespace is None:
        return base
    try:
        page = kubernetes_service.core.list_namespaced_pod(
            namespace, limit=PAGE_LIMIT, _request_timeout=REQUEST_TIMEOUT
        )
        rows = []
        for pod in page.items[:PAGE_LIMIT]:
            _check_pod(pod, namespace)
            rows.append({"pod": pod.metadata.name, "containers": _container_names(pod)})
        return {
            **base,
            "targets": sorted(rows, key=lambda row: row["pod"]),
            "truncated": bool(page.metadata and page.metadata._continue)
            or len(page.items) > PAGE_LIMIT,
        }
    except (ApiException, HTTPError, HTTPException) as exc:
        log_failure("Pod log targets unavailable", exc)
        return {**base, "mode": UNAVAILABLE}


def _parse_line(line: str) -> dict | None:
    stamp, separator, message = line.partition(" ")
    if not separator:
        return None
    try:
        observed = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if observed.tzinfo is None:
        return None
    return {
        "timestamp": observed.astimezone(UTC).isoformat(),
        "message": message,
    }


def _parse_tail(raw: str, limit: int) -> tuple[list[dict], bool]:
    byte_count = len(raw.encode("utf-8"))
    if byte_count > MAX_BYTES:
        raise HTTPException(502, "Unexpected pod log size")
    lines = raw.splitlines()
    rows = []
    inside_key = False
    for line in lines:
        private_key_line = inside_key or bool(PEM_START.search(line))
        inside_key = private_key_line and not PEM_END.search(line)
        row = _parse_line(line)
        if row is None:
            continue
        message = row["message"]
        if (
            private_key_line
            or public_telemetry(message) != message
            or redact(message) != message
        ):
            row["message"] = "[REDACTED]"
        rows.append(row)
    possibly_truncated = (
        len(lines) >= limit or byte_count >= MAX_BYTES or len(rows) != len(lines)
    )
    return rows[-limit:], possibly_truncated


def _read_tail(namespace: str, query: PodLogQuery) -> str:
    core = kubernetes_service.core
    pod = core.read_namespaced_pod(
        query.pod, namespace, _request_timeout=REQUEST_TIMEOUT
    )
    _check_pod(pod, namespace, query.pod)
    if query.container not in _container_names(pod):
        raise HTTPException(404, "Container not found in project pod")
    return core.read_namespaced_pod_log(
        name=query.pod,
        namespace=namespace,
        container=query.container,
        previous=query.previous,
        timestamps=True,
        since_seconds=query.minutes * 60,
        tail_lines=query.limit,
        limit_bytes=MAX_BYTES,
        _request_timeout=REQUEST_TIMEOUT,
    )


def pod_logs(project: Project, query: PodLogQuery) -> dict:
    namespace, mode = _verified_scope(project)
    base = {"mode": mode, "rows": [], "truncated": False}
    if namespace is None:
        return base
    try:
        rows, truncated = _parse_tail(_read_tail(namespace, query), query.limit)
        return {**base, "rows": rows, "truncated": truncated}
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(404, "Project pod or log not found") from None
        log_failure("Project pod logs unavailable", exc)
    except HTTPException as exc:
        if exc.status_code == 404:
            raise
        log_failure("Project pod logs unavailable", exc)
    except HTTPError as exc:
        log_failure("Project pod logs unavailable", exc)
    return {**base, "mode": UNAVAILABLE}
