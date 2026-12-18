import logging
from urllib.parse import quote

import httpx
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.generated_file import GeneratedFile
from app.models.project import Project
from app.models.project_analysis import UploadedProject, UploadType
from app.services.github_repo_analyzer_service import (
    github_repo_parts,
    validate_github_branch,
)


def repo_name(project: Project) -> str:
    return settings.GITHUB_PROJECT_REPO_FORMAT.replace("{project-name}", project.name)


def repo_owner(github_username: str | None = None) -> str:
    return github_username or settings.GITHUB_USERNAME


def image_name(project: Project, tag: str = "latest") -> str:
    return settings.GHCR_IMAGE_FORMAT.replace("{project-name}", project.name).replace(
        "{tag}", tag
    )


def github_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _upstream_failure(operation: str, status: int) -> HTTPException:
    logging.getLogger(__name__).warning(
        "GitHub operation failed operation=%s upstream_status=%d", operation, status
    )
    return HTTPException(502, "GitHub operation failed")


async def _check_created_repo(
    client: httpx.AsyncClient,
    response: httpx.Response,
    token: str,
    owner: str,
    name: str,
) -> None:
    if response.status_code in (200, 201):
        return
    # GitHub also uses 422 for invalid repository names and other validation failures.
    if response.status_code == 422:
        existing = await client.get(
            f"https://api.github.com/repos/{owner}/{name}",
            headers=github_headers(token),
        )
        if existing.status_code == 200:
            return
    raise _upstream_failure("create repository", response.status_code)


async def create_repo(
    db: Session, project: Project, token: str | None, github_username: str | None = None
) -> dict:
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    if project.github_repo_url:
        _, name = github_repo_parts(project.github_repo_url)
        return {"status": "configured", "repo": name, "url": project.github_repo_url}
    name = repo_name(project)
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            "https://api.github.com/user/repos",
            headers=github_headers(token),
            json={"name": name, "private": False, "auto_init": True},
        )
        owner = repo_owner(github_username)
        await _check_created_repo(client, resp, token, owner, name)
    project.github_repo_url = f"https://github.com/{owner}/{name}"
    return {"status": "configured", "repo": name, "url": project.github_repo_url}


def project_repository(db: Session, project: Project) -> tuple[str | None, str | None]:
    # Older pushes could replace the project's URL. The import still identifies the source.
    source = db.scalar(
        select(UploadedProject)
        .where(
            UploadedProject.project_id == project.id,
            UploadedProject.upload_type == UploadType.github,
            UploadedProject.github_repo_url.is_not(None),
        )
        .order_by(UploadedProject.id.desc())
        .limit(1)
    )
    if source:
        return source.github_repo_url, source.branch_name
    return project.github_repo_url, None


async def push_files(
    repo_url: str,
    files: list[GeneratedFile],
    token: str | None,
    branch_name: str | None = None,
) -> dict:
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    owner, repo = github_repo_parts(repo_url)
    base_url = f"https://api.github.com/repos/{owner}/{repo}"
    branch = validate_github_branch(branch_name)
    async with httpx.AsyncClient(timeout=30) as client:
        if not branch:
            repository = await client.get(base_url, headers=github_headers(token))
            if repository.status_code != 200:
                raise _upstream_failure("read repository", repository.status_code)
            branch = validate_github_branch(repository.json().get("default_branch"))
            if not branch:
                raise HTTPException(409, "GitHub repository has no default branch")
        branch_path = quote(branch, safe="/")
        read_ref_url = f"{base_url}/git/ref/heads/{branch_path}"
        update_ref_url = f"{base_url}/git/refs/heads/{branch_path}"
        for _ in range(3):
            ref_resp = await client.get(read_ref_url, headers=github_headers(token))
            if ref_resp.status_code != 200:
                raise _upstream_failure("ref", ref_resp.status_code)

            base_commit_sha = ref_resp.json()["object"]["sha"]
            commit_resp = await client.get(
                f"{base_url}/git/commits/{base_commit_sha}",
                headers=github_headers(token),
            )
            if commit_resp.status_code != 200:
                raise _upstream_failure("commit", commit_resp.status_code)

            base_tree_sha = commit_resp.json()["tree"]["sha"]
            tree_items = []
            for file in files:
                blob_resp = await client.post(
                    f"{base_url}/git/blobs",
                    headers=github_headers(token),
                    json={"content": file.content, "encoding": "utf-8"},
                )
                if blob_resp.status_code not in (200, 201):
                    raise _upstream_failure("blob", blob_resp.status_code)
                tree_items.append(
                    {
                        "path": file.file_path,
                        "mode": "100644",
                        "type": "blob",
                        "sha": blob_resp.json()["sha"],
                    }
                )

            tree_resp = await client.post(
                f"{base_url}/git/trees",
                headers=github_headers(token),
                json={"base_tree": base_tree_sha, "tree": tree_items},
            )
            if tree_resp.status_code not in (200, 201):
                raise _upstream_failure("tree", tree_resp.status_code)

            new_commit_resp = await client.post(
                f"{base_url}/git/commits",
                headers=github_headers(token),
                json={
                    "message": "OpsForge: add generated DevOps files",
                    "tree": tree_resp.json()["sha"],
                    "parents": [base_commit_sha],
                },
            )
            if new_commit_resp.status_code not in (200, 201):
                raise _upstream_failure("new_commit", new_commit_resp.status_code)

            update_resp = await client.patch(
                update_ref_url,
                headers=github_headers(token),
                json={"sha": new_commit_resp.json()["sha"], "force": False},
            )
            if update_resp.status_code == 200:
                return {
                    "status": "configured",
                    "repo": repo,
                    "repo_url": f"https://github.com/{owner}/{repo}",
                    "branch": branch,
                    "files_pushed": len(files),
                    "files_total": len(files),
                }
            if update_resp.status_code == 403:
                break
            if update_resp.status_code not in (409, 422):
                raise _upstream_failure("update branch", update_resp.status_code)

    raise HTTPException(409, "GitHub branch update rejected")


async def create_gitops_repo(
    token: str | None, github_username: str | None = None
) -> dict:
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            "https://api.github.com/user/repos",
            headers=github_headers(token),
            json={
                "name": settings.GITHUB_GITOPS_REPO,
                "private": False,
                "auto_init": True,
            },
        )
        owner = repo_owner(github_username)
        await _check_created_repo(
            client, resp, token, owner, settings.GITHUB_GITOPS_REPO
        )
    return {
        "status": "configured",
        "repo": settings.GITHUB_GITOPS_REPO,
        "url": f"https://github.com/{owner}/{settings.GITHUB_GITOPS_REPO}",
    }


async def update_gitops_image(
    project: Project, image_tag: str, token: str | None = None
) -> dict:
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    return {
        "status": "pending",
        "message": "GitOps image update endpoint prepared; commit adapter can be enabled with repo layout details",
        "image": image_name(project, image_tag),
    }
