import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import HTTPException

from app.services import gitops_lifecycle_service as git
from app.services import gitops_proposal_service as service
from app.services.manifest_edit_service import UNSUPPORTED
from app.tests.github_repository import NAME, OWNER, URL, GitHubRepository

IMAGES = [f"ghcr.io/{OWNER}/{NAME}-backend", f"ghcr.io/{OWNER}/{NAME}-frontend"]


def deployment(role, tag="v1"):
    return (
        f"apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: shop-{role}\n"
        f"spec:\n  replicas: 2\n  template:\n    spec:\n      containers:\n"
        f"        - name: {role}  # keep\n          image: ghcr.io/example/shop-{role}:{tag}\n"
    )


FILES = {
    "README.md": "# Shop\n",
    "k8s/namespace.yaml": "kind: Namespace\n",
    "k8s/backend-deployment.yaml": deployment("backend"),
    "k8s/frontend-deployment.yaml": deployment("frontend"),
}
CHART = {
    "helm/Chart.yaml": "name: shop\n",
    "helm/values.yaml": "backend:\n  image: ghcr.io/example/shop-backend:v1\n",
}


@pytest.fixture
def project():
    return SimpleNamespace(id=7, namespace="tenant", github_repo_url=URL)


@pytest.fixture
def connect(monkeypatch):
    client = httpx.AsyncClient

    def start(files, path="k8s"):
        repository = GitHubRepository(files)
        monkeypatch.setattr(
            git,
            "proposal_context",
            AsyncMock(return_value={"target_revision": "main", "path": path}),
        )
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            lambda **options: client(
                transport=httpx.MockTransport(repository), **options
            ),
        )
        return repository

    return start


def scale(project, **options):
    values = {"workload": "shop-backend", "replicas": 5, **options}
    return service.propose_scale(project, "token", **values)


def retag(project, tag="v2"):
    return service.propose_image(project, "token", repositories=IMAGES, image_tag=tag)


@pytest.mark.asyncio
async def test_scale_changes_one_line_on_a_review_branch(connect, project):
    repository = connect(FILES)
    head = repository.branches["main"]
    result = await scale(project, expected_head=head)
    assert result["status"] == "pull_request_created"
    assert result["pull_request_url"] == f"{URL}/pull/1"
    assert result["summary"] == "scale shop-backend to 5"
    assert repository.branches["main"] == head
    pull = repository.pulls[1]
    assert pull["title"] == "OpsForge: scale shop-backend to 5"
    assert pull["base"] == "main"
    assert pull["head"].startswith("opsforge/scale-7-")
    path = "k8s/backend-deployment.yaml"
    expected = FILES[path].replace("replicas: 2", "replicas: 5")
    assert repository.files(pull["head"]) == {**FILES, path: expected}


@pytest.mark.asyncio
async def test_image_tag_changes_every_generated_image(connect, project):
    repository = connect(FILES)
    result = await retag(project)
    assert result["summary"] == "deploy image tag v2"
    assert repository.files(repository.pulls[1]["head"]) == {
        **FILES,
        "k8s/backend-deployment.yaml": deployment("backend", "v2"),
        "k8s/frontend-deployment.yaml": deployment("frontend", "v2"),
    }


@pytest.mark.asyncio
async def test_image_tag_leaves_other_images_alone(connect, project):
    others = (
        "image: postgres:16-alpine\nimage: ghcr.io/example/shop-backend-tools:1.0\n"
    )
    repository = connect({**FILES, "k8s/other.yaml": others})
    await retag(project)
    assert repository.files(repository.pulls[1]["head"])["k8s/other.yaml"] == others


@pytest.mark.asyncio
async def test_image_tag_changes_helm_values(connect, project):
    repository = connect(CHART, path="helm")
    await retag(project)
    values = repository.files(repository.pulls[1]["head"])["helm/values.yaml"]
    assert values == CHART["helm/values.yaml"].replace("v1", "v2")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("files", "path", "change", "status", "message"),
    [
        (FILES, "k8s", {"replicas": 2}, 409, service.GIT_UNCHANGED),
        (FILES, "k8s", {"expected_head": "f" * 40}, 409, service.GIT_CHANGED),
        (CHART, "helm", {}, 409, UNSUPPORTED),
        ({**FILES, "k8s/kustomization.yaml": "{}"}, "k8s", {}, 409, UNSUPPORTED),
        ({**FILES, "k8s/big.yaml": "#" * 100_001}, "k8s", {}, 409, UNSUPPORTED),
        (FILES, "k8s", {"replicas": 0}, 400, "Replica count must be 1–50"),
        (FILES, "k8s", {"replicas": True}, 400, "Replica count must be 1–50"),
        (FILES, "k8s", {"workload": None}, 400, "Select a Deployment to scale"),
    ],
)
async def test_scale_refusals_open_no_pull_request(
    connect, project, files, path, change, status, message
):
    repository = connect(files, path)
    with pytest.raises(HTTPException) as failure:
        await scale(project, **change)
    assert (failure.value.status_code, failure.value.detail) == (status, message)
    assert not repository.pulls


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("files", "tag", "status", "message"),
    [
        (FILES, "v1", 409, service.GIT_UNCHANGED),
        (FILES, "not a tag", 400, "Image tag is invalid"),
        (
            {"k8s/other.yaml": "kind: Service\n"},
            "v2",
            404,
            "No deployable manifests found",
        ),
    ],
)
async def test_image_refusals_open_no_pull_request(
    connect, project, files, tag, status, message
):
    repository = connect(files)
    with pytest.raises(HTTPException) as failure:
        await retag(project, tag)
    assert (failure.value.status_code, failure.value.detail) == (status, message)
    assert not repository.pulls


@pytest.mark.asyncio
async def test_commit_during_the_request_stops_the_proposal(connect, project):
    repository = connect(FILES)
    repository.on_commit = lambda: repository.push({"README.md": "# New\n"})
    with pytest.raises(HTTPException) as failure:
        await scale(project)
    assert failure.value.detail == service.GIT_CHANGED
    assert not repository.pulls


def test_unexpected_blob_encoding_is_refused():
    with pytest.raises(HTTPException) as failure:
        service._decode({"encoding": "utf-8", "size": 1, "content": "x"})
    assert failure.value.detail == UNSUPPORTED


@pytest.mark.asyncio
async def test_context_requires_a_settled_unshared_application(monkeypatch, project):
    application = {
        "registered": True,
        "single_source": True,
        "target_revision": "main",
        "path": "k8s",
        "app_name": "shop",
    }
    status = AsyncMock(return_value=application)
    scope = MagicMock()
    monkeypatch.setattr(git.argo, "status", status)
    monkeypatch.setattr(git.argo, "_custom_api", MagicMock())
    monkeypatch.setattr(git.argo, "_ensure_isolated_app_project", scope)
    monkeypatch.setattr(git, "verify_project_namespace", MagicMock())
    monkeypatch.setattr(git, "_require_unshared_repository", MagicMock())
    with pytest.raises(HTTPException) as legacy:
        await git.proposal_context(SimpleNamespace(namespace="shared"))
    assert legacy.value.status_code == 409
    status.assert_not_awaited()
    monkeypatch.setattr(git, "is_isolated_project", lambda _: True)
    assert await git.proposal_context(project) == application
    scope.assert_called_once()
    for change in (
        {"registered": False},
        {"single_source": False},
        {"operation_active": True},
        {"target_revision": "release"},
        {"path": "deploy"},
    ):
        status.return_value = {**application, **change}
        with pytest.raises(HTTPException) as failure:
            await git.proposal_context(project)
        assert failure.value.status_code == 409
    status.return_value = application
    monkeypatch.setattr(git.argo, "_custom_api", lambda: None)
    with pytest.raises(HTTPException) as offline:
        await git.proposal_context(project)
    assert offline.value.status_code == 503


@pytest.mark.asyncio
async def test_unconfirmed_pull_request_is_not_reported_as_created():
    def answer(request):
        body = {} if request.url.path.endswith("/pulls") else {"ref": "created"}
        assert json.loads(request.content)
        return httpx.Response(201, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        with pytest.raises(HTTPException) as failure:
            await git.open_pull_request(
                client,
                "https://api.github.com/repos/example/shop",
                {},
                repository=URL,
                branch="main",
                name="opsforge/scale",
                commit="a" * 40,
                summary="scale",
                body="",
            )
    assert failure.value.status_code == 502
