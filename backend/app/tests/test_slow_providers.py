"""A slow model or cluster costs a request a limited time, and the other requests none."""

import asyncio
import socket
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import httpx
import pytest
from fastapi import HTTPException
from kubernetes import client

from app.services import ai_service as ai
from app.services import argocd_service as argo
from app.services import cluster_client
from app.services import gitops_lifecycle_service as lifecycle
from app.services import kubernetes_service as kube
from app.services.argocd_service import status as read_status
from app.tests.test_ai_fallbacks import SPEC, configured
from app.tests.test_argocd_sync_requests import ArgoServer, connect

__all__ = ["configured", "connect"]

PROJECT = SimpleNamespace(
    id=1,
    name="shop",
    environment="dev",
    namespace="shop",
    github_repo_url="https://github.com/owner/shop",
    gitops_repo_url=None,
)


@pytest.fixture
def slow_models(monkeypatch, configured):
    """Twelve models that never answer, and a clock that only runs while they are asked."""
    clock = SimpleNamespace(now=1000.0)

    def post(*_, timeout, **__):
        clock.now += timeout
        raise httpx.ReadTimeout("private diagnostic")

    monkeypatch.setattr(ai, "time", SimpleNamespace(monotonic=lambda: clock.now))
    monkeypatch.setattr(ai.httpx, "post", post)
    monkeypatch.setattr(ai, "_openrouter_model_candidates", lambda: ["model"] * 12)
    return clock


@pytest.mark.parametrize(
    ("ask", "args"),
    [
        (ai.suggest_project_profile, ({}, {})),
        (ai.suggest_kubernetes_fix, ({}, {})),
        (ai.suggest_detailed_kubernetes_fix, ({}, {})),
        (ai.suggest_generated_file_content, (SPEC, {}, {})),
    ],
)
def test_all_models_together_get_one_time_limit(slow_models, ask, args):
    diagnostics = {}
    assert ask(*args, diagnostics) is None
    assert diagnostics["last_error"] == ai.AI_TIME_BUDGET_EXCEEDED
    assert slow_models.now - 1000 <= ai.settings.AI_GENERATION_BUDGET_SECONDS


def _broken_pod(name):
    return SimpleNamespace(
        metadata=SimpleNamespace(name=name, namespace="shop"),
        spec=SimpleNamespace(containers=[SimpleNamespace(name="app")]),
        status=SimpleNamespace(phase="Pending", container_statuses=[], reason=None),
    )


def test_all_pods_of_an_analysis_share_the_time_limit(monkeypatch, slow_models):
    subject = kube.KubernetesService()
    monkeypatch.setattr(subject, "_load_config", lambda: True)
    subject.core = MagicMock()
    pods = [_broken_pod(f"shop-{number}") for number in range(5)]
    subject.core.list_pod_for_all_namespaces.return_value.items = pods

    incidents = subject.analyze_cluster_incidents()["incidents"]

    assert slow_models.now - 1000 <= ai.settings.AI_GENERATION_BUDGET_SECONDS
    # The rules explain every pod, also those that no model was asked about.
    assert all(incident["likely_cause"] for incident in incidents)
    assert len(incidents) == 5


@pytest.fixture
def cluster(monkeypatch):
    """A cluster that takes connections and then says nothing."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        configuration = client.Configuration()
        configuration.host = f"http://127.0.0.1:{server.getsockname()[1]}"
        monkeypatch.setattr(client.Configuration, "_default", configuration)
        monkeypatch.setattr(cluster_client, "REQUEST_TIMEOUT", (0.2, 0.2))
        monkeypatch.setattr(argo, "_load_kubernetes_config", lambda: True)
        monkeypatch.setattr(argo, "configured", lambda: False)
        yield server


@pytest.mark.parametrize("reachable", [True, False])
def test_a_cluster_without_an_answer_is_an_error_in_time(
    monkeypatch, cluster, reachable
):
    if not reachable:
        cluster.close()
    subject = kube.KubernetesService()
    monkeypatch.setattr(subject, "_load_config", lambda: True)
    started = time.perf_counter()
    for read in (
        lambda: asyncio.run(argo.list_applications()),
        lambda: asyncio.run(argo.status(PROJECT)),
        subject.namespaces,
    ):
        with pytest.raises(HTTPException) as failure:
            read()
        assert failure.value.status_code == 502
    assert time.perf_counter() - started < 5


def test_a_call_can_name_its_own_limit(monkeypatch):
    request = Mock(side_effect=client.ApiException(status=404))
    monkeypatch.setattr(client.ApiClient, "call_api", request)
    api = client.CoreV1Api(cluster_client.cluster_client())
    for limits in ({}, {"_request_timeout": 1}):
        with pytest.raises(client.ApiException):
            api.read_namespace("shop", **limits)
    used = [call.kwargs["_request_timeout"] for call in request.call_args_list]
    assert used == [cluster_client.REQUEST_TIMEOUT, 1]


@pytest.mark.parametrize("name", ["core", "apps", "networking", "autoscaling"])
def test_every_cluster_page_has_the_limit(cluster, name):
    api = getattr(kube.KubernetesService(), name)
    with pytest.raises(client.ApiException) as failure:
        api.get_api_resources()
    assert failure.value.status == 0


def test_no_sync_without_access_to_the_cluster(monkeypatch, connect):
    server = connect(ArgoServer())
    monkeypatch.setattr(argo, "_custom_api", lambda: None)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(argo.sync(PROJECT))
    assert failure.value.status_code == 503
    assert server.requests == []


@pytest.fixture
def seen_threads(monkeypatch, connect):
    """Where the cluster is asked, for every function that asks it."""
    threads = []

    def ask(*_, **__):
        threads.append(threading.current_thread())

    connect(ArgoServer(), app_name="shop", target_revision="main", path="k8s")
    monkeypatch.setattr(lifecycle, "is_isolated_project", lambda _: True)
    monkeypatch.setattr(argo, "configured", lambda: False)
    for module, name in (
        (argo, "list_applications_from_kubernetes"),
        (argo, "_get_application_from_kubernetes"),
        (argo, "_ensure_isolated_app_project"),
        (argo, "verify_project_namespace"),
        (lifecycle, "verify_project_namespace"),
        (lifecycle, "_require_unshared_repository"),
    ):
        monkeypatch.setattr(module, name, ask)
    return threads


def _sync(monkeypatch):
    monkeypatch.setattr(argo, "configured", lambda: True)
    return argo.sync(PROJECT)


@pytest.mark.parametrize(
    ("operation", "questions"),
    [
        (lambda _: argo.list_applications(), 1),
        (lambda _: read_status(PROJECT), 1),
        (_sync, 2),
        (lambda _: lifecycle.proposal_context(PROJECT), 3),
    ],
    ids=["list", "status", "sync", "proposal"],
)
def test_other_requests_go_on_while_the_cluster_is_asked(
    monkeypatch, seen_threads, operation, questions
):
    asyncio.run(operation(monkeypatch))
    assert len(seen_threads) == questions
    assert threading.main_thread() not in seen_threads
