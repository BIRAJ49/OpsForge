"""Send sync requests to a stand-in that applies the Argo CD API server's rules.

The rules come from the Argo CD v3.5.0 source:
- server/server.go, enforceContentTypes: non-GET calls need a JSON content type.
- server/application/application.go, resolveSourceRevisions: an application with
  auto-sync on cannot be synced to a revision other than its target revision.
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.models.project import Environment
from app.services import argocd_service as argo
from app.services import deployment_service

REVIEWED = "a" * 40
NEWER = "b" * 40


class ArgoServer:
    def __init__(self, *, auto_sync=True, branch_head=REVIEWED, body=None):
        self.auto_sync = auto_sync
        self.branch_head = branch_head
        self.body = body
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        if request.headers.get("content-type") != "application/json":
            return httpx.Response(415, text="Invalid content type")
        revision = json.loads(request.content or b"{}").get("revision")
        if revision and self.auto_sync:
            return httpx.Response(400, json={"message": "auto-sync currently set"})
        if self.body is not None:
            return httpx.Response(200, content=self.body)
        accepted = revision or self.branch_head
        return httpx.Response(200, json={"operation": {"sync": {"revision": accepted}}})


@pytest.fixture
def connect(monkeypatch):
    client = httpx.AsyncClient

    def start(server, **application):
        monkeypatch.setattr(argo, "configured", lambda: True)
        monkeypatch.setattr(argo.settings, "ARGOCD_SERVER", "https://argo.example")
        monkeypatch.setattr(argo, "is_isolated_project", lambda _: True)
        monkeypatch.setattr(argo, "verify_project_namespace", MagicMock())
        monkeypatch.setattr(argo, "_custom_api", MagicMock())
        monkeypatch.setattr(argo, "_ensure_isolated_app_project", MagicMock())
        state = {
            "registered": True,
            "single_source": True,
            "auto_sync": server.auto_sync,
            "current_revision": REVIEWED,
            **application,
        }
        monkeypatch.setattr(argo, "status", AsyncMock(return_value=state))
        monkeypatch.setattr(
            argo.httpx,
            "AsyncClient",
            lambda **options: client(transport=httpx.MockTransport(server), **options),
        )
        return server

    return start


def project():
    return SimpleNamespace(
        id=1,
        name="shop",
        environment=Environment.dev,
        namespace="opsforge-tenant-" + "c" * 32 + "-dev",
    )


@pytest.mark.asyncio
async def test_sync_and_retry_are_accepted_without_a_revision(connect):
    server = connect(ArgoServer(), operation_phase="Failed")
    assert (await argo.sync(project()))["status"] == "pending"
    assert (await argo.retry(project()))["status"] == "pending"
    assert [json.loads(request.content) for request in server.requests] == [{}, {}]


@pytest.mark.asyncio
async def test_auto_sync_application_follows_its_branch(connect):
    server = connect(ArgoServer())
    result = await argo.sync(project(), revision=REVIEWED)
    assert result["revision"] == REVIEWED
    assert json.loads(server.requests[0].content) == {}


@pytest.mark.asyncio
async def test_manual_sync_application_is_pinned_to_the_reviewed_revision(connect):
    server = connect(ArgoServer(auto_sync=False, branch_head=NEWER))
    result = await argo.sync(project(), revision=REVIEWED)
    assert result["revision"] == REVIEWED
    assert json.loads(server.requests[0].content) == {"revision": REVIEWED}


@pytest.mark.asyncio
async def test_deployment_records_the_revision_argo_started(connect):
    connect(ArgoServer(branch_head=NEWER))
    deployment = SimpleNamespace(git_revision=REVIEWED, status="requested")
    await deployment_service.start_rollout(project(), deployment)
    assert deployment.status == "sync_requested"
    assert deployment.git_revision == NEWER


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "body", [b"", b"not json", b"[]", b'{"operation": null}', b'{"operation": {}}']
)
async def test_unreadable_acceptance_keeps_the_reviewed_revision(connect, body):
    connect(ArgoServer(body=body))
    result = await argo.sync(project(), revision=REVIEWED)
    assert result["revision"] == REVIEWED


@pytest.mark.asyncio
async def test_changed_revision_is_refused_before_calling_argo(connect):
    server = connect(ArgoServer(), current_revision=NEWER)
    target = project()
    with pytest.raises(HTTPException) as failure:
        await argo.sync(target, revision=REVIEWED)
    assert failure.value.status_code == 409
    assert server.requests == []
