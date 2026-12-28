"""Create a branch-protected scaling proposal, never a live replica drift."""

import base64
import re
from types import SimpleNamespace
from uuid import uuid4

import httpx
import yaml
from fastapi import HTTPException

from app.core.config import settings
from app.services import argocd_service as argo, gitops_lifecycle_service as git
from app.services.github_service import _commit_generated_files
from app.services.namespace_service import is_isolated_project, verify_project_namespace


async def scale_context(project, params):
    if not is_isolated_project(project) or not project.github_repo_url:
        raise HTTPException(409, "An isolated GitOps application is required")
    app = await argo.status(project)
    if (
        not app.get("registered")
        or not app.get("single_source")
        or app.get("operation_active")
        or app.get("path") != "k8s"
        or app.get("target_revision") != settings.GITHUB_DEFAULT_BRANCH
        or not argo.SHA_PATTERN.fullmatch(app.get("current_revision") or "")
    ):
        raise HTTPException(
            409, "Scaling requires a stable plain Kubernetes GitOps source"
        )
    verify_project_namespace(project)
    git._require_unshared_repository(project.github_repo_url, app["app_name"])
    workload = params.get("workload")
    if not any(
        item.get("kind") == "Deployment"
        and item.get("name") == workload
        and item.get("namespace") == project.namespace
        for item in app.get("resources", [])
    ):
        raise HTTPException(409, "Select a tracked project Deployment")
    return app


def scaled_manifest(content, project, workload, replicas):
    try:
        doc = yaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise HTTPException(
            409, "Scaling requires one plain Deployment manifest"
        ) from exc
    if not isinstance(doc, dict) or doc.get("kind") != "Deployment":
        raise HTTPException(409, "Scaling requires one plain Deployment manifest")
    metadata = doc.get("metadata") or {}
    spec = doc.get("spec")
    if (
        not isinstance(metadata, dict)
        or metadata.get("name") != workload
        or metadata.get("namespace", project.namespace) != project.namespace
        or not isinstance(spec, dict)
        or spec.get("replicas") == replicas
    ):
        raise HTTPException(
            409, "Manifest target differs or replica count is unchanged"
        )
    spec["replicas"] = replicas
    return yaml.safe_dump(doc, sort_keys=False)


async def propose_scale(project, params, token):
    replicas = params.get("replicas")
    path = params.get("manifest_path")
    if type(replicas) is not int or not 1 <= replicas <= 50:
        raise HTTPException(400, "Replica count must be 1–50")
    if not isinstance(path, str) or not re.fullmatch(r"[\w-]+\.ya?ml", path):
        raise HTTPException(400, "Select a single manifest filename in k8s/")
    app = await scale_context(project, params)
    owner, repo, base, headers = git._repository(project.github_repo_url, token)
    branch = app["target_revision"]
    async with httpx.AsyncClient(timeout=20) as client:
        head = await git._head(client, base, headers, branch)
        if head != params.get("expected_head") or head != app["current_revision"]:
            raise HTTPException(409, "Git state changed; request a new action")
        root = await git._root(client, base, headers, head)
        _, files = await git._scope(client, base, headers, root, "k8s")
        if path not in files or files[path][1] != "100644":
            raise HTTPException(409, "Manifest is not a tracked regular file")
        blob = await git._json(
            client, "GET", f"{base}/git/blobs/{files[path][0]}", headers
        )
        if blob.get("size", 0) > 100_000 or blob.get("encoding") != "base64":
            raise HTTPException(409, "Manifest exceeds supported review size")
        try:
            encoded = blob["content"]
            if len(encoded) > 150_000:
                raise ValueError("Oversized manifest")
            content = base64.b64decode(encoded).decode("utf-8")
        except (KeyError, ValueError, UnicodeError) as exc:
            raise HTTPException(502, "Manifest could not be decoded") from exc
        updated = scaled_manifest(content, project, params["workload"], replicas)
        commit = await _commit_generated_files(
            client,
            base,
            headers,
            head,
            [SimpleNamespace(file_path=f"k8s/{path}", content=updated)],
            message=f"OpsForge: propose {replicas} replicas",
        )
        if await git._head(client, base, headers, branch) != head:
            raise HTTPException(409, "Git state changed; request a new action")
        proposal = f"opsforge/scale-{project.id}-{uuid4().hex[:12]}"
        await git._json(
            client,
            "POST",
            f"{base}/git/refs",
            headers,
            json={
                "ref": f"refs/heads/{proposal}",
                "sha": git._sha(commit),
            },
        )
        pr = await git._json(
            client,
            "POST",
            f"{base}/pulls",
            headers,
            json={
                "title": f"OpsForge: propose {replicas} replicas",
                "head": proposal,
                "base": branch,
                "body": "Review capacity, quotas, autoscaling and the manifest diff before merging.",
            },
        )
        number = pr.get("number")
        if type(number) is not int or number < 1:
            raise HTTPException(502, "Pull request creation not confirmed")
    return {
        "status": "pull_request_created",
        "pull_request_url": f"https://github.com/{owner}/{repo}/pull/{number}",
    }
