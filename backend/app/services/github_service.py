import base64
import logging
import re
from types import SimpleNamespace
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


GITHUB_CONNECT_MESSAGE = "Connect GitHub to continue"
IMAGE_TAG_INVALID = "Image tag is invalid"
GITOPS_MANIFESTS_NOT_FOUND = "No deployable manifests found"
# Docker tag grammar: up to 128 word characters, dots and dashes, not starting with either.
IMAGE_TAG_PATTERN = re.compile(r"\w[\w.-]{0,127}")
GITOPS_MANIFEST_PATH = re.compile(r"k8s/[^/]+\.ya?ml|helm/values\.yaml")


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
    project: Project, token: str | None, github_username: str | None = None
) -> dict:
    if not token:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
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


async def list_branches(repo_url: str, token: str | None, page: int) -> dict:
    if not token:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
    owner, repo = github_repo_parts(repo_url)
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"https://api.github.com/repos/{owner}/{repo}/branches",
            headers=github_headers(token),
            params={"per_page": 100, "page": page},
        )
    if response.status_code == 401:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
    if response.status_code in (403, 404):
        raise HTTPException(404, "GitHub repository branches are unavailable")
    if response.status_code != 200:
        raise _upstream_failure("list branches", response.status_code)
    return {
        "repo_url": f"https://github.com/{owner}/{repo}",
        "branches": [branch["name"] for branch in response.json()],
        "next_page": page + 1 if "next" in response.links else None,
    }


async def _commit_generated_files(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    parent_sha: str,
    files: list[GeneratedFile],
    message: str = "OpsForge: add generated DevOps files",
) -> str:
    commit = await client.get(f"{base_url}/git/commits/{parent_sha}", headers=headers)
    if commit.status_code != 200:
        raise _upstream_failure("commit", commit.status_code)

    tree_items = []
    for file in files:
        blob = await client.post(
            f"{base_url}/git/blobs",
            headers=headers,
            json={"content": file.content, "encoding": "utf-8"},
        )
        if blob.status_code not in (200, 201):
            raise _upstream_failure("blob", blob.status_code)
        tree_items.append(
            {
                "path": file.file_path,
                "mode": "100644",
                "type": "blob",
                "sha": blob.json()["sha"],
            }
        )

    base_tree_sha = commit.json()["tree"]["sha"]
    tree = await client.post(
        f"{base_url}/git/trees",
        headers=headers,
        json={"base_tree": base_tree_sha, "tree": tree_items},
    )
    if tree.status_code not in (200, 201):
        raise _upstream_failure("tree", tree.status_code)
    if tree.json()["sha"] == base_tree_sha:
        # The branch already holds these exact files; an empty commit would only add noise.
        return parent_sha

    generated_commit = await client.post(
        f"{base_url}/git/commits",
        headers=headers,
        json={
            "message": message,
            "tree": tree.json()["sha"],
            "parents": [parent_sha],
        },
    )
    if generated_commit.status_code not in (200, 201):
        raise _upstream_failure("new commit", generated_commit.status_code)
    return generated_commit.json()["sha"]


async def _branch_sha(
    client: httpx.AsyncClient, ref_url: str, headers: dict[str, str]
) -> str | None:
    response = await client.get(ref_url, headers=headers)
    if response.status_code == 404:
        return None
    if response.status_code != 200:
        raise _upstream_failure("read branch", response.status_code)
    return response.json()["object"]["sha"]


async def _push_to_new_branch(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    base_ref_url: str,
    new_branch: str,
    files: list[GeneratedFile],
) -> None:
    new_ref_url = f"{base_url}/git/ref/heads/{quote(new_branch, safe='/')}"
    if await _branch_sha(client, new_ref_url, headers):
        raise HTTPException(409, "GitHub branch already exists")
    parent_sha = await _branch_sha(client, base_ref_url, headers)
    if not parent_sha:
        raise HTTPException(404, "GitHub branch not found")
    commit_sha = await _commit_generated_files(
        client, base_url, headers, parent_sha, files
    )
    response = await client.post(
        f"{base_url}/git/refs",
        headers=headers,
        json={"ref": f"refs/heads/{new_branch}", "sha": commit_sha},
    )
    if response.status_code == 201:
        return
    if response.status_code in (409, 422) and await _branch_sha(
        client, new_ref_url, headers
    ):
        raise HTTPException(409, "GitHub branch already exists")
    if response.status_code in (403, 409, 422):
        raise HTTPException(409, "GitHub branch creation rejected")
    raise _upstream_failure("create branch", response.status_code)


async def _push_to_existing_branch(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    branch_path: str,
    files: list[GeneratedFile],
) -> bool:
    for _ in range(3):
        parent_sha = await _branch_sha(
            client, f"{base_url}/git/ref/heads/{branch_path}", headers
        )
        if not parent_sha:
            raise HTTPException(404, "GitHub branch not found")
        commit_sha = await _commit_generated_files(
            client, base_url, headers, parent_sha, files
        )
        if commit_sha == parent_sha:
            return False
        response = await client.patch(
            f"{base_url}/git/refs/heads/{branch_path}",
            headers=headers,
            json={"sha": commit_sha, "force": False},
        )
        if response.status_code == 200:
            return True
        if response.status_code == 403:
            break
        if response.status_code not in (409, 422):
            raise _upstream_failure("update branch", response.status_code)
    raise HTTPException(409, "GitHub branch update rejected")


async def push_files(
    repo_url: str,
    files: list[GeneratedFile],
    token: str | None,
    branch_name: str | None = None,
    *,
    new_branch_name: str | None = None,
) -> dict:
    if not token:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
    owner, repo = github_repo_parts(repo_url)
    base_url = f"https://api.github.com/repos/{owner}/{repo}"
    branch = validate_github_branch(branch_name)
    new_branch = validate_github_branch(new_branch_name)
    if branch_name is not None and not branch:
        raise HTTPException(400, "GitHub branch name is invalid")
    if new_branch_name is not None and not new_branch:
        raise HTTPException(400, "GitHub branch name is invalid")
    headers = github_headers(token)
    async with httpx.AsyncClient(timeout=30) as client:
        if not branch:
            repository = await client.get(base_url, headers=headers)
            if repository.status_code != 200:
                raise _upstream_failure("read repository", repository.status_code)
            branch = validate_github_branch(repository.json().get("default_branch"))
            if not branch:
                raise HTTPException(409, "GitHub repository has no default branch")
        branch_path = quote(branch, safe="/")
        if new_branch:
            await _push_to_new_branch(
                client,
                base_url,
                headers,
                f"{base_url}/git/ref/heads/{branch_path}",
                new_branch,
                files,
            )
            changed = True
        else:
            changed = await _push_to_existing_branch(
                client, base_url, headers, branch_path, files
            )
    return {
        "status": "configured",
        "repo": repo,
        "repo_url": f"https://github.com/{owner}/{repo}",
        "branch": new_branch or branch,
        "files_pushed": len(files) if changed else 0,
        "files_total": len(files),
        "changed": changed,
    }


async def create_gitops_repo(
    token: str | None, github_username: str | None = None
) -> dict:
    if not token:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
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


def resolve_push_repository(linked_url: str | None, requested_url: str | None) -> str:
    requested_url = (requested_url or "").strip()
    if not requested_url:
        if linked_url:
            return linked_url
        raise HTTPException(409, "GitHub repository is required")
    try:
        requested = github_repo_parts(requested_url)
    except HTTPException as error:
        raise HTTPException(400, "GitHub repository URL is invalid") from error
    if linked_url and github_repo_parts(linked_url.lower()) != tuple(
        part.lower() for part in requested
    ):
        raise HTTPException(409, "GitHub repository does not match project")
    return linked_url or requested_url


def image_reference(repositories: list[str]) -> re.Pattern:
    """Match any tag of the images that the generated manifests can use."""
    names = "|".join(re.escape(name) for name in repositories)
    return re.compile(rf"({names}):[\w.-]+")


async def _retagged_manifests(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    commit_sha: str,
    image: re.Pattern,
    image_tag: str,
) -> tuple[list[SimpleNamespace], bool]:
    commit = await client.get(f"{base_url}/git/commits/{commit_sha}", headers=headers)
    if commit.status_code != 200:
        raise _upstream_failure("commit", commit.status_code)
    tree = await client.get(
        f"{base_url}/git/trees/{commit.json()['tree']['sha']}",
        headers=headers,
        params={"recursive": "1"},
    )
    if tree.status_code != 200:
        raise _upstream_failure("tree", tree.status_code)
    files = []
    referenced = False
    for entry in tree.json().get("tree", []):
        path = entry.get("path", "")
        if entry.get("type") != "blob" or not GITOPS_MANIFEST_PATH.fullmatch(path):
            continue
        blob = await client.get(f"{base_url}/git/blobs/{entry['sha']}", headers=headers)
        if blob.status_code != 200:
            raise _upstream_failure("blob", blob.status_code)
        content = base64.b64decode(blob.json()["content"]).decode("utf-8")
        updated, count = image.subn(rf"\g<1>:{image_tag}", content)
        referenced = referenced or count > 0
        if updated != content:
            files.append(SimpleNamespace(file_path=path, content=updated))
    return files, referenced


async def update_gitops_image(
    repo_url: str | None,
    image_repositories: list[str],
    image_tag: str,
    token: str | None,
) -> dict:
    """Point the generated manifests at another image tag; Argo CD then rolls it out."""
    if not token:
        raise HTTPException(409, GITHUB_CONNECT_MESSAGE)
    if not repo_url:
        raise HTTPException(409, "GitHub repository is required")
    if not IMAGE_TAG_PATTERN.fullmatch(image_tag or ""):
        raise HTTPException(400, IMAGE_TAG_INVALID)
    branch = validate_github_branch(settings.GITHUB_DEFAULT_BRANCH)
    if not branch:
        raise HTTPException(400, "GitHub branch name is invalid")
    owner, repo = github_repo_parts(repo_url)
    base_url = f"https://api.github.com/repos/{owner}/{repo}"
    branch_path = quote(branch, safe="/")
    image = image_reference(image_repositories)
    headers = github_headers(token)
    result = {"repo_url": f"https://github.com/{owner}/{repo}", "branch": branch}
    async with httpx.AsyncClient(timeout=30) as client:
        for _ in range(3):
            parent_sha = await _branch_sha(
                client, f"{base_url}/git/ref/heads/{branch_path}", headers
            )
            if not parent_sha:
                raise HTTPException(404, "GitHub branch not found")
            files, referenced = await _retagged_manifests(
                client, base_url, headers, parent_sha, image, image_tag
            )
            if not referenced:
                raise HTTPException(404, GITOPS_MANIFESTS_NOT_FOUND)
            if not files:
                return {
                    **result,
                    "status": "unchanged",
                    "image_tag": image_tag,
                    "files": [],
                }
            commit_sha = await _commit_generated_files(
                client,
                base_url,
                headers,
                parent_sha,
                files,
                message=f"OpsForge: deploy image tag {image_tag}",
            )
            response = await client.patch(
                f"{base_url}/git/refs/heads/{branch_path}",
                headers=headers,
                json={"sha": commit_sha, "force": False},
            )
            if response.status_code == 200:
                return {
                    **result,
                    "status": "updated",
                    "image_tag": image_tag,
                    "commit": commit_sha,
                    "files": [file.file_path for file in files],
                }
            if response.status_code == 403:
                break
            if response.status_code not in (409, 422):
                raise _upstream_failure("update branch", response.status_code)
    raise HTTPException(409, "GitHub branch update rejected")
