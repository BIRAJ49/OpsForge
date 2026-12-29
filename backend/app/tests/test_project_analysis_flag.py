"""Lists tell which projects have an analysis, so links lead to a page that exists."""

from app.core.database import SessionLocal
from app.models.project_analysis import ProjectAnalysis
from app.tests.test_project_operations import _create_project, _token


def _analyze(project: dict, times: int = 1) -> None:
    with SessionLocal() as db:
        db.add_all(
            ProjectAnalysis(
                project_id=project["id"],
                owner_id=project["owner_id"],
                detected_project_type="backend",
            )
            for _ in range(times)
        )
        db.commit()


def test_lists_mark_the_projects_with_an_analysis(client):
    token = _token(client, "owner@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    _create_project(client, token, "generated")
    _analyze(_create_project(client, token, "imported"), times=2)

    projects = client.get("/api/projects", headers=headers).json()["data"]
    dashboard = client.get("/api/users/dashboard", headers=headers).json()["data"]

    expected = {"generated": False, "imported": True}
    for rows in (projects, dashboard["recent_projects"]):
        assert {row["name"]: row["has_analysis"] for row in rows} == expected


def test_lists_of_a_new_account_stay_empty(client):
    headers = {"Authorization": f"Bearer {_token(client, 'new@example.com')}"}
    assert client.get("/api/projects", headers=headers).json()["data"] == []
    dashboard = client.get("/api/users/dashboard", headers=headers).json()["data"]
    assert dashboard["recent_projects"] == []
