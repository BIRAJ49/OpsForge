from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from kubernetes import client as kube
from kubernetes.client import ApiException

from app.services import project_workload_service as service
from app.services.namespace_service import new_project_namespace
from app.tests.test_project_operations import _create_project, _token


@pytest.fixture
def project():
    return SimpleNamespace(
        id=42,
        namespace=new_project_namespace("dev"),
        environment="dev",
        monitoring_enabled=True,
    )


def _pod(namespace, *, reason=None, ready=False, terminating=False, status=True):
    return kube.V1Pod(
        metadata=kube.V1ObjectMeta(
            name="api-pod",
            namespace=namespace,
            deletion_timestamp="2026-12-25T00:00:00Z" if terminating else None,
        ),
        status=kube.V1PodStatus(
            phase="Running",
            conditions=[
                kube.V1PodCondition(type="Ready", status="True" if ready else "False")
            ],
            container_statuses=[
                kube.V1ContainerStatus(
                    name="api",
                    image="api",
                    image_id="sha",
                    ready=ready,
                    restart_count=3,
                    state=kube.V1ContainerState(
                        waiting=kube.V1ContainerStateWaiting(reason=reason)
                    )
                    if reason
                    else None,
                )
            ],
        )
        if status
        else None,
    )


def _controller(
    namespace,
    *,
    desired=2,
    available=1,
    generation=1,
    observed=1,
    terminating=False,
    status=True,
):
    return SimpleNamespace(
        metadata=SimpleNamespace(
            name="api",
            namespace=namespace,
            generation=generation,
            deletion_timestamp="now" if terminating else None,
        ),
        spec=SimpleNamespace(replicas=desired),
        status=SimpleNamespace(
            ready_replicas=available,
            available_replicas=available,
            observed_generation=observed,
        )
        if status
        else None,
    )


def _page(items, continuation=None):
    return SimpleNamespace(
        items=items, metadata=SimpleNamespace(_continue=continuation)
    )


@pytest.fixture
def cluster(monkeypatch, project):
    core = Mock()
    apps = Mock()
    monkeypatch.setattr(service.kubernetes_service, "core", core)
    monkeypatch.setattr(service.kubernetes_service, "apps", apps)
    proof = Mock(return_value=project.namespace)
    monkeypatch.setattr(service, "verify_project_namespace", proof)
    core.list_namespaced_pod.return_value = _page(
        [_pod(project.namespace, reason="CrashLoopBackOff")]
    )
    apps.list_namespaced_deployment.return_value = _page(
        [_controller(project.namespace)]
    )
    apps.list_namespaced_stateful_set.return_value = _page(
        [_controller(project.namespace, desired=0, available=0)], "next"
    )
    return core, apps, proof


def test_workload_snapshot_only_queries_verified_namespace(project, cluster):
    core, apps, proof = cluster
    snapshot = service.project_workloads(project)
    assert snapshot["mode"] == "live"
    assert snapshot["observed_at"]
    assert snapshot["truncated"] is True
    assert snapshot["pods"] == [
        {"name": "api-pod", "state": "CrashLoopBackOff", "ready": False, "restarts": 3}
    ]
    assert [row["state"] for row in snapshot["controllers"]] == [
        "Unavailable replicas",
        "Scaled down",
    ]
    assert snapshot["controllers"][0]["available"] == 1
    proof.assert_called_once_with(project)
    for method in (
        core.list_namespaced_pod,
        apps.list_namespaced_deployment,
        apps.list_namespaced_stateful_set,
    ):
        method.assert_called_once_with(
            project.namespace, limit=200, _request_timeout=service.REQUEST_TIMEOUT
        )
    core.list_pod_for_all_namespaces.assert_not_called()


@pytest.mark.parametrize(
    "options,state,ready,restarts",
    [
        ({"ready": True}, "Running", True, 3),
        ({"terminating": True, "ready": True}, "Terminating", False, 3),
        ({"reason": "untrusted-secret=value"}, "Running", False, 3),
        ({"status": False}, "Unknown", False, None),
    ],
)
def test_pod_state_does_not_expose_untrusted_reason(
    project, options, state, ready, restarts
):
    row = service._pod_row(_pod(project.namespace, **options))
    assert (row["state"], row["ready"], row["restarts"]) == (state, ready, restarts)


@pytest.mark.parametrize(
    "options,state",
    [
        ({"desired": 2, "available": 2}, "Available"),
        ({"desired": None, "available": 1}, "Available"),
        ({"generation": 2, "observed": 1}, "Reconciling"),
        ({"terminating": True}, "Terminating"),
        ({"status": False}, "Unknown"),
    ],
)
def test_controller_state_distinguishes_readiness_from_reconciliation(
    project, options, state
):
    row = service._controller_row(
        _controller(project.namespace, **options), "Deployment"
    )
    assert row["state"] == state


def test_disabled_and_unverified_projects_do_not_query_workloads(project, cluster):
    core, apps, proof = cluster
    project.monitoring_enabled = False
    assert service.project_workloads(project)["mode"] == "disabled"
    proof.assert_not_called()
    project.monitoring_enabled = True
    proof.side_effect = HTTPException(409, "ownership unavailable")
    assert service.project_workloads(project)["mode"] == "unavailable"
    core.list_namespaced_pod.assert_not_called()
    apps.list_namespaced_deployment.assert_not_called()


@pytest.mark.parametrize("failure", ["foreign", "api"])
def test_invalid_cluster_data_does_not_return_partial_inventory(
    project, cluster, failure
):
    core, apps, _ = cluster
    if failure == "foreign":
        apps.list_namespaced_deployment.return_value = _page(
            [_controller("other-namespace")]
        )
    else:
        core.list_namespaced_pod.side_effect = ApiException(status=403)
    snapshot = service.project_workloads(project)
    assert snapshot["mode"] == "unavailable"
    assert snapshot["pods"] == snapshot["controllers"] == []
    assert snapshot["observed_at"] is None


def test_empty_inventory_reports_success(project, cluster):
    core, apps, _ = cluster
    core.list_namespaced_pod.return_value = _page([])
    apps.list_namespaced_deployment.return_value = _page([])
    apps.list_namespaced_stateful_set.return_value = _page([])
    snapshot = service.project_workloads(project)
    assert snapshot["mode"] == "live"
    assert not snapshot["pods"] and not snapshot["controllers"]
    assert snapshot["truncated"] is False


def test_workload_route_does_not_expose_another_account(client, monkeypatch):
    token = _token(client, "workloads-owner@example.com")
    other_token = _token(client, "workloads-other@example.com")
    own = _create_project(client, token, "own")
    other = _create_project(client, other_token, "other")
    observe = Mock(return_value={"project_id": own["id"], "mode": "live"})
    monkeypatch.setattr(service, "project_workloads", observe)
    headers = {"Authorization": f"Bearer {token}"}
    response = client.get(
        f"/api/monitoring/projects/{other['id']}/workloads", headers=headers
    )
    assert response.status_code == 404
    observe.assert_not_called()
    response = client.get(
        f"/api/monitoring/projects/{own['id']}/workloads", headers=headers
    )
    assert response.status_code == 200
    assert response.json()["data"]["project_id"] == own["id"]
    assert observe.call_args.args[0].id == own["id"]
