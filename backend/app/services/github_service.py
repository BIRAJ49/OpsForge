import logging
import re
from collections.abc import Collection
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
    GITHUB_BUSY,
    github_repo_parts,
    is_limited,
    validate_github_branch,
)


GITHUB_CONNECT_MESSAGE = "Connect GitHub to continue"
IMAGE_TAG_INVALID = "Image tag is invalid"
WRITE_ACCESS_MISSING = "GitHub write access is missing"
GITOPS_MANIFESTS_NOT_FOUND = "No deployable manifests found"
# Docker tag grammar: up to 128 word characters, dots and dashes, not starting with either.
IMAGE_TAG_PATTERN = re.compile(r"\w[\w.-]{0,127}")
GITOPS_MANIFEST_PATH = re.compile(r"k8s/[^/]+\.ya?ml|helm/values\.yaml")


class FilesInTheWay(Exception):
    """The branch has other content at these paths, and a push would replace it."""

    def __init__(self, paths: list[str]):
        super().__init__("The branch has other versions of these files")
        self.paths = paths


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


def _write_failure(operation: str, response: httpx.Response) -> HTTPException:
    """GitHub also answers 404 when an account may read a repository but not change it."""
    failure = _upstream_failure(operation, response.status_code)
    if is_limited(response):
        return HTTPException(429, GITHUB_BUSY)
    if response.status_code in (403, 404):
        return HTTPException(409, WRITE_ACCESS_MISSING)
    return failure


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
    if is_limited(response):
        raise HTTPException(429, GITHUB_BUSY)
    if response.status_code in (403, 404):
        raise HTTPException(404, "GitHub repository branches are unavailable")
    if response.status_code != 200:
        raise _upstream_failure("list branches", response.status_code)
    return {
        "repo_url": f"https://github.com/{owner}/{repo}",
        "branches": [branch["name"] for branch in response.json()],
        "next_page": page + 1 if "next" in response.links else None,
    }


async def _shas_on_branch(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    commit_sha: str,
    paths: list[str],
) -> dict[str, str]:
    """What a commit has at these paths."""
    response = await client.get(
        f"{base_url}/git/trees/{commit_sha}", headers=headers, params={"recursive": "1"}
    )
    if response.status_code != 200:
        raise _upstream_failure("read files", response.status_code)
    tree = response.json()
    if not tree.get("truncated"):
        return {entry["path"]: entry["sha"] for entry in tree["tree"]}
    # GitHub does not list all files of a very large repository at once.
    found = {}
    for path in paths:
        response = await client.get(
            f"{base_url}/contents/{quote(path)}",
            headers=headers,
            params={"ref": commit_sha},
        )
        if response.status_code == 200:
            found[path] = response.json()["sha"]
        elif response.status_code != 404:
            raise _upstream_failure("read file", response.status_code)
    return found


async def _commit_generated_files(
    client: httpx.AsyncClient,
    base_url: str,
    headers: dict[str, str],
    parent_sha: str,
    files: list[GeneratedFile],
    message: str = "OpsForge: add generated DevOps files",
    may_replace: set[str] | None = None,
) -> str:
    """Without `may_replace`, nobody has to agree: a review decides about the commit."""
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
            raise _write_failure("blob", blob)
        tree_items.append(
            {
                "path": file.file_path,
                "mode": "100644",
                "type": "blob",
                "sha": blob.json()["sha"],
            }
        )

    if may_replace is not None:
        new = {item["path"]: item["sha"] for item in tree_items}
        known = await _shas_on_branch(client, base_url, headers, parent_sha, list(new))
        replaced = [path for path in new if known.get(path, new[path]) != new[path]]
        if not may_replace.issuperset(replaced):
            raise FilesInTheWay(sorted(replaced))

    base_tree_sha = commit.json()["tree"]["sha"]
    tree = await client.post(
        f"{base_url}/git/trees",
        headers=headers,
        json={"base_tree": base_tree_sha, "tree": tree_items},
    )
    if tree.status_code not in (200, 201):
        raise _write_failure("tree", tree)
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
        raise _write_failure("new commit", generated_commit)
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
    may_replace: set[str],
) -> bool:
    for _ in range(3):
        parent_sha = await _branch_sha(
            client, f"{base_url}/git/ref/heads/{branch_path}", headers
        )
        if not parent_sha:
            raise HTTPException(404, "GitHub branch not found")
        commit_sha = await _commit_generated_files(
            client, base_url, headers, parent_sha, files, may_replace=may_replace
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


async def _default_branch(
    client: httpx.AsyncClient, base_url: str, headers: dict[str, str]
) -> str | None:
    """The branch that the generated workflow builds from. Nothing depends on it here."""
    try:
        response = await client.get(base_url, headers=headers)
    except httpx.HTTPError:
        return None
    return response.json().get("default_branch") if response.is_success else None


async def push_files(
    repo_url: str,
    files: list[GeneratedFile],
    token: str | None,
    branch_name: str | None = None,
    *,
    new_branch_name: str | None = None,
    may_replace: Collection[str] = (),
) -> dict:
    """Raises FilesInTheWay when the branch has files that nobody agreed to replace."""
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
                client, base_url, headers, branch_path, files, set(may_replace)
            )
        default_branch = await _default_branch(client, base_url, headers)
    return {
        "status": "configured",
        "repo": repo,
        "repo_url": f"https://github.com/{owner}/{repo}",
        "branch": new_branch or branch,
        "default_branch": default_branch,
        "files_pushed": len(files) if changed else 0,
        "files_total": len(files),
        "changed": changed,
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
