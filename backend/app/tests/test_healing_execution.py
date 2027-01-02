"""Take healing requests from the API to Git, the cluster and the incident record."""

from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from kubernetes.client import ApiException

from app.api.routes import healing as routes
from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.healing_action import HealingAction
from app.models.project import Environment, Project
from app.schemas.healing_action import PARAMETERS
from app.services import gitops_lifecycle_service as git
from app.services import healing_service
from app.services.kubernetes_service import kubernetes_service
from app.tests.github_repository import URL
from app.tests.gitops_workspace import Workspace
from app.tests.test_project_operations import _token

RESTART = {
    "action_type": "restart deployment",
    "parameters": {"workload": "shop-backend"},
}
INCIDENT = {
    "title": "Checkout is slow",
    "severity": "high",
    "affected_service": "shop-backend",
}


def owned_by(kind=None, name=None):
    owners = [NS(kind=kind, name=name)] if kind else []
    return NS(metadata=NS(name="example", namespace="tenant", owner_references=owners))


class HealingWorkspace(Workspace):
    def __init__(self, client, monkeypatch, admin_token):
        super().__init__(client, monkeypatch)
        self.admin = {"Authorization": f"Bearer {admin_token}"}
        self.core, self.apps = MagicMock(), MagicMock()
        monkeypatch.setattr(kubernetes_service, "_load_config", lambda: True)
        monkeypatch.setattr(kubernetes_service, "core", self.core)
        monkeypatch.setattr(kubernetes_service, "apps", self.apps)
        monkeypatch.setattr(
            healing_service, "verify_project_namespace", lambda _: "tenant"
        )
        monkeypatch.setattr(git.settings, "GITOPS_ROLLBACK_ENABLED", True)
        self.core.read_namespaced_pod.return_value = owned_by("ReplicaSet", "rs")
        self.apps.read_namespaced_replica_set.return_value = owned_by(
            "Deployment", "shop-backend"
        )
        self.apps.read_namespaced_deployment.return_value = NS(
            metadata=NS(name="shop-backend")
        )
        self.application["resources"] = [
            {"kind": "Service", "name": "shop-frontend"},
            {"kind": "Deployment", "name": "shop-backend"},
        ]

    def make_production(self):
        with SessionLocal() as db:
            db.get(Project, self.project).environment = Environment.prod
            db.commit()

    def post(self, path, payload=None, status=200, headers=None):
        response = self.client.post(
            f"/api{path}", headers=headers or self.headers, json=payload
        )
        assert response.status_code == status, response.text
        body = response.json()
        return body["data"] if status < 400 else body["error_code"]

    def request(self, payload, status=201):
        return self.post(
            "/healing/actions", {"project_id": self.project, **payload}, status
        )

    def step(self, action, name, status=200, headers=None):
        return self.post(
            f"/healing/actions/{action['id']}/{name}", None, status, headers
        )

    def execute(self, action, status=200, headers=None):
        return self.step(action, "execute", status, headers)

    def actions(self, headers=None):
        response = self.client.get(
            "/api/healing/actions", headers=headers or self.headers
        )
        return response.json()["data"]

    def audited(self, action):
        with SessionLocal() as db:
            entries = db.query(AuditLog).filter_by(
                resource_type="healing_action", resource_id=str(action["id"])
            )
            return [entry.action for entry in entries.order_by(AuditLog.id)]

    def incident(self, **details):
        return self.post(
            "/incidents", {"project_id": self.project, **INCIDENT, **details}, 201
        )

    def release(self, content):
        """Deploy another version, as Argo CD would record it."""
        previous = self.repository.branches["main"]
        current = self.repository.push({"k8s/backend-deployment.yaml": content})
        self.application["history"] = [
            {"revision": sha, "deployedAt": day, "rollback_candidate": True}
            for sha, day in ((current, "2026-12-02"), (previous, "2026-12-01"))
        ]
        self.sync_to(current)
        return previous, current


@pytest.fixture
def workspace(client, monkeypatch, admin_token):
    return HealingWorkspace(client, monkeypatch, admin_token)


def test_restart_targets_the_deployment_behind_a_pod(workspace):
    action = workspace.request(
        {
            "action_type": "restart deployment",
            "parameters": {
                "pod_name": "shop-backend-7d9-x1",
                "namespace": "tenant",
                "status": "CrashLoopBackOff",
                "recommended_command": "not stored",
            },
        }
    )
    assert action["project_name"] == "shop"
    assert action["requires_admin_approval"] is False
    assert action["parameters"] == {
        "workload": "shop-backend",
        "pod_name": "shop-backend-7d9-x1",
        "namespace": "tenant",
        "status": "CrashLoopBackOff",
    }
    workspace.apps.patch_namespaced_deployment.assert_not_called()
    # The pod is replaced before somebody runs the request.
    workspace.core.read_namespaced_pod.side_effect = ApiException(status=404)
    executed = workspace.execute(action)
    assert executed["status"] == "restart_requested"
    assert executed["executed_at"]
    patch = workspace.apps.patch_namespaced_deployment.call_args.kwargs
    assert (patch["name"], patch["namespace"]) == ("shop-backend", "tenant")
    assert "health" not in executed["result"]
    assert workspace.execute(action, 409) == "ACTION_ALREADY_HANDLED"


@pytest.mark.parametrize(
    ("pod", "owner", "namespace", "status", "code"),
    [
        (ApiException(status=404), None, "tenant", 404, "POD_NOT_FOUND"),
        (ApiException(status=500), None, "tenant", 502, "UPSTREAM_FAILURE"),
        (None, None, "tenant", 409, "POD_WITHOUT_DEPLOYMENT"),
        (None, None, "other", 409, "CONFLICT"),
    ],
)
def test_unusable_pods_are_refused_before_anything_is_recorded(
    workspace, pod, owner, namespace, status, code
):
    workspace.core.read_namespaced_pod.side_effect = pod
    workspace.core.read_namespaced_pod.return_value = owned_by(owner)
    parameters = {"pod_name": "shop-job-1", "namespace": namespace}
    payload = {"action_type": "restart deployment", "parameters": parameters}
    assert workspace.request(payload, status) == code
    assert workspace.actions() == []


@pytest.mark.parametrize(
    ("failure", "status", "code", "outcome"),
    [
        (ApiException(status=404), 409, "DEPLOYMENT_NOT_RUNNING", "rejected"),
        (ApiException(status=500), 502, "UPSTREAM_FAILURE", "not_confirmed"),
    ],
)
def test_failed_restarts_are_recorded_and_not_repeated(
    workspace, failure, status, code, outcome
):
    action = workspace.request(RESTART)
    workspace.apps.patch_namespaced_deployment.side_effect = failure
    assert workspace.execute(action, status) == code
    row = workspace.actions()[0]
    assert (row["status"], row["executed_at"]) == (outcome, None)
    assert workspace.execute(action, 409) == "ACTION_ALREADY_HANDLED"
    workspace.apps.patch_namespaced_deployment.assert_called_once()


def test_a_running_action_says_when_it_started(workspace, monkeypatch):
    """The clean-up needs it, in case the server stops before there is a result."""
    seen = []

    async def perform(db, action, *_rest):
        db.refresh(action)
        seen.append((action.status, action.executed_at))
        return {"status": "submitted"}

    monkeypatch.setattr(routes, "perform_action", perform)
    workspace.execute(workspace.request(RESTART))
    [(status, started)] = seen
    assert status == "executing"
    assert started is not None


def test_unexpected_failures_stay_private(workspace, monkeypatch):
    perform = AsyncMock(side_effect=RuntimeError("private diagnostics"))
    monkeypatch.setattr(routes, "perform_action", perform)
    action = workspace.request(RESTART)
    assert workspace.execute(action, 502) == "UPSTREAM_FAILURE"
    assert workspace.actions()[0]["status"] == "not_confirmed"


def test_production_changes_wait_for_an_administrator(workspace):
    workspace.make_production()
    action = workspace.request(RESTART)
    assert action["requires_admin_approval"] is True
    assert workspace.execute(action, 403) == "APPROVAL_REQUIRED"
    approve = f"/healing/actions/{action['id']}/approve"
    assert workspace.post(approve, status=403) == "FORBIDDEN"
    listed = workspace.actions(workspace.admin)
    assert [(row["id"], row["project_name"]) for row in listed] == [
        (action["id"], "shop")
    ]
    approved = workspace.post(approve, headers=workspace.admin)
    assert approved["status"] == "approved"
    again = workspace.post(approve, status=409, headers=workspace.admin)
    assert again == "ACTION_ALREADY_HANDLED"
    assert workspace.execute(action)["status"] == "restart_requested"


@pytest.mark.parametrize("approved", [False, True])
def test_administrators_decline_requests_that_have_not_run(workspace, approved):
    workspace.make_production()
    action = workspace.request(RESTART)
    if approved:
        workspace.step(action, "approve", headers=workspace.admin)
    assert workspace.step(action, "decline", 403) == "FORBIDDEN"
    declined = workspace.step(action, "decline", headers=workspace.admin)
    assert (declined["status"], declined["project_name"]) == ("declined", "shop")
    for name in ("approve", "decline", "cancel", "execute"):
        refused = workspace.step(action, name, 409, workspace.admin)
        assert refused == "ACTION_ALREADY_HANDLED"
    workspace.apps.patch_namespaced_deployment.assert_not_called()
    assert workspace.audited(action)[-1] == "Healing action decline"


def test_owners_cancel_their_requests_until_they_run(workspace, client):
    action = workspace.request(RESTART)
    assert workspace.step({"id": 999}, "cancel", 404) == "NOT_FOUND"
    stranger = {"Authorization": f"Bearer {_token(client, 'stranger@example.com')}"}
    assert workspace.step(action, "cancel", 404, stranger) == "NOT_FOUND"
    assert workspace.step(action, "cancel")["status"] == "cancelled"
    assert workspace.execute(action, 409) == "ACTION_ALREADY_HANDLED"
    workspace.apps.patch_namespaced_deployment.assert_not_called()
    assert workspace.audited(action)[-1] == "Healing action cancellation"

    executed = workspace.request(RESTART)
    workspace.execute(executed)
    assert workspace.step(executed, "cancel", 409) == "ACTION_ALREADY_HANDLED"
    assert workspace.actions()[0]["status"] == "restart_requested"


def test_scale_opens_a_pull_request_that_is_followed_as_a_deployment(workspace):
    head = workspace.repository.branches["main"]
    parameters = {"workload": "shop-backend", "replicas": 4, "expected_head": head}
    action = workspace.request(
        {"action_type": "scale deployment", "parameters": parameters}
    )
    workspace.token = None
    assert workspace.execute(action, 409) == "GITHUB_CONNECTION_REQUIRED"
    workspace.token = "token"
    executed = workspace.execute(action)
    assert executed["status"] == "pull_request_created"
    assert executed["result"]["pull_request_url"] == f"{URL}/pull/1"
    workspace.repository.merge(1)
    deployment = workspace.refresh({"id": executed["deployment_id"]})
    assert deployment["change_summary"] == "scale shop-backend to 4"
    assert deployment["status"] == "awaiting_sync"


def test_scale_is_rejected_when_the_repository_moved_on(workspace):
    head = workspace.repository.branches["main"]
    parameters = {"workload": "shop-backend", "replicas": 4, "expected_head": head}
    action = workspace.request(
        {"action_type": "scale deployment", "parameters": parameters}
    )
    workspace.repository.push({"README.md": "later"})
    assert workspace.execute(action, 409) == "GIT_STATE_CHANGED"
    assert workspace.actions()[0]["status"] == "rejected"
    assert not workspace.repository.pulls


def test_incident_rollback_restores_the_previous_version_through_git(workspace):
    previous, current = workspace.release("kind: Deployment\n")
    incident = workspace.incident()
    action = workspace.post(f"/incidents/{incident['id']}/rollback", status=201)
    assert (action["action_type"], action["incident_id"]) == (
        "rollback deployment",
        incident["id"],
    )
    assert action["parameters"] == {
        "revision": previous,
        "expected_head": current,
        "expected_path": "k8s",
        "expected_repo": URL,
        "expected_branch": "main",
    }
    assert not workspace.repository.pulls
    executed = workspace.execute(action)
    assert executed["status"] == "pull_request_created"
    path = "k8s/backend-deployment.yaml"
    restored = workspace.repository.files(workspace.repository.pulls[1]["head"])
    original = workspace.repository.trees[
        workspace.repository.commits[previous]["tree"]
    ]
    assert restored == original
    assert workspace.repository.files()[path] == "kind: Deployment\n"


@pytest.mark.parametrize(
    "service", ["shop-backend", "tenant/shop-backend-7d9f8b6c5-x2k4p"]
)
def test_incident_restart_finds_the_deployment(workspace, service):
    incident = workspace.incident(affected_service=service)
    action = workspace.post(f"/incidents/{incident['id']}/restart", status=201)
    assert action["parameters"]["workload"] == "shop-backend"
    assert action["incident_id"] == incident["id"]
    assert action["status"] == "requested"


@pytest.mark.parametrize(
    ("button", "code"),
    [("restart", "INCIDENT_TARGET_UNKNOWN"), ("rollback", "ROLLBACK_UNAVAILABLE")],
)
def test_incidents_without_a_clear_target_explain_why(workspace, button, code):
    incident = workspace.incident(affected_service="shop-frontend")
    path = f"/incidents/{incident['id']}/{button}"
    assert workspace.post(path, status=409) == code
    assert workspace.actions() == []


def test_incident_actions_update_the_incident(workspace):
    created = workspace.execute(
        workspace.request({"action_type": "create incident", "parameters": INCIDENT})
    )
    assert created["status"] == "executed"
    path = f"/api/incidents/{created['incident_id']}"
    incident = workspace.client.get(path, headers=workspace.headers).json()["data"]
    assert (incident["title"], incident["status"]) == (INCIDENT["title"], "open")
    resolve = {"action_type": "mark resolved", "incident_id": incident["id"]}
    assert workspace.execute(workspace.request(resolve))["status"] == "executed"
    incident = workspace.client.get(path, headers=workspace.headers).json()["data"]
    assert incident["status"] == "resolved"
    assert incident["resolved_by"]


def test_incident_that_was_deleted_cannot_be_resolved():
    action = NS(action_type="mark resolved", incident_id=None)
    with pytest.raises(HTTPException) as exc:
        healing_service._update_incident(None, action, None, None, {})
    assert exc.value.status_code == 409


def test_log_collection_keeps_no_log_lines(workspace):
    payload = {"action_type": "collect logs", "parameters": {"pod_name": "web-1"}}
    workspace.core.list_pod_for_all_namespaces.return_value = NS(
        items=[NS(metadata=NS(name="web-1", namespace="tenant"))]
    )
    workspace.core.read_namespaced_pod_log.return_value = "private customer data"
    executed = workspace.execute(workspace.request(payload))
    assert executed["status"] == "executed"
    assert "private customer data" not in str(executed)


@pytest.mark.parametrize(
    "payload",
    [
        {"action_type": "delete cluster"},
        {"action_type": "restart deployment"},
        {
            "action_type": "restart deployment",
            "parameters": {"workload": "web; rm -rf /"},
        },
        {
            "action_type": "scale deployment",
            "parameters": {"workload": "web", "replicas": 3},
        },
        {
            "action_type": "scale deployment",
            "parameters": {
                "workload": "web",
                "replicas": 51,
                "expected_head": "a" * 40,
            },
        },
        {
            "action_type": "rollback deployment",
            "parameters": {"revision": "a" * 40},
        },
        {"action_type": "collect logs", "parameters": {}},
        {"action_type": "create incident", "parameters": {"title": "Slow"}},
        {"action_type": "mark resolved"},
    ],
)
def test_incomplete_requests_are_refused_when_they_are_made(workspace, payload):
    assert workspace.request(payload, 422) == "VALIDATION_ERROR"
    assert workspace.actions() == []


def test_requests_stay_within_one_project(workspace):
    no_project = {**RESTART, "project_id": None}
    assert workspace.request(no_project, 409) == "CONFLICT"
    foreign_deployment = {**RESTART, "deployment_id": 999}
    assert workspace.request(foreign_deployment, 404) == "NOT_FOUND"
    assert workspace.actions() == []


def test_older_requests_without_reviewed_details_are_not_run(workspace):
    with SessionLocal() as db:
        action = HealingAction(
            project_id=workspace.project,
            action_type="scale deployment",
            parameters={"workload": "shop-backend", "replicas": 4},
            status="requested",
        )
        orphan = HealingAction(
            action_type="collect logs",
            requested_by=db.get(Project, workspace.project).owner_id,
            status="requested",
        )
        db.add_all([action, orphan])
        db.commit()
        older, orphaned = {"id": action.id}, {"id": orphan.id}
    assert workspace.execute(older, 409) == "HEALING_REQUEST_INCOMPLETE"
    assert workspace.execute(orphaned, 409) == "CONFLICT"
    names = {row["id"]: row["project_name"] for row in workspace.actions()}
    assert names == {older["id"]: "shop", orphaned["id"]: None}
    assert not workspace.repository.requests


def test_analysis_recommends_actions_the_api_accepts():
    signal = "CrashLoopBackOff: deployment failed after the new image was released"
    result = healing_service.analyze(signal)
    assert result["analysis"]["severity"] in {"high", "critical"}
    assert set(result["recommended_actions"]) <= set(PARAMETERS)
    assert {"collect logs", "create incident"} <= set(result["recommended_actions"])


def test_only_administrators_approve():
    with pytest.raises(HTTPException) as exc:
        healing_service.approve_action(NS(status="requested"), NS(id=1, role="USER"))
    assert exc.value.status_code == 403
