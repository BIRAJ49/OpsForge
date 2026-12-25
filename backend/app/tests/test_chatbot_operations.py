"""Adversarial tests for scoped operational chatbot evidence."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace as NS
from uuid import uuid4

import pytest

from app.core.config import settings
from app.core.database import SessionLocal
from app.models.deployment import Deployment
from app.models.project import Environment
from app.services.chatbot import inference
from app.services import argocd_service, namespace_service
from app.services.chatbot.tools import runtime
from app.schemas.chatbot import ModelAnswer
from app.tests.test_chatbot_foundation import make_project, start, token_for


def _project():
    return NS(
        id=17,
        owner_id=3,
        name="owner-app",
        environment=Environment.dev,
        namespace="shared",
        github_repo_url="https://github.com/example/owner-app",
        gitops_repo_url=None,
        monitoring_enabled=True,
    )


def _isolated_project():
    project = _project()
    project.namespace = "opsforge-tenant-" + "a" * 32 + "-dev"
    return project


def _app(project):
    app_name = argocd_service.app_name(project)
    return {
        "metadata": {
            "name": app_name,
            "namespace": settings.ARGOCD_NAMESPACE,
            "labels": namespace_service.project_labels(project),
        },
        "spec": {
            "project": app_name,
            "source": {"repoURL": project.github_repo_url},
            "destination": {
                "server": "https://kubernetes.default.svc",
                "namespace": project.namespace,
            },
        },
        "status": {
            "sync": {"status": "OutOfSync", "revision": "revision-a"},
            "health": {"status": "Degraded"},
            "resources": [
                {
                    "kind": "Deployment",
                    "group": "apps",
                    "namespace": project.namespace,
                    "name": "api",
                }
            ],
        },
    }


@pytest.fixture
def runtime_enabled(monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_BUDGET_SECONDS", 10)


def test_gitops_requires_project_registration_label(runtime_enabled, monkeypatch):
    project = _isolated_project()
    app = _app(project)
    calls = []

    def read(**kwargs):
        calls.append(kwargs)
        return app

    monkeypatch.setattr(runtime.kubernetes_service, "_load_config", lambda: True)
    namespace = namespace_service.namespace_manifest(project)
    monkeypatch.setattr(
        namespace_service,
        "_cluster_apis",
        lambda: (NS(read_namespace=lambda name, **kwargs: namespace), None),
    )
    monkeypatch.setattr(
        runtime.kube_client,
        "CustomObjectsApi",
        lambda: NS(get_namespaced_custom_object=read),
    )
    metadata, details = runtime.collect_runtime(project, "gitops", 30)
    assert metadata["status"] == "ok"
    assert details["sync"] == "OutOfSync"
    assert calls[0]["name"] == project.namespace
    assert calls[0]["namespace"] == settings.ARGOCD_NAMESPACE
    app["metadata"]["labels"]["opsforge.io/project-id"] = "999"
    metadata, details = runtime.collect_runtime(project, "gitops", 30)
    assert metadata["status"] == "unavailable"
    assert "sync" not in details and "revision-a" not in str(details)
    app["metadata"]["labels"]["opsforge.io/project-id"] = "17"
    app["spec"]["destination"]["server"] = "https://other-cluster.invalid"
    assert runtime.collect_runtime(project, "gitops", 30)[0]["status"] == "unavailable"
    app["spec"]["destination"]["server"] = argocd_service.LOCAL_CLUSTER
    app["metadata"]["labels"]["opsforge.io/owner-id"] = "999"
    assert runtime.collect_runtime(project, "gitops", 30)[0]["status"] == "unavailable"
    app["metadata"]["labels"]["opsforge.io/owner-id"] = str(project.owner_id)
    app["spec"]["sources"] = [{"repoURL": "https://github.com/foreign/repo"}]
    assert runtime.collect_runtime(project, "gitops", 30)[0]["status"] == "unavailable"
    app["spec"].pop("sources")
    before = len(calls)
    namespace["metadata"]["labels"]["opsforge.io/owner-id"] = "999"
    assert runtime.collect_runtime(project, "gitops", 30)[0]["status"] == "unavailable"
    assert len(calls) == before
    assert (
        runtime.collect_runtime(_project(), "gitops", 30)[0]["status"] == "unavailable"
    )
    assert len(calls) == before


def _metadata(
    name, uid, *, namespace="shared", refs=None, labels=None, annotations=None
):
    return NS(
        name=name,
        uid=uid,
        namespace=namespace,
        labels=labels,
        annotations=annotations,
        owner_references=refs,
        creation_timestamp=datetime.now(UTC) - timedelta(minutes=40),
    )


def _ref(kind, uid):
    return NS(kind=kind, uid=uid, controller=True)


def _pod(name, rs_uid, namespace="shared"):
    return NS(
        metadata=_metadata(
            name, name + "-uid", namespace=namespace, refs=[_ref("ReplicaSet", rs_uid)]
        ),
        status=NS(
            phase="Running",
            container_statuses=[
                NS(
                    restart_count=3,
                    ready=False,
                    state=NS(waiting=NS(reason="CrashLoopBackOff"), terminated=None),
                )
            ],
        ),
    )


def test_shared_namespace_pods_require_verified_owner_chain(monkeypatch):
    project = _project()
    app = _app(project)
    deployment = NS(
        metadata=_metadata(
            "api",
            "deployment-owned",
            annotations={
                "argocd.argoproj.io/tracking-id": "owner-app-dev:apps/Deployment:shared/api",
            },
        ),
        spec=NS(replicas=1, selector=NS(match_labels={"app": "api"})),
        status=NS(ready_replicas=0, available_replicas=0),
    )
    rs_owned = NS(
        metadata=_metadata(
            "replicaset-owned",
            "rs-owned",
            refs=[_ref("Deployment", "deployment-owned")],
        )
    )
    rs_other = NS(
        metadata=_metadata(
            "replicaset-other",
            "rs-other",
            refs=[_ref("Deployment", "deployment-other")],
        )
    )
    apps = NS(
        read_namespaced_deployment=lambda name, namespace, **kwargs: deployment,
        list_namespaced_replica_set=lambda namespace, **kwargs: NS(
            items=[rs_owned, rs_other], metadata=NS(_continue=None)
        ),
    )
    core = NS(
        list_namespaced_pod=lambda namespace, **kwargs: NS(
            items=[
                _pod("api-owned", "rs-owned"),
                _pod("api-other", "rs-other"),
                _pod("api-wrong-namespace", "rs-owned", "other"),
            ],
            metadata=NS(_continue=None),
        )
    )
    monkeypatch.setattr(runtime.kubernetes_service, "apps", apps)
    monkeypatch.setattr(runtime.kubernetes_service, "core", core)
    workloads, pods, partial = runtime._inventory(
        "owner-app-dev", "shared", app, runtime.monotonic() + 10
    )
    assert workloads[0]["name"] == "api"
    assert [pod["name"] for pod in pods] == ["api-owned"]
    assert pods[0]["reasons"] == ["CrashLoopBackOff"]
    assert not partial
    deployment.metadata.annotations["argocd.argoproj.io/tracking-id"] = (
        "other-app:apps/Deployment:shared/api"
    )
    assert (
        runtime._inventory("owner-app-dev", "shared", app, runtime.monotonic() + 10)[1]
        == []
    )


def test_prometheus_and_loki_filter_unexpected_series_and_never_mock(monkeypatch):
    pod = {
        "name": "api-owned",
        "created_at": (datetime.now(UTC) - timedelta(minutes=40)).isoformat(),
    }
    pods = [pod]
    seen = []
    ts = (datetime.now(UTC) - timedelta(minutes=5)).timestamp()

    def metric_response(url, params, deadline):
        seen.append(params)
        return {
            "result": [
                {
                    "metric": {"namespace": "shared", "pod": "api-owned"},
                    "values": [[ts, "0.2"]],
                },
                {
                    "metric": {"namespace": "shared", "pod": "api-other"},
                    "values": [[ts, "999"]],
                },
                {
                    "metric": {"namespace": "foreign", "pod": "api-owned"},
                    "values": [[ts, "888"]],
                },
            ]
        }

    monkeypatch.setattr(settings, "MONITORING_MODE", "prometheus")
    monkeypatch.setattr(runtime, "_http_json", metric_response)
    data, partial = runtime._metrics("shared", pods, 30, runtime.monotonic() + 10)
    assert partial
    assert len(data["series"]) == 3
    assert "api-other" not in str(data)
    rows = [row for series in data["series"].values() for row in series]
    assert rows and {row["pod"] for row in rows} == {"api-owned"}
    # Compare the values, not the text: timestamps in the output can contain "999".
    values = {
        value
        for row in rows
        for value in (
            row["minimum"],
            row["maximum"],
            row["latest"]["value"],
            *(point["value"] for point in row["recent_points"]),
        )
    }
    assert values == {0.2}
    assert all(
        'namespace="shared"' in row["query"] and "api" in row["query"] for row in seen
    )
    assert all("apiserver" not in row["query"] for row in seen)
    monkeypatch.setattr(settings, "MONITORING_MODE", "mock")
    with pytest.raises(runtime.ScopeUnavailable, match="sample metrics"):
        runtime._metrics("shared", pods, 30, runtime.monotonic() + 10)

    def log_response(url, params, deadline):
        assert 'namespace="shared"' in params["query"] and "api" in params["query"]
        timestamp = str(int(ts * 1e9))
        return {
            "result": [
                {
                    "stream": {"namespace": "shared", "pod": "api-owned"},
                    "values": [
                        [timestamp, "authorization: Bearer sample-opaque-value"],
                        [timestamp, "ERROR connection timeout"],
                    ],
                },
                {
                    "stream": {"namespace": "shared", "pod": "api-other"},
                    "values": [[timestamp, "FOREIGN LOG"]],
                },
            ]
        }

    monkeypatch.setattr(settings, "LOGS_MODE", "loki")
    monkeypatch.setattr(runtime, "_http_json", log_response)
    data, partial = runtime._logs("shared", pods, 30, runtime.monotonic() + 10)
    assert partial
    assert "FOREIGN LOG" not in str(data)
    assert "sample-opaque-value" not in str(data)
    assert "[REDACTED]" in str(data)


def test_operational_context_api_retains_scope_and_idempotency(client, monkeypatch):
    monkeypatch.setattr(settings, "CHATBOT_ENABLED", True)
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", False)
    owner = token_for(client, "ops-chat-owner@example.com")
    other = token_for(client, "ops-chat-other@example.com")
    project = make_project(client, owner)
    foreign = make_project(client, other)
    with SessionLocal() as db:
        from app.models.project import Project

        namespace = db.get(Project, project).namespace
        owned = Deployment(
            project_id=project,
            environment="dev",
            namespace=namespace,
            image_name="owner/image",
            image_tag="abc",
            status="pending",
        )
        denied = Deployment(
            project_id=foreign,
            environment="dev",
            namespace=namespace,
            image_name="foreign/image",
            image_tag="secret-tag",
            status="failed",
        )
        db.add_all([owned, denied])
        db.commit()
        owned_id, denied_id = owned.id, denied.id
    conversation = start(client, owner, project_id=project)
    general = start(client, owner)
    captured = []

    def fake(question, context, history):
        captured.extend(context)
        return ModelAnswer(
            answer="The stored record is pending.", evidence_ids=["deployments"]
        )

    monkeypatch.setattr(inference, "get_answer", fake)

    def post(convo, context, key=None):
        return client.post(
            f"/api/chatbot/conversations/{convo}/messages",
            headers=owner,
            json={
                "message": "Why is deployment pending?",
                "client_message_id": str(key or uuid4()),
                "context": context,
            },
        )

    assert post(general["id"], {"source": "deployments"}).status_code == 400
    key = uuid4()
    response = post(
        conversation["id"], {"source": "deployments", "record_id": owned_id}, key
    )
    assert response.status_code == 201, response.text
    response_data = response.json()["data"]
    assert response_data["context"]["record_id"] == owned_id
    assert captured[-1]["records"][0]["image"] == "owner/image"
    assert "foreign/image" not in str(captured)
    assert "records" not in response_data["response"]["evidence"][-1]
    assert (
        post(
            conversation["id"], {"source": "deployments", "record_id": denied_id}
        ).status_code
        == 404
    )
    assert post(conversation["id"], {"source": "logs"}, key).status_code == 409
    monkeypatch.setattr(inference, "get_answer", lambda *_: None)
    disabled = post(conversation["id"], {"source": "monitoring"})
    assert disabled.status_code == 201
    assert (
        disabled.json()["data"]["response"]["evidence"][-1]["status"] == "unavailable"
    )
    assert "disabled" in disabled.json()["data"]["response"]["answer"]


def test_ci_uses_only_linked_repo_and_filters_foreign_runs(
    runtime_enabled, monkeypatch
):
    from app.services.chatbot.tools import ci

    project = _project()
    access = ("example", "owner-app", "dev", "test-user-token")
    requests = []

    def fake(path, token, params, deadline):
        requests.append(path)
        assert token == access[-1]
        assert path.startswith("/repos/example/owner-app/actions/")
        if path.endswith("/jobs"):
            return {
                "total_count": 2,
                "jobs": [
                    {
                        "run_id": 2,
                        "name": "CI",
                        "conclusion": "failure",
                        "steps": [
                            {"name": "Tests", "conclusion": "failure"},
                        ],
                    },
                    {
                        "run_id": 999,
                        "name": "Foreign job",
                        "conclusion": "failure",
                        "steps": [],
                    },
                ],
            }
        return {
            "workflow_runs": [
                {
                    "id": 2,
                    "head_branch": "dev",
                    "name": "Build",
                    "repository": {"full_name": "example/owner-app"},
                    "conclusion": "failure",
                },
                {
                    "id": 3,
                    "name": "Foreign workflow",
                    "repository": {"full_name": "example/foreign"},
                    "conclusion": "failure",
                },
            ]
        }

    monkeypatch.setattr(ci, "_github_json", fake)
    metadata, context = ci.collect_ci(project, access, None)
    assert metadata["status"] == "partial"
    assert context["runs"][0]["id"] == 2
    assert context["failed_steps"] == [
        {"job": "CI", "step": "Tests", "status": "failure"}
    ]
    assert "Foreign" not in str(context) and access[-1] not in str(context)
    assert context["logs_available"] is False
    assert requests[-1].endswith("/runs/2/jobs")
    before = len(requests)
    assert ci.collect_ci(project, None, None)[0]["status"] == "unavailable"
    assert len(requests) == before


def test_ci_access_requires_user_connection_and_safe_repo(runtime_enabled, monkeypatch):
    from app.services.chatbot.tools import ci

    project = _project()
    user = NS(id=3)
    monkeypatch.setattr(
        ci.github_service,
        "project_repository",
        lambda *_: ("https://github.com/example/owner-app", "dev"),
    )
    monkeypatch.setattr(
        ci,
        "get_user_secret",
        lambda db, kind, caller: "test-token"
        if caller is user and kind == "github"
        else None,
    )
    assert ci.resolve_ci_access(None, project, user) == (
        "example",
        "owner-app",
        "dev",
        "test-token",
    )
    assert ci.resolve_ci_access(None, project, NS(id=9)) is None
    monkeypatch.setattr(
        ci.github_service,
        "project_repository",
        lambda *_: ("https://invalid.example/a/b", "dev"),
    )
    assert ci.resolve_ci_access(None, project, user) is None
    monkeypatch.setattr(ci.github_service, "github_repo_parts", lambda *_: ("..", "b"))
    assert ci.resolve_ci_access(None, project, user) is None
    assert ci.resolve_ci_access(None, None, user) is None


def test_ci_explicit_run_branch_scope_and_failure_paths(runtime_enabled, monkeypatch):
    from app.services.chatbot.tools import ci

    project = _project()
    access = ("example", "owner-app", "dev", "test-token")
    run = {
        "id": 2,
        "repository": {"full_name": "example/owner-app"},
        "head_branch": "dev",
        "conclusion": "success",
    }
    monkeypatch.setattr(ci, "_github_json", lambda *_: run)
    assert ci.collect_ci(project, access, 2)[0]["status"] == "ok"
    assert ci.collect_ci(project, access, 3)[0]["status"] == "not_found"
    run["head_branch"] = "main"
    assert ci.collect_ci(project, access, 2)[0]["status"] == "not_found"
    run["head_branch"] = "dev"
    run["id"] = True
    assert ci.collect_ci(project, access, 2)[0]["status"] == "not_found"
    run["id"] = 2
    run["conclusion"] = "failure"

    def unavailable(path, *_):
        if path.endswith("/jobs"):
            raise RuntimeError("secret upstream error")
        return run

    monkeypatch.setattr(ci, "_github_json", unavailable)
    meta, details = ci.collect_ci(project, access, 2)
    assert meta["status"] == "partial"
    assert details["failed_steps"] == []
    assert "secret upstream" not in str(details)
    monkeypatch.setattr(ci, "_github_json", lambda *_: None)
    assert ci.collect_ci(project, access, 2)[0]["status"] == "unavailable"
    monkeypatch.setattr(settings, "CHATBOT_RUNTIME_ENABLED", False)
    assert ci.collect_ci(project, access, 2)[0]["status"] == "unavailable"


def test_capped_get_transports(monkeypatch):
    import httpx
    from app.services.chatbot.tools import ci

    original = httpx.Client
    responses = []
    requests = []

    def handler(request):
        requests.append(request)
        return responses.pop(0)

    monkeypatch.setattr(
        httpx,
        "Client",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    responses.append(httpx.Response(200, json={"workflow_runs": []}))
    deadline = runtime.monotonic() + 10
    assert ci._github_json(
        "/repos/example/owner-app/actions/runs", "test-token", {"per_page": 3}, deadline
    ) == {"workflow_runs": []}
    assert requests[-1].url.host == "api.github.com"
    assert requests[-1].method == "GET"
    assert requests[-1].url.params["per_page"] == "3"
    assert "test-token" in requests[-1].headers["Authorization"]
    responses.append(httpx.Response(200, content=b"x" * 512_001))
    with pytest.raises(TimeoutError):
        ci._github_json(
            "/repos/example/owner-app/actions/runs", "test-token", {}, deadline
        )
    with pytest.raises(TimeoutError):
        ci._github_json("/repos/example/owner-app/actions/runs", "test-token", {}, 0)
    responses.append(
        httpx.Response(200, json={"status": "success", "data": {"result": []}})
    )
    url = "https://telemetry.invalid/query"
    assert runtime._http_json(url, {"q": "test"}, deadline) == {"result": []}
    responses.append(httpx.Response(200, json={"status": "error"}))
    with pytest.raises(runtime.ScopeUnavailable, match="did not succeed"):
        runtime._http_json(url, {}, deadline)
    responses.append(httpx.Response(200, content=b"x" * (runtime.MAX_RESPONSE + 1)))
    with pytest.raises(runtime.ScopeUnavailable, match="exceeded budget"):
        runtime._http_json(url, {}, deadline)


def test_incident_and_security_records_are_scoped(client):
    from app.models.incident import Incident
    from app.models.project import Project
    from app.models.security_scan import SecurityScan
    from app.services.chatbot.tools.operations import collect_records

    headers = token_for(client, "stored-ops@example.com")
    other = token_for(client, "foreign-ops@example.com")
    project_id = make_project(client, headers)
    foreign_id = make_project(client, other)
    with SessionLocal() as db:
        incident = Incident(
            project_id=project_id,
            title="DB unavailable",
            severity="high",
            affected_service="api",
            evidence="private evidence",
        )
        foreign_incident = Incident(
            project_id=foreign_id,
            title="Foreign incident",
            severity="low",
            affected_service="other",
        )
        scan = SecurityScan(
            project_id=project_id,
            scan_type="dependency",
            status="complete",
            high_count=2,
            result_json={"secret": "not included"},
        )
        foreign_scan = SecurityScan(
            project_id=foreign_id, scan_type="foreign scan", status="complete"
        )
        db.add_all([incident, foreign_incident, scan, foreign_scan])
        db.commit()
        project = db.get(Project, project_id)
        for source, owned, foreign, expected in (
            ("incidents", incident, foreign_incident, "DB unavailable"),
            ("security", scan, foreign_scan, "dependency"),
        ):
            metadata, context = collect_records(db, project, source)
            assert metadata["record_ids"] == [owned.id]
            assert expected in str(context)
            assert "private evidence" not in str(context) and "not included" not in str(
                context
            )
            assert metadata["environment"] == "unspecified"
            assert (
                collect_records(db, project, source, foreign.id)[0]["status"]
                == "not_found"
            )
            assert collect_records(db, project, source, owned.id)[0]["status"] == "ok"
        assert collect_records(db, None, "security") is None
        assert collect_records(db, project, "configuration") is None


def test_runtime_fails_closed_with_incomplete_integration(runtime_enabled, monkeypatch):
    project = _isolated_project()
    assert runtime.collect_runtime(None, "gitops", 30)[0]["status"] == "unavailable"
    project.monitoring_enabled = False
    assert "disabled" in runtime.collect_runtime(project, "logs", 30)[0]["reason"]
    project.monitoring_enabled = True
    monkeypatch.setattr(
        runtime,
        "_read_application",
        lambda *_: ("app", project.namespace, _app(project)),
    )
    pod = {
        "name": "api",
        "created_at": (datetime.now(UTC) - timedelta(minutes=40)).isoformat(),
    }
    monkeypatch.setattr(
        runtime, "_inventory", lambda *_: ([{"name": "api"}], [pod], False)
    )
    metadata, details = runtime.collect_runtime(project, "kubernetes", 30)
    assert metadata["status"] == "ok"
    assert details["pods"] == [pod]
    monkeypatch.setattr(
        runtime, "_metrics", lambda *_: ({"series": {"cpu_cores": []}}, True)
    )
    assert runtime.collect_runtime(project, "monitoring", 30)[0]["status"] == "partial"
    monkeypatch.setattr(runtime, "_logs", lambda *_: ({"logs": []}, False))
    assert runtime.collect_runtime(project, "logs", 30)[0]["status"] == "ok"
    assert (
        runtime.collect_runtime(project, "unsupported", 30)[0]["status"]
        == "unavailable"
    )
    monkeypatch.setattr(runtime, "_inventory", lambda *_: ([], [], True))
    assert (
        runtime.collect_runtime(project, "kubernetes", 30)[0]["status"] == "unavailable"
    )

    def fail(*_):
        raise RuntimeError("untrusted error from cluster")

    monkeypatch.setattr(runtime, "_read_application", fail)
    meta, details = runtime.collect_runtime(project, "gitops", 30)
    assert meta["status"] == "unavailable"
    assert "untrusted error" not in str(details)


def test_runtime_identity_and_window_limits(monkeypatch):
    project = _isolated_project()
    metadata = _metadata(
        "api",
        "uid",
        namespace=project.namespace,
        labels={"app.kubernetes.io/instance": "app"},
    )
    obj = NS(metadata=metadata)
    assert runtime._tracked(obj, "app", project.namespace, "api")
    assert not runtime._tracked(obj, "other", project.namespace, "api")
    assert not runtime._tracked(obj, "app", "foreign", "api")
    metadata.uid = None
    assert not runtime._tracked(obj, "app", project.namespace, "api")
    deployment = NS(spec=NS(selector=NS(match_labels={})))
    with pytest.raises(runtime.ScopeUnavailable, match="selector"):
        runtime._selector(deployment)
    with pytest.raises(runtime.ScopeUnavailable, match="budget exhausted"):
        runtime._remaining(0)
    with pytest.raises(runtime.ScopeUnavailable, match="pod identities"):
        runtime._window([], 30)
    pods = [{"created_at": "2024-01-01T00:00:00"}]
    with pytest.raises(runtime.ScopeUnavailable, match="not trustworthy"):
        runtime._window(pods, 30)
    pods[0]["created_at"] = datetime.now(UTC).isoformat()
    with pytest.raises(runtime.ScopeUnavailable, match="too recent"):
        runtime._window(pods, 30, rate=True)
    monkeypatch.setattr(settings, "LOGS_MODE", "mock")
    with pytest.raises(runtime.ScopeUnavailable, match="sample logs"):
        runtime._logs(project.namespace, pods, 30, 0)


@pytest.mark.parametrize(
    "source,details,expected",
    [
        ("deployments", {"record_count": 1}, "stored records"),
        ("ci", {"runs": [{}], "failed_steps": []}, "full logs were not fetched"),
        ("gitops", {"sync": "Synced", "health": "Healthy"}, "health Healthy"),
        ("kubernetes", {"workloads": [{}], "pods": []}, "verified tracked deployments"),
        ("monitoring", {"series": {"cpu_cores": []}}, "cpu_cores"),
        ("logs", {"logs": []}, "no root cause was established"),
    ],
)
def test_degraded_operational_summary(source, details, expected):
    from app.services.chatbot.orchestrator import _describe

    assert expected in _describe({"source_type": source, "status": "ok", **details})


def test_context_record_id_is_only_for_record_sources():
    from pydantic import ValidationError
    from app.schemas.chatbot import ContextRequest

    assert ContextRequest(source="ci", record_id=2).record_id == 2
    with pytest.raises(ValidationError, match="does not support"):
        ContextRequest(source="logs", record_id=2)
