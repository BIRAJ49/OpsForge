import logging

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.generated_file import GeneratedFile
from app.models.project import Project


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


async def push_files(
    db: Session,
    project: Project,
    files: list[GeneratedFile],
    token: str | None,
    github_username: str | None = None,
) -> dict:
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    repo = repo_name(project)
    owner = repo_owner(github_username)
    async with httpx.AsyncClient(timeout=30) as client:
        read_ref_url = f"https://api.github.com/repos/{owner}/{repo}/git/ref/heads/{settings.GITHUB_DEFAULT_BRANCH}"
        update_ref_url = f"https://api.github.com/repos/{owner}/{repo}/git/refs/heads/{settings.GITHUB_DEFAULT_BRANCH}"
        last_commit_sha = ""
        for attempt in range(3):
            ref_resp = await client.get(read_ref_url, headers=github_headers(token))
            if ref_resp.status_code != 200:
                raise _upstream_failure("ref", ref_resp.status_code)

            base_commit_sha = ref_resp.json()["object"]["sha"]
            commit_resp = await client.get(
                f"https://api.github.com/repos/{owner}/{repo}/git/commits/{base_commit_sha}",
                headers=github_headers(token),
            )
            if commit_resp.status_code != 200:
                raise _upstream_failure("commit", commit_resp.status_code)

            base_tree_sha = commit_resp.json()["tree"]["sha"]
            tree_items = []
            for file in files:
                blob_resp = await client.post(
                    f"https://api.github.com/repos/{owner}/{repo}/git/blobs",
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
                f"https://api.github.com/repos/{owner}/{repo}/git/trees",
                headers=github_headers(token),
                json={"base_tree": base_tree_sha, "tree": tree_items},
            )
            if tree_resp.status_code not in (200, 201):
                raise _upstream_failure("tree", tree_resp.status_code)

            new_commit_resp = await client.post(
                f"https://api.github.com/repos/{owner}/{repo}/git/commits",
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
                    "files_pushed": len(files),
                    "files_total": len(files),
                }
            last_commit_sha = new_commit_resp.json()["sha"]

        if last_commit_sha:
            force_resp = await client.patch(
                update_ref_url,
                headers=github_headers(token),
                json={"sha": last_commit_sha, "force": True},
            )
            if force_resp.status_code == 200:
                return {
                    "status": "configured",
                    "repo": repo,
                    "files_pushed": len(files),
                    "files_total": len(files),
                }
            raise _upstream_failure("update branch", force_resp.status_code)

    raise HTTPException(502, "GitHub branch update failed")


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
