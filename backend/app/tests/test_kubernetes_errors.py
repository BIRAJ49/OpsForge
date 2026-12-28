from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.services import kubernetes_service as kube


def service(monkeypatch, configured=True):
    subject = kube.KubernetesService()
    monkeypatch.setattr(subject, "_load_config", lambda: configured)
    subject.core = MagicMock()
    subject.apps = MagicMock()
    subject.networking = MagicMock()
    subject.autoscaling = MagicMock()
    return subject


def test_unavailable_and_failed_cluster_operations(monkeypatch):
    subject = service(monkeypatch, False)
    operations = [
        subject.namespaces,
        lambda: subject.list_resource("pods"),
        lambda: subject.pod_logs("example"),
        lambda: subject.pod_events("example"),
        lambda: subject.detailed_pod_ai_fix("example"),
        subject.analyze_cluster_incidents,
        lambda: subject.pod_deployment("example", "allowed"),
        lambda: subject.restart_deployment("example", "allowed"),
    ]
    for operation in operations:
        with pytest.raises(HTTPException) as err:
            operation()
        assert err.value.status_code == 503
    monkeypatch.setattr(subject, "_load_config", lambda: True)
    subject.core.list_namespace.side_effect = RuntimeError("internal diagnostic")
    subject.core.list_pod_for_all_namespaces.side_effect = RuntimeError(
        "internal diagnostic"
    )
    for call in (
        subject.core.read_namespaced_pod,
        subject.apps.patch_namespaced_deployment,
    ):
        call.side_effect = ApiException(status=500, reason="internal diagnostic")
    for operation in operations:
        with pytest.raises(HTTPException) as err:
            operation()
        assert err.value.status_code == 502
        assert err.value.detail == "Cluster operation failed"


def test_namespace_visibility_and_missing_pods(monkeypatch):
    subject = service(monkeypatch)
    subject.core.list_pod_for_all_namespaces.return_value = NS(items=[])
    for operation in (
        subject.pod_logs,
        subject.pod_events,
        subject.detailed_pod_ai_fix,
    ):
        with pytest.raises(HTTPException) as err:
            operation("example", namespaces={"allowed"})
        assert err.value.status_code == 404
    with pytest.raises(HTTPException) as err:
        subject.detailed_pod_ai_fix(
            "example", namespace="other", namespaces={"allowed"}
        )
    assert err.value.status_code == 403
    subject.core.read_namespaced_pod.assert_not_called()
    with pytest.raises(HTTPException) as err:
        subject.list_resource("invalid")
    assert err.value.status_code == 400


def test_live_resource_list_and_safe_log_tail(monkeypatch):
    subject = service(monkeypatch)
    subject.core.list_namespace.return_value = NS(
        items=[
            NS(
                metadata=NS(name="allowed", creation_timestamp=None),
                status=NS(phase="Active"),
            ),
            NS(
                metadata=NS(name="other", creation_timestamp=None),
                status=NS(phase="Active"),
            ),
        ]
    )
    assert [x["name"] for x in subject.namespaces({"allowed"})["items"]] == ["allowed"]
    pod = NS(
        metadata=NS(
            name="example",
            namespace="allowed",
            creation_timestamp=None,
            owner_references=[],
        ),
        status=NS(phase="Running", container_statuses=[]),
        spec=NS(containers=[], node_name="node"),
    )
    subject.core.list_pod_for_all_namespaces.return_value = NS(items=[pod])
    subject.core.read_namespaced_pod.return_value = pod
    subject.core.list_namespaced_event.return_value = NS(items=[])
    subject.core.read_namespaced_pod_log.return_value = "healthy"
    assert subject.pod_logs("example", {"allowed"})["logs"] == ["healthy"]
    assert subject.pod_events("example", {"allowed"})["events"] == []
    assert subject._safe_log_lines("example", "allowed") == ["healthy"]
    subject.core.read_namespaced_pod_log.side_effect = RuntimeError(
        "internal diagnostic"
    )
    assert subject._safe_log_lines("example", "allowed") == []
    with pytest.raises(HTTPException) as err:
        subject.pod_deployment("example", "allowed")
    assert err.value.status_code == 409
    monkeypatch.setattr(kube, "ai_runtime_status", lambda: {})
    assert subject.analyze_cluster_incidents({"allowed"})["incidents"] == []
    monkeypatch.setattr(kube, "suggest_detailed_kubernetes_fix", lambda *args: None)
    assert (
        subject.detailed_pod_ai_fix("example", "allowed", {"allowed"})["ai_assisted"]
        is False
    )


def test_resource_adapters_and_incident_fallback(monkeypatch):
    subject = service(monkeypatch)
    for resource, api, method in [
        ("deployments", subject.apps, "list_deployment_for_all_namespaces"),
        ("services", subject.core, "list_service_for_all_namespaces"),
        ("ingress", subject.networking, "list_ingress_for_all_namespaces"),
        ("configmaps", subject.core, "list_config_map_for_all_namespaces"),
        (
            "hpa",
            subject.autoscaling,
            "list_horizontal_pod_autoscaler_for_all_namespaces",
        ),
    ]:
        getattr(api, method).return_value = NS(items=[])
        assert subject.list_resource(resource)["items"] == []
    pod = NS(
        metadata=NS(
            name="example",
            namespace="allowed",
            creation_timestamp=None,
            owner_references=[NS(kind="ReplicaSet", name="example-rs")],
        ),
        status=NS(phase="Failed", container_statuses=[]),
        spec=NS(containers=[], node_name="node"),
    )
    subject.core.list_pod_for_all_namespaces.return_value = NS(items=[pod])
    subject.core.read_namespaced_pod.return_value = pod
    subject.core.list_namespaced_event.return_value = NS(items=[])
    subject.core.read_namespaced_pod_log.return_value = ""
    subject.apps.read_namespaced_replica_set.return_value = NS(
        metadata=NS(owner_references=[])
    )
    monkeypatch.setattr(kube, "ai_runtime_status", lambda: {})
    monkeypatch.setattr(kube, "suggest_kubernetes_fix", lambda *args: None)
    monkeypatch.setattr(kube, "suggest_detailed_kubernetes_fix", lambda *args: None)
    assert len(subject.analyze_cluster_incidents({"allowed"})["incidents"]) == 1
    with pytest.raises(HTTPException) as err:
        subject.pod_deployment("example", "allowed")
    assert err.value.status_code == 409
    subject.apps.read_namespaced_replica_set.side_effect = RuntimeError(
        "internal diagnostic"
    )
    response = subject.detailed_pod_ai_fix("example", "allowed", {"allowed"})
    assert (
        response["evidence"]["deployment"]["deployment_error"]
        == "Deployment details unavailable"
    )


def test_cluster_configuration_failure_is_logged_safely(monkeypatch):
    subject = kube.KubernetesService()
    monkeypatch.setattr(kube.settings, "KUBERNETES_MODE", "local")
    monkeypatch.setattr(kube.settings, "KUBECONFIG_PATH", "/example/config")
    monkeypatch.setattr(
        kube.config,
        "load_kube_config",
        MagicMock(side_effect=RuntimeError("internal diagnostic")),
    )
    assert subject._load_config() is False
