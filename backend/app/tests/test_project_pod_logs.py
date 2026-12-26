from types import SimpleNamespace as NS
from unittest.mock import Mock

import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException
from urllib3.exceptions import HTTPError

from app.schemas.project_logs import PodLogQuery
from app.services import project_pod_logs_service as service
from app.tests.test_project_operations import _create_project, _token

POD = "checkout-api-123"
CONTAINER = "api"
STAMP = "2026-12-26T03:00:00Z"


def pod(namespace, name=POD, containers=(CONTAINER,), init=("init-db",)):
    return NS(
        metadata=NS(name=name, namespace=namespace),
        spec=NS(
            containers=[NS(name=name) for name in containers],
            init_containers=[NS(name=name) for name in init],
        ),
    )


@pytest.fixture
def cluster(monkeypatch):
    core = Mock()
    monkeypatch.setattr(service, "kubernetes_service", NS(core=core))
    verify = Mock(side_effect=lambda project, **_: project.namespace)
    monkeypatch.setattr(service, "verify_project_namespace", verify)
    return core, verify


@pytest.fixture
def project():
    return NS(id=1, namespace="verified-project-namespace", monitoring_enabled=True)


def selection(**changes):
    return PodLogQuery(pod=POD, container=CONTAINER, **changes)


def test_verified_targets_and_bounded_previous_logs(client, cluster):
    core, verify = cluster
    token = _token(client, "pod-log-owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    owned = _create_project(client, token, "checkout")
    other_token = _token(client, "pod-log-other@example.com")
    foreign = _create_project(client, other_token, "foreign")
    namespace = owned["namespace"]
    core.list_namespaced_pod.return_value = NS(
        items=[pod(namespace)], metadata=NS(_continue="next-page")
    )
    core.read_namespaced_pod.return_value = pod(namespace)
    core.read_namespaced_pod_log.return_value = (
        f"{STAMP} startup complete\n"
        f"{STAMP} Authorization: example\n"
        "truncated line without timestamp"
    )
    base = f"/api/logs/projects/{owned['id']}"
    assert client.get(base + "/targets", headers=headers).json()["data"] == {
        "mode": "kubernetes",
        "targets": [{"pod": POD, "containers": ["api", "init-db"]}],
        "truncated": True,
    }
    core.list_namespaced_pod.assert_called_once_with(
        namespace, limit=100, _request_timeout=service.REQUEST_TIMEOUT
    )
    params = {
        "pod": POD,
        "container": CONTAINER,
        "previous": "true",
        "minutes": 5,
        "limit": 3,
    }
    result = client.get(base + "/pod", headers=headers, params=params)
    assert result.status_code == 200
    assert result.headers["Cache-Control"] == "no-store"
    assert result.json()["data"] == {
        "mode": "kubernetes",
        "rows": [
            {"timestamp": "2026-12-26T03:00:00+00:00", "message": "startup complete"},
            {"timestamp": "2026-12-26T03:00:00+00:00", "message": "[REDACTED]"},
        ],
        "truncated": True,
    }
    core.read_namespaced_pod.assert_called_once_with(
        POD, namespace, _request_timeout=service.REQUEST_TIMEOUT
    )
    core.read_namespaced_pod_log.assert_called_once_with(
        name=POD,
        namespace=namespace,
        container=CONTAINER,
        previous=True,
        timestamps=True,
        since_seconds=300,
        tail_lines=3,
        limit_bytes=service.MAX_BYTES,
        _request_timeout=service.REQUEST_TIMEOUT,
    )
    for path in ("/targets", "/pod"):
        assert (
            client.get(
                f"/api/logs/projects/{foreign['id']}{path}",
                headers=headers,
                params=params if path == "/pod" else {},
            ).status_code
            == 404
        )
    for changes in (
        {"namespace": foreign["namespace"]},
        {"limit": 501},
        {"minutes": 61},
        {"pod": "../foreign"},
        {"container": "invalid/name"},
    ):
        response = client.get(
            base + "/pod", headers=headers, params={**params, **changes}
        )
        assert response.status_code == 422
    assert verify.call_count == 2
    core.read_namespaced_pod_log.assert_called_once()


def test_missing_disabled_and_error_scope(cluster, project):
    core, verify = cluster
    project.monitoring_enabled = False
    assert service.targets(project)["mode"] == "disabled"
    assert service.pod_logs(project, selection())["mode"] == "disabled"
    verify.assert_not_called()
    project.monitoring_enabled = True
    for error, mode in (
        (HTTPException(409, "unverified"), "not_connected"),
        (HTTPException(503, "offline"), "unavailable"),
        (HTTPError("unavailable"), "unavailable"),
    ):
        verify.side_effect = error
        assert service.targets(project)["mode"] == mode
        assert service.pod_logs(project, selection())["mode"] == mode
    core.list_namespaced_pod.assert_not_called()
    core.read_namespaced_pod.assert_not_called()


def test_targets_reject_foreign_response_and_handle_empty(cluster, project):
    core, _ = cluster
    core.list_namespaced_pod.return_value = NS(items=[], metadata=None)
    assert service.targets(project) == {
        "mode": "kubernetes",
        "targets": [],
        "truncated": False,
    }
    core.list_namespaced_pod.return_value = NS(items=[pod("foreign")], metadata=None)
    assert service.targets(project)["mode"] == "unavailable"
    core.list_namespaced_pod.side_effect = ApiException(status=403)
    assert service.targets(project)["mode"] == "unavailable"


def test_reject_foreign_pod_and_unknown_container(cluster, project):
    core, _ = cluster
    for response in (pod("foreign"), pod(project.namespace, name="different-pod")):
        core.read_namespaced_pod.return_value = response
        assert service.pod_logs(project, selection())["mode"] == "unavailable"
    core.read_namespaced_pod.return_value = pod(
        project.namespace, containers=("different-container",)
    )
    query = selection()
    with pytest.raises(HTTPException) as error:
        service.pod_logs(project, query)
    assert error.value.status_code == 404
    core.read_namespaced_pod_log.assert_not_called()


def test_real_empty_logs_and_provider_failures(cluster, project):
    core, _ = cluster
    core.read_namespaced_pod.return_value = pod(project.namespace)
    core.read_namespaced_pod_log.return_value = ""
    assert service.pod_logs(project, selection()) == {
        "mode": "kubernetes",
        "rows": [],
        "truncated": False,
    }
    core.read_namespaced_pod_log.return_value = "x" * (service.MAX_BYTES + 1)
    assert service.pod_logs(project, selection())["mode"] == "unavailable"
    for error in (
        ApiException(status=403),
        ApiException(status=400),
        HTTPError("offline"),
    ):
        core.read_namespaced_pod_log.side_effect = error
        assert (
            service.pod_logs(project, selection(previous=True))["mode"] == "unavailable"
        )
    core.read_namespaced_pod_log.side_effect = ApiException(status=404)
    query = selection()
    with pytest.raises(HTTPException) as error:
        service.pod_logs(project, query)
    assert error.value.status_code == 404


def test_parse_tail_does_not_fabricate_timestamp_or_expose_credentials():
    raw = "\n".join(
        [
            "incomplete",
            "not-a-time ignored",
            "2026-12-26T03:00:00 naive",
            f"{STAMP} first",
            f"{STAMP} password=example",
            f"{STAMP} finished",
        ]
    )
    rows, truncated = service._parse_tail(raw, 2)
    assert truncated
    assert rows[-1]["message"] == "finished"
    assert len(rows) == 2
    assert rows[0]["message"] == "[REDACTED]"
    assert "example" not in str(rows)
    key_block = "\n".join(
        [
            f"{STAMP} -----BEGIN PRIVATE KEY-----",
            f"{STAMP} key-body-example",
            f"{STAMP} -----END PRIVATE KEY-----",
            f"{STAMP} ready",
        ]
    )
    key_rows, _ = service._parse_tail(key_block, 10)
    assert [row["message"] for row in key_rows] == [
        "[REDACTED]",
        "[REDACTED]",
        "[REDACTED]",
        "ready",
    ]
