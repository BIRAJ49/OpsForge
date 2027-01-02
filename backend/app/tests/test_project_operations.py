import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.project import Project
from app.models.user import User
from app.services import argocd_service, monitoring_service


def _token(client, email):
    client.post(
        "/api/auth/register",
        json={"name": "Developer", "email": email, "password": "password-123"},
    )
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == email)).is_verified = True
        db.commit()
    login = client.post(
        "/api/auth/login", json={"email": email, "password": "password-123"}
    )
    return login.json()["data"]["access_token"]


def _create_project(client, token, name, **details):
    return client.post(
        "/api/projects",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "name": name,
            "app_type": "backend",
            "deployment_type": "gitops",
            "environment": "dev",
            **details,
        },
    ).json()["data"]


def test_project_application_list_and_monitoring_are_isolated(client, monkeypatch):
    first = _token(client, "first@example.com")
    second = _token(client, "second@example.com")
    own = _create_project(client, first, "first-app")
    other = _create_project(client, second, "second-app")
    apps = []
    with SessionLocal() as db:
        for project in (own, other):
            row = db.get(Project, project["id"])
            row.github_repo_url = f"https://github.com/example/{row.name}"
            apps.append(
                {
                    "app_name": row.namespace,
                    "project_id": str(row.id),
                    "owner_id": str(row.owner_id),
                    "environment": row.environment.value,
                    "managed_by": "opsforge",
                    "project": row.namespace,
                    "destination_namespace": row.namespace,
                    "destination_server": argocd_service.LOCAL_CLUSTER,
                    "repo_url": row.github_repo_url,
                }
            )
        db.commit()
    apps.append({"app_name": "platform", "destination_namespace": "opsforge-system"})
    monkeypatch.setattr(
        argocd_service,
        "list_applications",
        AsyncMock(return_value={"mode": "argocd_api", "items": apps}),
    )
    overview = AsyncMock(return_value={"project_id": own["id"], "mode": "argocd_api"})
    monkeypatch.setattr(monitoring_service, "project_overview", overview)
    headers = {"Authorization": f"Bearer {first}"}

    response = client.get("/api/gitops/applications", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["items"] == [apps[0]]
    assert (
        client.get(
            f"/api/monitoring/projects/{other['id']}", headers=headers
        ).status_code
        == 404
    )
    overview.assert_not_called()
    for endpoint in ("overview", "cpu", "memory", "alerts"):
        assert (
            client.get(f"/api/monitoring/{endpoint}", headers=headers).status_code
            == 403
        )
    response = client.get(f"/api/monitoring/projects/{own['id']}", headers=headers)
    assert response.status_code == 200
    assert response.json()["data"]["project_id"] == own["id"]
    assert overview.call_args.args[0].id == own["id"]


def test_project_overview_reports_real_state_and_never_falls_back_to_cluster(
    monkeypatch,
):
    project = SimpleNamespace(id=42, monitoring_enabled=True)
    resources = [
        {
            "kind": "Deployment",
            "namespace": "opsforge",
            "name": "app",
            "health_status": "Degraded",
            "sync_status": "Synced",
        }
    ]
    status = AsyncMock(
        return_value={
            "registered": True,
            "mode": "kubernetes_crd",
            "health_status": "Degraded",
            "resources": resources,
        }
    )
    monkeypatch.setattr(argocd_service, "status", status)
    prometheus = Mock(
        side_effect=AssertionError(
            "Cluster Prometheus metrics must not be used for project data"
        )
    )
    monkeypatch.setattr(monitoring_service, "_prometheus_get", prometheus)

    data = asyncio.run(monitoring_service.project_overview(project))
    assert data["mode"] == "kubernetes_crd"
    assert data["resources"] == resources
    assert data["application"]["health_status"] == "Degraded"
    assert data["metrics_mode"] == "unavailable"
    prometheus.assert_not_called()

    status.return_value = {"registered": False}
    data = asyncio.run(monitoring_service.project_overview(project))
    assert data["mode"] == "not_connected"
    assert data["application"] is None
    assert data["resources"] == []

    status.reset_mock()
    project.monitoring_enabled = False
    assert (
        asyncio.run(monitoring_service.project_overview(project))["mode"] == "disabled"
    )
    status.assert_not_called()


def test_application_snapshot_excludes_other_namespaces_and_cluster_resources():
    app = argocd_service._application_from_crd(
        {
            "metadata": {"name": "app", "labels": {"opsforge.io/project-id": "42"}},
            "spec": {"destination": {"namespace": "project-a"}},
            "status": {
                "resources": [
                    {
                        "kind": "Deployment",
                        "name": "app",
                        "namespace": "project-a",
                        "health": {"status": "Healthy"},
                        "status": "Synced",
                    },
                    {"kind": "Deployment", "name": "other", "namespace": "project-b"},
                    {"kind": "Namespace", "name": "project-a"},
                ]
            },
        }
    )
    assert app["project_id"] == "42"
    assert app["resources"] == [
        {
            "kind": "Deployment",
            "name": "app",
            "namespace": "project-a",
            "health_status": "Healthy",
            "sync_status": "Synced",
        }
    ]
