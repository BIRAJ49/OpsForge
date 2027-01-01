"""A request that waits for another service must not keep a database connection.

There are only a few connections. When all of them wait for a slow service, nobody else
can use the site.
"""

import io
import zipfile
from inspect import iscoroutinefunction

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.api.routes import healing, incidents, integrations, project_analysis, security
from app.api.routes import logs as log_routes
from app.core.database import SessionLocal, engine, release_connection
from app.core.security import create_access_token
from app.main import app
from app.models.deployment import Deployment
from app.models.gitops_operation import GitOpsOperation
from app.models.healing_action import HealingAction
from app.models.incident import Incident
from app.models.project import Project
from app.models.project_analysis import ProjectAnalysis
from app.models.user import User, UserRole
from app.services import (
    argocd_service,
    deployment_service,
    generate_from_analysis_service,
    github_service,
    gitops_lifecycle_service,
    healing_service,
    logs_service,
    monitoring_service,
    project_alert_incident_service,
    project_evidence_service,
    project_pod_logs_service,
    project_workload_service,
    trivy_service,
)
from app.services.kubernetes_service import kubernetes_service
from app.tests.sample_repositories import analyze
from app.tests.test_chatbot_foundation import make_project

REPOSITORY = "https://github.com/example/shop"
REVISION = "a" * 40
ALERT = "b" * 64
CODE = {"requirements.txt": "fastapi\n", "main.py": "app = 1\n"}
MONITORING = "/api/monitoring/projects/{project}"
GITOPS = "/api/projects/{project}/gitops"
ROLLBACK = {
    "confirmed": True,
    "revision": REVISION,
    "expected_head": REVISION,
    "expected_path": "k8s",
    "expected_repo": REPOSITORY,
    "expected_branch": "main",
}
RESTART = {"action_type": "restart deployment", "parameters": {"workload": "web"}}


class Service:
    """Stands in for another service, and notes how many connections are taken."""

    def __init__(self, monkeypatch):
        self.monkeypatch = monkeypatch
        self.taken = []

    def replace(self, place, name):
        def answer(*_args, **_kwargs):
            self.taken.append(engine.pool.checkedout())
            raise HTTPException(503, "The service is not available")

        async def later(*args, **kwargs):
            answer(*args, **kwargs)

        waits = iscoroutinefunction(getattr(place, name))
        self.monkeypatch.setattr(place, name, later if waits else answer)


def _sign_in(role):
    """Without a real password, because hashing one takes most of the time of a test."""
    with SessionLocal() as db:
        user = User(
            name="Test",
            email=f"{role.value}@example.com".lower(),
            password_hash="none",
            role=role,
            is_verified=True,
        )
        db.add(user)
        db.commit()
        return {"Authorization": f"Bearer {create_access_token(user)}"}


@pytest.fixture
def client():
    """Without starting the server, which would hash the password of the admin."""
    return TestClient(app)


@pytest.fixture
def service(monkeypatch):
    return Service(monkeypatch)


@pytest.fixture
def shop(client, tmp_path):
    """A project with everything the requests below ask for."""
    headers = _sign_in(UserRole.USER)
    project_id = make_project(client, headers)
    with SessionLocal() as db:
        project = db.get(Project, project_id)
        project.github_repo_url = REPOSITORY
        incident = Incident(
            project_id=project_id,
            title="Down",
            severity="high",
            affected_service="web",
            source="manual",
            status="open",
        )
        action = HealingAction(
            project_id=project_id,
            action_type="restart deployment",
            parameters={"workload": "web", "namespace": project.namespace},
            requested_by=project.owner_id,
            status="approved",
        )
        deployment = Deployment(
            project_id=project_id,
            environment=project.environment.value,
            namespace=project.namespace,
            image_name="shop",
            image_tag="1",
            replicas=1,
            git_revision=REVISION,
            deployed_by=project.owner_id,
            status="requested",
        )
        known = analyze(tmp_path, CODE)
        analysis = ProjectAnalysis(
            project_id=project_id,
            owner_id=project.owner_id,
            analysis_json=known.analysis_json,
            detected_project_type=known.detected_project_type,
        )
        db.add_all([incident, action, deployment, analysis])
        db.commit()
        return {
            "headers": headers,
            "project": project_id,
            "incident": incident.id,
            "action": action.id,
            "deployment": deployment.id,
        }


def _check(client, service, shop, method, path, **request):
    client.request(
        method,
        path.format(**shop),
        headers=request.pop("headers", None) or shop["headers"],
        **request,
    )
    assert service.taken == [0]


@pytest.mark.parametrize(
    "path, place, name",
    [
        (MONITORING, monitoring_service, "project_overview"),
        (f"{MONITORING}/workloads", project_workload_service, "project_workloads"),
        (
            f"{MONITORING}/evidence",
            project_evidence_service,
            "verify_project_namespace",
        ),
        ("/api/logs", log_routes, "verify_project_namespace"),
        ("/api/logs?project_id={project}", log_routes, "verify_project_namespace"),
        ("/api/logs/services", log_routes, "verify_project_namespace"),
        ("/api/logs/search?q=error", log_routes, "verify_project_namespace"),
        ("/api/logs/projects/{project}/targets", project_pod_logs_service, "targets"),
        (
            "/api/logs/projects/{project}/pod?pod=web-1&container=web",
            project_pod_logs_service,
            "pod_logs",
        ),
        ("/api/kubernetes/namespaces", kubernetes_service, "namespaces"),
        ("/api/kubernetes/pods", kubernetes_service, "list_resource"),
        ("/api/kubernetes/deployments", kubernetes_service, "list_resource"),
        ("/api/kubernetes/services", kubernetes_service, "list_resource"),
        ("/api/kubernetes/ingress", kubernetes_service, "list_resource"),
        ("/api/kubernetes/configmaps", kubernetes_service, "list_resource"),
        ("/api/kubernetes/hpa", kubernetes_service, "list_resource"),
        ("/api/kubernetes/pods/web-1/logs", kubernetes_service, "pod_logs"),
        ("/api/kubernetes/pods/web-1/events", kubernetes_service, "pod_events"),
        ("/api/gitops/applications", argocd_service, "list_applications"),
        (f"{GITOPS}/status", argocd_service, "status"),
        (f"{GITOPS}/history", argocd_service, "history"),
        (
            f"{GITOPS}/rollback-preview?revision={REVISION}",
            gitops_lifecycle_service,
            "rollback",
        ),
        ("/api/projects/{project}/github/branches", github_service, "list_branches"),
        ("/api/security/scanner", security, "scanner_available"),
    ],
)
def test_looking_something_up(client, service, shop, path, place, name):
    service.replace(place, name)
    _check(client, service, shop, "GET", path)


@pytest.mark.parametrize(
    "path, place, name",
    [
        ("/api/monitoring/overview", monitoring_service, "overview"),
        ("/api/monitoring/cpu", monitoring_service, "metric"),
        ("/api/monitoring/memory", monitoring_service, "metric"),
        ("/api/monitoring/request-rate", monitoring_service, "metric"),
        ("/api/monitoring/error-rate", monitoring_service, "metric"),
        ("/api/monitoring/latency", monitoring_service, "metric"),
        ("/api/monitoring/alerts", monitoring_service, "alerts"),
        ("/api/logs", logs_service, "logs"),
    ],
)
def test_what_an_admin_looks_up(client, service, shop, path, place, name):
    service.replace(place, name)
    headers = _sign_in(UserRole.ADMIN)
    _check(client, service, shop, "GET", path, headers=headers)


@pytest.mark.parametrize(
    "path, place, name, body",
    [
        (
            f"{MONITORING}/alerts/{ALERT}/incident",
            project_alert_incident_service,
            "_active_alert",
            None,
        ),
        (
            "/api/kubernetes/incidents/analyze",
            kubernetes_service,
            "analyze_cluster_incidents",
            None,
        ),
        (
            "/api/kubernetes/incidents/web-1/ai-fix",
            kubernetes_service,
            "detailed_pod_ai_fix",
            None,
        ),
        (
            f"{GITOPS}/application",
            gitops_lifecycle_service,
            "registration_preflight",
            None,
        ),
        (f"{GITOPS}/sync", argocd_service, "sync", None),
        (f"{GITOPS}/refresh", argocd_service, "refresh", None),
        (f"{GITOPS}/retry?confirmed=true", argocd_service, "retry", None),
        (f"{GITOPS}/rollback", gitops_lifecycle_service, "rollback", ROLLBACK),
        (
            "/api/projects/{project}/deploy",
            argocd_service,
            "status",
            {"confirmed": True},
        ),
        (
            "/api/deployments/{deployment}/refresh",
            deployment_service,
            "refresh",
            None,
        ),
        (
            "/api/projects/{project}/analyze-github-repo",
            project_analysis,
            "clone_github_repo",
            {},
        ),
        (
            "/api/projects/import-from-github",
            project_analysis,
            "clone_github_repo",
            {"project_name": "copy", "github_repo_url": REPOSITORY},
        ),
        (
            "/api/projects/{project}/generate-from-analysis",
            generate_from_analysis_service,
            "_ai_refine_specs",
            None,
        ),
        (
            "/api/projects/{project}/regenerate-file",
            generate_from_analysis_service,
            "_ai_refine_specs",
            {"file_path": "README.md"},
        ),
        ("/api/healing/actions/{action}/execute", healing, "perform_action", None),
        ("/api/incidents/{incident}/restart", incidents, "incident_parameters", None),
    ],
)
def test_asking_for_something(client, service, shop, path, place, name, body):
    service.replace(place, name)
    _check(client, service, shop, "POST", path, json=body)


def test_registering_waits_for_the_cluster_without_a_connection(
    client, service, shop, monkeypatch
):
    async def evidence(*_):
        return {"revision": REVISION}

    monkeypatch.setattr(gitops_lifecycle_service, "registration_preflight", evidence)
    service.replace(argocd_service, "create_or_update_application")
    _check(client, service, shop, "POST", f"{GITOPS}/application")


def test_the_rollout_waits_without_a_connection(client, service, shop, monkeypatch):
    async def status(_):
        return {
            "registered": True,
            "single_source": True,
            "current_revision": REVISION,
        }

    monkeypatch.setattr(argocd_service, "status", status)
    service.replace(argocd_service, "sync")
    path = "/api/projects/{project}/deploy"
    _check(client, service, shop, "POST", path, json={"confirmed": True})


def test_a_restart_looks_for_its_target_without_a_connection(client, service, shop):
    service.replace(healing_service, "verify_project_namespace")
    body = {**RESTART, "project_id": shop["project"]}
    _check(client, service, shop, "POST", "/api/healing/actions", json=body)


def test_deleting_a_registered_project_asks_the_cluster_without_a_connection(
    client, service, shop
):
    with SessionLocal() as db:
        db.add(
            GitOpsOperation(
                project_id=shop["project"], kind="registration", status="applied"
            )
        )
        db.commit()
    service.replace(argocd_service, "_get_application_from_kubernetes")
    _check(client, service, shop, "DELETE", "/api/projects/{project}")


@pytest.mark.parametrize("step", ["clone_github_repo", "_run_scan"])
def test_a_scan_runs_without_a_connection(
    client, service, shop, monkeypatch, tmp_path, step
):
    monkeypatch.setattr(trivy_service, "scanner_available", lambda: True)
    monkeypatch.setattr(trivy_service, "clone_github_repo", lambda *_, **__: tmp_path)
    monkeypatch.setattr(trivy_service, "cleanup_upload_path", lambda _: None)
    service.replace(trivy_service, step)
    path = "/api/security/scan/project/{project}?scan_type=source"
    _check(client, service, shop, "POST", path)


def test_uploaded_code_is_read_without_a_connection(client, service, shop):
    service.replace(project_analysis, "read_code")
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        for name, content in CODE.items():
            archive.writestr(name, content)
    _check(
        client,
        service,
        shop,
        "POST",
        "/api/projects/upload",
        data={"project_name": "copy"},
        files={"file": ("shop.zip", packed.getvalue(), "application/zip")},
    )


def test_connecting_github_waits_without_a_connection(
    client, service, shop, monkeypatch
):
    with SessionLocal() as db:
        owner = db.get(Project, shop["project"]).owner_id
    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_ID", "id")
    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_SECRET", "example")
    monkeypatch.setattr(integrations, "_github_oauth_user", lambda *_: owner)
    service.replace(integrations, "_github_access")
    path = "/api/integrations/github/oauth/callback?code=1&state=2"
    _check(client, service, shop, "GET", path)


def test_what_was_read_stays_usable_and_can_still_be_changed(shop):
    with SessionLocal() as db:
        project = db.get(Project, shop["project"])
        release_connection(db)

        assert project.github_repo_url == REPOSITORY
        assert engine.pool.checkedout() == 0

        project.github_repo_url = None
        db.commit()
        assert db.get(Project, shop["project"]).github_repo_url is None


def test_a_change_from_before_is_saved_first(shop):
    with SessionLocal() as db:
        db.get(Project, shop["project"]).stack = "Changed"
        release_connection(db)
    with SessionLocal() as db:
        assert db.get(Project, shop["project"]).stack == "Changed"
