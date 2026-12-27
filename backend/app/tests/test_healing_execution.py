from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.project import Environment
from app.services import healing_service as healing
from app.services.healing_gitops_service import scaled_manifest


def project():
    return SimpleNamespace(namespace="tenant", environment=Environment.prod)


@pytest.mark.parametrize(
    "kind", ["restart deployment", "scale deployment", "rollback deployment"]
)
def test_production_approval_required(kind):
    action = SimpleNamespace(status="requested", action_type=kind)
    target = project()
    with pytest.raises(HTTPException) as exc:
        healing.validate_execution(action, target)
    assert exc.value.status_code == 403
    action.status = "approved"
    healing.validate_execution(action, target)
    action.status = "executing"
    with pytest.raises(HTTPException):
        healing.validate_execution(action, target)


@pytest.mark.asyncio
async def test_restart_is_scoped_and_not_claimed_healthy(monkeypatch):
    action = SimpleNamespace(
        action_type="restart deployment", parameters={"pod_name": "pod"}
    )
    monkeypatch.setattr(healing, "verify_project_namespace", lambda _: "tenant")
    restart = MagicMock(return_value={"status": "executed"})
    monkeypatch.setattr(healing.kubernetes_service, "restart_pod_owner", restart)
    result = await healing.perform_action(action, project(), None)
    assert result["status"] == "restart_requested"
    restart.assert_called_once_with("pod", "tenant", {"tenant"})
    action.parameters["namespace"] = "other"
    with pytest.raises(HTTPException):
        await healing.perform_action(action, project(), None)


@pytest.mark.asyncio
async def test_scale_routes_to_git_proposal(monkeypatch):
    action = SimpleNamespace(action_type="scale deployment", parameters={"replicas": 3})
    proposal = AsyncMock(return_value={"status": "pull_request_created"})
    monkeypatch.setattr(healing, "propose_scale", proposal)
    target = project()
    result = await healing.perform_action(action, target, "token")
    assert result["status"] == "pull_request_created"
    proposal.assert_awaited_once_with(target, action.parameters, "token")


def test_manifest_changes_only_replica_count():
    content = "kind: Deployment\nmetadata:\n  name: web\nspec:\n  replicas: 1\n  selector: {}\n"
    assert "replicas: 3" in scaled_manifest(content, project(), "web", 3)
    with pytest.raises(HTTPException):
        scaled_manifest(content, project(), "other", 3)
    with pytest.raises(HTTPException):
        scaled_manifest(content, project(), "web", 1)
