import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.api.routes import projects
from app.core.database import SessionLocal
from app.main import app
from app.models.generated_file import GeneratedFile
from app.schemas.project import Depth, Template

PROJECTS = "/api/projects"
WORKFLOW = ".github/workflows/ci-cd.yml"
DEPTHS = Depth.__args__
TEMPLATES = Template.__args__


@pytest.fixture
def headers(admin_token):
    return {"Authorization": f"Bearer {admin_token}"}


def _create(client, headers, **fields):
    payload = {
        "name": "shop",
        "app_type": "fullstack",
        "deployment_type": "gitops",
        "environment": "dev",
        **fields,
    }
    return client.post(PROJECTS, headers=headers, json=payload)


def _result(client, headers, project_id):
    answer = client.get(f"{PROJECTS}/{project_id}/result", headers=headers)
    return answer.json()["data"]


def _created_result(client, headers, **fields):
    created = _create(client, headers, **fields)
    assert created.status_code == 201
    return _result(client, headers, created.json()["data"]["id"])


def _visitor_files(client, **choice):
    answer = client.post("/api/guest/generate", json={"name": "shop", **choice})
    return sorted(answer.json()["data"]["files"])


@pytest.mark.parametrize("depth", DEPTHS)
@pytest.mark.parametrize("template", TEMPLATES)
def test_accounts_get_the_files_that_visitors_get(client, headers, template, depth):
    choice = {"template": template, "depth": depth}
    result = _created_result(
        client,
        headers,
        # What the page sends for a template without a text of its own.
        description=f"Generated from the {template} template.",
        stack="Terraform + AWS + K3s",
        **choice,
    )
    assert sorted(result["files"]) == _visitor_files(client, **choice)
    assert result["difficulty"] == depth
    assert result["project"]["difficulty"] == depth


@pytest.mark.parametrize(
    "description",
    [
        "A Django shop in Docker",
        "Flask on Kubernetes with GitHub Actions",
        "A Next.js page on AWS",
        # The page guesses FastAPI from the letters "api" in this one.
        "A landing page for rapid prototypes",
    ],
)
def test_a_description_decides_the_same_for_accounts(client, headers, description):
    choice = {"description": description, "depth": "Advanced"}
    result = _created_result(client, headers, stack="FastAPI + Docker", **choice)
    assert sorted(result["files"]) == _visitor_files(client, **choice)


def test_the_choice_holds_when_the_files_are_made_again(client, headers):
    created = _create(client, headers, template="Docker", depth="Beginner")
    project_id = created.json()["data"]["id"]
    first = sorted(_result(client, headers, project_id)["files"])
    assert "k8s/backend-deployment.yaml" not in first

    again = client.post(f"{PROJECTS}/{project_id}/generate", headers=headers)
    assert sorted(file["file_path"] for file in again.json()["data"]) == first

    with SessionLocal() as db:
        db.execute(delete(GeneratedFile))
        db.commit()
    assert sorted(_result(client, headers, project_id)["files"]) == first


def test_other_files_can_still_be_picked_by_name(client, headers):
    created = _create(client, headers, template="Docker", depth="Beginner")
    base = f"{PROJECTS}/{created.json()['data']['id']}"
    options = client.get(f"{base}/generate/options", headers=headers).json()["data"]
    paths = {option["file_path"] for option in options}
    assert {WORKFLOW, "helm/Chart.yaml", "terraform/main.tf"} <= paths

    picked = client.post(
        f"{base}/generate", headers=headers, json={"selected_file_paths": [WORKFLOW]}
    )
    assert [file["file_path"] for file in picked.json()["data"]] == [WORKFLOW]


def test_pages_that_send_no_choice_still_get_every_file(client, headers):
    created = _create(client, headers, description="A Django shop")
    project_id = created.json()["data"]["id"]
    files = client.get(f"{PROJECTS}/{project_id}/generated-files", headers=headers)
    assert files.json()["data"] == []

    made = client.post(f"{PROJECTS}/{project_id}/generate", headers=headers)
    folders = {file["file_path"].split("/")[0] for file in made.json()["data"]}
    assert {"k8s", "helm", "argocd", "terraform", "security"} <= folders
    assert _result(client, headers, project_id)["difficulty"] is None


def test_a_template_without_a_depth_has_the_usual_one(client, headers):
    result = _created_result(client, headers, template="Kubernetes")
    assert result["difficulty"] == "Intermediate"
    assert "docs/deployment-plan.md" in result["files"]
    assert "helm/Chart.yaml" not in result["files"]


@pytest.mark.parametrize("choice", [{"template": "Rocket"}, {"depth": "Deepest"}])
def test_an_unknown_choice_is_refused(client, headers, choice):
    assert _create(client, headers, **choice).status_code == 422
    assert client.get(PROJECTS, headers=headers).json()["data"] == []


def test_the_result_names_only_what_is_in_the_files(client, headers):
    docker = _created_result(client, headers, template="Docker", depth="Beginner")
    assert not {"Kubernetes", "Helm", "GitHub Actions"} & set(docker["tools"])
    assert {"Docker", "Docker Compose"} <= set(docker["tools"])
    assert not any("Kubernetes" in step for step in docker["steps"])

    delivery = _created_result(client, headers, template="CI/CD", depth="Advanced")
    named = {"Docker", "Kubernetes", "Helm", "Argo CD", "GitHub Actions", "Trivy"}
    assert named <= set(delivery["tools"])
    assert "CI/CD" in delivery["steps"][-2]
    assert "Kubernetes" in delivery["steps"][-1]
    assert "Self-Healing Rules" not in delivery["tools"]

    healing = _created_result(
        client,
        headers,
        template="Self-Healing DevOps",
        auto_healing_enabled=True,
    )
    assert healing["tools"][-2:] == ["Monitoring", "Self-Healing Rules"]


def test_nothing_is_saved_when_the_files_cannot_be_made(client, headers, monkeypatch):
    make_files = projects.generate_files

    def fail(*_args):
        raise RuntimeError("private diagnostic")

    monkeypatch.setattr(projects, "generate_files", fail)
    with TestClient(app, raise_server_exceptions=False) as failing:
        answer = _create(failing, headers, depth="Beginner")
    assert answer.status_code == 500
    assert answer.json()["error_code"] == "INTERNAL_SERVER_ERROR"
    assert client.get(PROJECTS, headers=headers).json()["data"] == []

    monkeypatch.setattr(projects, "generate_files", make_files)
    assert _create(client, headers, depth="Beginner").status_code == 201
    assert len(client.get(PROJECTS, headers=headers).json()["data"]) == 1


def test_the_dashboard_and_the_audit_log_know_the_choice(client, headers):
    _create(client, headers, template="Docker", depth="Advanced")
    dashboard = client.get("/api/users/dashboard", headers=headers).json()["data"]
    assert dashboard["recent_projects"][0]["difficulty"] == "Advanced"
    logs = client.get("/api/admin/audit-logs", headers=headers).json()["data"]
    assert {"Project creation", "File generation"} <= {log["action"] for log in logs}
