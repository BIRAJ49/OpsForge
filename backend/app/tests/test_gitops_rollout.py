import yaml

from app.models.project import Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services import github_service as github
from app.services.generate_from_analysis_service import (
    app_slug,
    build_analysis_files,
    image_repositories,
)

REPO = "https://github.com/organization/shop"


def _files(name: str = "shop") -> dict[str, str]:
    project = Project(name=name, environment=Environment.dev, github_repo_url=REPO)
    analysis = ProjectAnalysis(
        detected_stack=["FastAPI"],
        backend_path=".",
        security_warnings=[],
        analysis_json={"project_profile": {"backend": {"enabled": True, "root": "."}}},
    )
    return {
        spec["file_path"]: spec["content"]
        for spec in build_analysis_files(project, analysis, {}, "Organization")
    }


def test_project_names_become_dns_labels():
    assert app_slug("My Shop_API!") == "my-shop-api"
    assert app_slug("---") == "app"
    assert len(app_slug("x" * 90)) == 40
    files = _files("My Shop")
    deployment = yaml.safe_load(files["k8s/backend-deployment.yaml"])
    assert deployment["metadata"]["name"] == "my-shop-backend"
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    assert container["image"] == "ghcr.io/organization/my-shop-backend:latest"


def test_workflow_commits_the_built_image_tag_for_argo_cd():
    workflow = yaml.safe_load(_files()[".github/workflows/ci-cd.yml"])
    deploy = workflow["jobs"]["deploy"]
    assert deploy["needs"] == "build"
    assert deploy["permissions"] == {"contents": "write"}
    assert "github.event.repository.default_branch" in deploy["if"]
    assert "github.event_name == 'push'" in deploy["if"]
    assert (
        deploy["env"]["DEPLOY_BRANCH"]
        == "${{ github.event.repository.default_branch }}"
    )
    assert deploy["steps"][0]["with"]["ref"] == "${{ env.DEPLOY_BRANCH }}"
    assert workflow["name"] == "shop delivery"
    assert workflow["jobs"]["build"]["if"] == (
        "github.event_name == 'pull_request' || github.ref == format('refs/heads/{0}', github.event.repository.default_branch)"
    )
    assert workflow[True] == {
        "push": {"branches": ["**"]},
        "pull_request": None,
        "workflow_dispatch": None,
    }
    assert "refs/heads/main" not in str(workflow)
    script = "\n".join(step.get("run", "") for step in deploy["steps"])
    assert "ghcr\\.io/organization/shop-(backend|frontend)" in script
    assert "k8s/*.yaml helm/values.yaml" in script
    assert "[skip ci]" in script
    assert 'git push origin "HEAD:refs/heads/$DEPLOY_BRANCH"' in script
    assert 'git pull --rebase origin "$DEPLOY_BRANCH"' in script
    # The rest of the workflow stays read-only.
    assert workflow["permissions"] == {"contents": "read"}


def test_image_repositories_match_the_generated_manifests():
    project = Project(name="My Shop", environment=Environment.dev)
    assert image_repositories(project, "Organization") == [
        "ghcr.io/organization/my-shop-backend",
        "ghcr.io/organization/my-shop-frontend",
    ]


def test_image_tag_pattern_accepts_commit_shas_and_versions():
    for tag in ("3f9c2a1", "v1.2.3", "release_2026.12", "a" * 128):
        assert github.IMAGE_TAG_PATTERN.fullmatch(tag)
    assert not github.IMAGE_TAG_PATTERN.fullmatch("a" * 129)
