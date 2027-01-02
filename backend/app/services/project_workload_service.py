"""Read-only workload observations for a verified, dedicated project namespace."""

from datetime import UTC, datetime

from fastapi import HTTPException
from kubernetes.client import ApiException
from urllib3.exceptions import HTTPError

from app.core.logging import log_failure
from app.models.project import Project
from app.services.kubernetes_service import kubernetes_service
from app.services.namespace_service import verify_project_namespace

PAGE_LIMIT = 200
REQUEST_TIMEOUT = (3, 8)
KNOWN_REASONS = {
    "CrashLoopBackOff",
    "ImagePullBackOff",
    "ErrImagePull",
    "CreateContainerConfigError",
    "CreateContainerError",
    "RunContainerError",
    "OOMKilled",
    "ContainerCannotRun",
    "Error",
}


def _pod_state(pod) -> str:
    if pod.metadata.deletion_timestamp:
        return "Terminating"
    if pod.status is None:
        return "Unknown"
    for container in pod.status.container_statuses or []:
        state = container.state
        condition = state and (state.waiting or state.terminated)
        if condition and condition.reason in KNOWN_REASONS:
            return condition.reason
    return pod.status.phase or "Unknown"


def _pod_row(pod) -> dict:
    conditions = pod.status.conditions if pod.status else None
    containers = pod.status.container_statuses if pod.status else None
    ready = any(
        condition.type == "Ready" and condition.status == "True"
        for condition in conditions or []
    )
    return {
        "name": pod.metadata.name,
        "state": _pod_state(pod),
        "ready": ready and not bool(pod.metadata.deletion_timestamp),
        "restarts": sum(container.restart_count or 0 for container in containers)
        if containers is not None
        else None,
    }


def _controller_state(controller, available: int | None, desired: int) -> str:
    if controller.metadata.deletion_timestamp:
        return "Terminating"
    if controller.status is None:
        return "Unknown"
    if (controller.status.observed_generation or 0) < (
        controller.metadata.generation or 0
    ):
        return "Reconciling"
    if desired == 0:
        return "Scaled down"
    return (
        "Available"
        if available is not None and available >= desired
        else "Unavailable replicas"
    )


def _controller_row(controller, kind: str) -> dict:
    desired = controller.spec.replicas if controller.spec.replicas is not None else 1
    ready = (controller.status.ready_replicas or 0) if controller.status else None
    available = (
        (controller.status.available_replicas or 0) if controller.status else None
    )
    return {
        "id": f"{kind}/{controller.metadata.name}",
        "kind": kind,
        "name": controller.metadata.name,
        "desired": desired,
        "ready": ready,
        "available": available,
        "state": _controller_state(controller, available, desired),
    }


def _namespace_items(page, namespace: str) -> list:
    # Defend against unexpectedly broad upstream responses as well as request scoping.
    if any(item.metadata.namespace != namespace for item in page.items):
        raise HTTPException(502, "Unexpected workload scope")
    return page.items


def _list_workloads(namespace: str) -> dict:
    options = {"limit": PAGE_LIMIT, "_request_timeout": REQUEST_TIMEOUT}
    pods = kubernetes_service.core.list_namespaced_pod(namespace, **options)
    deployments = kubernetes_service.apps.list_namespaced_deployment(
        namespace, **options
    )
    statefulsets = kubernetes_service.apps.list_namespaced_stateful_set(
        namespace, **options
    )
    controllers = [
        _controller_row(item, kind)
        for page, kind in (
            (deployments, "Deployment"),
            (statefulsets, "StatefulSet"),
        )
        for item in _namespace_items(page, namespace)
    ]
    return {
        "pods": [_pod_row(pod) for pod in _namespace_items(pods, namespace)],
        "controllers": controllers,
        "truncated": any(
            bool(page.metadata and page.metadata._continue)
            for page in (pods, deployments, statefulsets)
        ),
    }


def project_workloads(project: Project, here: bool = True) -> dict:
    """Never fall back to cluster-wide or synthetic workload data."""
    result = {
        "project_id": project.id,
        "mode": "disabled",
        "observed_at": None,
        "pods": [],
        "controllers": [],
        "truncated": False,
    }
    if not project.monitoring_enabled:
        return result
    if not here:
        return {**result, "mode": "not_connected"}
    try:
        namespace = verify_project_namespace(project)
        workloads = _list_workloads(namespace)
    except (HTTPException, ApiException, HTTPError) as exc:
        log_failure("Project workload observation unavailable", exc)
        return {**result, "mode": "unavailable"}
    return {
        **result,
        **workloads,
        "mode": "live",
        "observed_at": datetime.now(UTC).isoformat(),
    }
