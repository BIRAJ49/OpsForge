"""Propose image and scale changes as pull requests; never change the tracked branch."""

import base64
from collections.abc import Callable
from types import SimpleNamespace
from uuid import uuid4

import httpx
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.services import gitops_lifecycle_service as git
from app.services.github_service import (
    GITOPS_MANIFEST_PATH,
    GITOPS_MANIFESTS_NOT_FOUND,
    IMAGE_TAG_INVALID,
    IMAGE_TAG_PATTERN,
    _commit_generated_files,
    image_reference,
)
from app.services.manifest_edit_service import UNSUPPORTED, scale_workload

GIT_CHANGED = "Git state changed; request a new action"
GIT_UNCHANGED = "Git already declares this state"
MAX_REPLICAS = 50
MAX_MANIFESTS = 64
MAX_MANIFEST_BYTES = 100_000
KUSTOMIZATIONS = {"kustomization.yaml", "kustomization.yml", "Kustomization"}

Manifests = dict[str, str]


def _decode(blob: dict) -> str:
    try:
        if blob["encoding"] != "base64" or blob["size"] > MAX_MANIFEST_BYTES:
            raise ValueError("Unsupported manifest blob")
        return base64.b64decode(blob["content"]).decode("utf-8")
    except (KeyError, TypeError, ValueError) as exc:
        raise HTTPException(409, UNSUPPORTED) from exc


async def _manifests(client, base, headers, root, path) -> Manifests:
    """Load the files that Argo CD renders directly from the tracked directory."""
    _, entries = await git._scope(client, base, headers, root, path)
    names = sorted(
        name
        for name in entries
        if GITOPS_MANIFEST_PATH.fullmatch(f"{path}/{name}") and name != "namespace.yaml"
    )
    if KUSTOMIZATIONS & entries.keys() or not 0 < len(names) <= MAX_MANIFESTS:
        raise HTTPException(409, UNSUPPORTED)
    files = {}
    for name in names:
        blob = await git._json(
            client, "GET", f"{base}/git/blobs/{entries[name][0]}", headers
        )
        files[f"{path}/{name}"] = _decode(blob)
    return files


async def _propose(
    project,
    token,
    kind: str,
    edit: Callable[[Manifests, str], Manifests],
    *,
    summary: str,
    body: str,
    expected_head: str | None = None,
) -> dict:
    app = await git.proposal_context(project)
    owner, repo, base, headers = git._repository(project.github_repo_url, token)
    branch, path = app["target_revision"], app["path"]
    async with httpx.AsyncClient(timeout=20) as client:
        head = await git._head(client, base, headers, branch)
        if expected_head not in (None, head):
            raise HTTPException(409, GIT_CHANGED)
        root = await git._root(client, base, headers, head)
        files = await _manifests(client, base, headers, root, path)
        changed = await run_in_threadpool(edit, files, path)
        if not changed:
            raise HTTPException(409, GIT_UNCHANGED)
        commit = await _commit_generated_files(
            client,
            base,
            headers,
            head,
            [
                SimpleNamespace(file_path=name, content=content)
                for name, content in changed.items()
            ],
            message=f"OpsForge: {summary}",
        )
        if await git._head(client, base, headers, branch) != head:
            raise HTTPException(409, GIT_CHANGED)
        return await git.open_pull_request(
            client,
            base,
            headers,
            repository=f"https://github.com/{owner}/{repo}",
            branch=branch,
            name=f"opsforge/{kind}-{project.id}-{uuid4().hex[:12]}",
            commit=commit,
            summary=summary,
            body=body,
        )


async def propose_scale(
    project,
    token,
    *,
    workload: str,
    replicas: int,
    expected_head: str | None = None,
) -> dict:
    if type(replicas) is not int or not 1 <= replicas <= MAX_REPLICAS:
        raise HTTPException(400, "Replica count must be 1–50")
    if not isinstance(workload, str) or not workload:
        raise HTTPException(400, "Select a Deployment to scale")

    def edit(files: Manifests, path: str) -> Manifests:
        if path != "k8s":
            raise HTTPException(409, UNSUPPORTED)
        return scale_workload(files, project.namespace, workload, replicas)

    return await _propose(
        project,
        token,
        "scale",
        edit,
        summary=f"scale {workload} to {replicas}",
        body="Review capacity, quotas, the autoscaler and the manifest diff before merging. Argo CD deploys this change after the merge.",
        expected_head=expected_head,
    )


async def propose_image(
    project, token, *, repositories: list[str], image_tag: str
) -> dict:
    if not IMAGE_TAG_PATTERN.fullmatch(image_tag or ""):
        raise HTTPException(400, IMAGE_TAG_INVALID)
    image = image_reference(repositories)

    def edit(files: Manifests, _: str) -> Manifests:
        if not any(image.search(content) for content in files.values()):
            raise HTTPException(404, GITOPS_MANIFESTS_NOT_FOUND)
        updated = {
            path: image.sub(rf"\g<1>:{image_tag}", content)
            for path, content in files.items()
        }
        return {
            path: content for path, content in updated.items() if content != files[path]
        }

    return await _propose(
        project,
        token,
        "image",
        edit,
        summary=f"deploy image tag {image_tag}",
        body=f"Check that every image below exists with the tag {image_tag} before merging. Argo CD deploys this change after the merge.",
    )
