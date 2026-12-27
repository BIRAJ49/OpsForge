from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.project import Environment
from app.services import deployment_service as service

REVISION = "a" * 40


def project():
    return SimpleNamespace(
        id=1,
        environment=Environment.dev,
        namespace="opsforge-tenant-" + "b" * 32 + "-dev",
    )


@pytest.mark.asyncio
async def test_rollout_requests_exact_revision(monkeypatch):
    db = MagicMock()
    app = {"registered": True, "single_source": True, "current_revision": REVISION}
    monkeypatch.setattr(service.argocd_service, "status", AsyncMock(return_value=app))
    sync = AsyncMock(return_value={"status": "pending"})
    monkeypatch.setattr(service.argocd_service, "sync", sync)
    target = project()
    deployment = await service.deploy(db, target, SimpleNamespace(id=2))
    assert deployment.status == "requested"
    assert deployment.deployed_at is None
    await service.start_rollout(target, deployment)
    sync.assert_awaited_once_with(target, revision=REVISION)
    assert deployment.status == "sync_requested"


@pytest.mark.asyncio
async def test_unavailable_revision_and_failed_submission(monkeypatch):
    monkeypatch.setattr(service.argocd_service, "status", AsyncMock(return_value={}))
    db = MagicMock()
    user = SimpleNamespace(id=2)
    target = project()
    with pytest.raises(HTTPException) as exc:
        await service.deploy(db, target, user)
    assert exc.value.status_code == 409
    db.add.assert_not_called()
    rollout = SimpleNamespace(git_revision=REVISION, status="requested")
    monkeypatch.setattr(
        service.argocd_service, "sync", AsyncMock(side_effect=HTTPException(502))
    )
    with pytest.raises(HTTPException):
        await service.start_rollout(target, rollout)
    assert rollout.status == "not_confirmed"


@pytest.mark.parametrize(
    ("app", "expected"),
    [
        ({}, "not_confirmed"),
        ({"registered": True, "current_revision": "b" * 40}, "not_confirmed"),
        (
            {
                "registered": True,
                "current_revision": REVISION,
                "operation_active": True,
            },
            "progressing",
        ),
        (
            {
                "registered": True,
                "current_revision": REVISION,
                "operation_revision": REVISION,
                "operation_phase": "Failed",
            },
            "failed",
        ),
        (
            {
                "registered": True,
                "current_revision": REVISION,
                "sync_status": "Synced",
                "health_status": "Healthy",
                "last_synced_revision": REVISION,
            },
            "healthy",
        ),
        (
            {
                "registered": True,
                "current_revision": REVISION,
                "sync_status": "Synced",
                "health_status": "Healthy",
            },
            "progressing",
        ),
    ],
)
def test_rollout_observation(app, expected):
    rollout = SimpleNamespace(
        git_revision=REVISION, status="sync_requested", deployed_at=None
    )
    service.observe_rollout(rollout, app)
    assert rollout.status == expected
    assert bool(rollout.deployed_at) == (expected == "healthy")
