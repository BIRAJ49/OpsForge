from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.project import Environment
from app.services import healing_service as healing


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
    action = SimpleNamespace(
        action_type="scale deployment",
        parameters={"workload": "web", "replicas": 3, "expected_head": "a" * 40},
    )
    proposal = AsyncMock(return_value={"status": "pull_request_created"})
    monkeypatch.setattr(healing, "propose_scale", proposal)
    target = project()
    result = await healing.perform_action(action, target, "token")
    assert result["status"] == "pull_request_created"
    proposal.assert_awaited_once_with(
        target, "token", workload="web", replicas=3, expected_head="a" * 40
    )
    action.parameters["expected_head"] = ""
    with pytest.raises(HTTPException) as exc:
        await healing.perform_action(action, target, "token")
    assert exc.value.status_code == 400
    proposal.assert_awaited_once()


@pytest.mark.asyncio
async def test_rollback_uses_pinned_preview(monkeypatch):
    action = SimpleNamespace(
        action_type="rollback deployment",
        parameters={
            "revision": "a" * 40,
            "expected_head": "b" * 40,
            "expected_path": "k8s",
            "expected_repo": "https://github.com/example/repo",
            "expected_branch": "main",
        },
    )
    target = project()
    rollback = AsyncMock(return_value={"status": "pull_request_created"})
    monkeypatch.setattr(healing.gitops_lifecycle_service, "rollback", rollback)
    result = await healing.perform_action(action, target, "token")
    assert result["status"] == "pull_request_created"
    assert rollback.await_args.kwargs["expected_head"] == "b" * 40
    action.parameters.pop("expected_head")
    with pytest.raises(HTTPException):
        await healing.perform_action(action, target, "token")


@pytest.mark.parametrize(
    ("failure", "http_status", "action_status"),
    [
        (HTTPException(409, "The reviewed target changed"), 409, "rejected"),
        (HTTPException(503, "private provider diagnostics"), 503, "not_confirmed"),
        (RuntimeError("private provider diagnostics"), 502, "not_confirmed"),
    ],
)
def test_execution_failures_are_recorded_and_not_retried(
    client, monkeypatch, failure, http_status, action_status
):
    from app.api.routes import healing as routes
    from app.tests.test_project_operations import _create_project, _token

    token = _token(client, "healing-failure@example.com")
    target = _create_project(client, token, "healing-failure")
    headers = {"Authorization": f"Bearer {token}"}
    perform = AsyncMock(side_effect=failure)
    monkeypatch.setattr(routes, "perform_action", perform)
    created = client.post(
        "/api/healing/actions",
        headers=headers,
        json={
            "project_id": target["id"],
            "action_type": "restart deployment",
            "parameters": {"pod_name": "example"},
        },
    )
    assert created.status_code == 201
    action_id = created.json()["data"]["id"]
    endpoint = f"/api/healing/actions/{action_id}/execute"
    failed = client.post(endpoint, headers=headers)
    assert failed.status_code == http_status, failed.text
    assert "private provider diagnostics" not in failed.text
    actions = client.get("/api/healing/actions", headers=headers).json()["data"]
    assert actions[0]["status"] == action_status
    assert actions[0]["executed_at"] is None
    assert client.post(endpoint, headers=headers).status_code == 409
    perform.assert_awaited_once()


def test_request_rejects_cross_project_deployment_and_unscoped_mutation():
    db = MagicMock()
    requester = SimpleNamespace(id=1)
    payload = SimpleNamespace(
        action_type="restart deployment",
        parameters={},
        project_id=2,
        deployment_id=3,
        incident_id=None,
    )
    db.get.return_value = SimpleNamespace(project_id=9)
    with pytest.raises(HTTPException) as exc:
        healing.request_action(db, requester, payload)
    assert exc.value.status_code == 404
    db.add.assert_not_called()
    payload.project_id = payload.deployment_id = None
    with pytest.raises(HTTPException) as exc:
        healing.request_action(db, requester, payload)
    assert exc.value.status_code == 409
    db.add.assert_not_called()


def test_approval_and_missing_project_contracts():
    from app.models.user import UserRole

    action = SimpleNamespace(status="requested", action_type="restart deployment")
    user = SimpleNamespace(id=1, role=UserRole.USER)
    with pytest.raises(HTTPException) as exc:
        healing.approve_action(action, user)
    assert exc.value.status_code == 403
    user.role = UserRole.ADMIN
    action.status = "approved"
    with pytest.raises(HTTPException) as exc:
        healing.approve_action(action, user)
    assert exc.value.status_code == 409
    with pytest.raises(HTTPException) as exc:
        healing.validate_execution(action, None)
    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_log_collection_refuses_missing_pods_and_unknown_outcomes(monkeypatch):
    action = SimpleNamespace(action_type="collect logs", parameters={})
    target = project()
    monkeypatch.setattr(healing, "verify_project_namespace", lambda _: target.namespace)
    logs = MagicMock(return_value={"status": "error", "logs": ["private"]})
    monkeypatch.setattr(healing.kubernetes_service, "pod_logs", logs)
    with pytest.raises(HTTPException) as exc:
        await healing.perform_action(action, target, None)
    assert exc.value.status_code == 400
    logs.assert_not_called()
    action.parameters["pod_name"] = "pod"
    with pytest.raises(HTTPException) as exc:
        await healing.perform_action(action, target, None)
    assert exc.value.status_code == 502
    assert "private" not in exc.value.detail
    action.action_type = "mark resolved"
    with pytest.raises(HTTPException) as exc:
        await healing.perform_action(action, target, None)
    assert exc.value.status_code == 409
