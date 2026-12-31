"""Read-only registration checks and branch-protected, reviewed Git rollback proposals."""

from urllib.parse import quote

import httpx
from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.services import argocd_service as argo
from app.services.github_service import github_headers
from app.services.github_repo_analyzer_service import (
    github_repo_parts,
    validate_github_branch,
)
from app.services.namespace_service import is_isolated_project, verify_project_namespace

APPLICATION_NOT_READY = "Application is unavailable, unsupported, or reconciling"
GITHUB_REFUSED = "GitHub access, branch, or repository prerequisite not satisfied"
DEPLOYMENT_BRANCH_MISSING = "Repository has no deployment branch"


def _repository(url: str, token: str | None):
    if not token:
        raise HTTPException(409, "Connect GitHub to continue")
    owner, repo = github_repo_parts(url)
    return (
        owner,
        repo,
        f"https://api.github.com/repos/{owner}/{repo}",
        github_headers(token),
    )


async def _json(client, method, url, headers, *, missing=GITHUB_REFUSED, **kwargs):
    try:
        response = await client.request(method, url, headers=headers, **kwargs)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "GitHub operation unavailable") from exc
    if response.status_code not in (200, 201):
        # GitHub answers 409 for everything in a repository without a commit.
        if response.status_code in (404, 409):
            raise HTTPException(409, missing)
        if response.status_code in (401, 403, 422):
            raise HTTPException(409, GITHUB_REFUSED)
        raise HTTPException(502, "GitHub operation failed")
    try:
        return response.json()
    except ValueError as exc:
        raise HTTPException(502, "GitHub response unavailable") from exc


def _sha(value):
    if not argo.SHA_PATTERN.fullmatch(str(value or "")):
        raise HTTPException(502, "GitHub returned an invalid revision")
    return value


async def _head(client, base, headers, branch, **options):
    ref = f"{base}/git/ref/heads/{quote(branch, safe='/')}"
    data = await _json(client, "GET", ref, headers, **options)
    return _sha(data.get("object", {}).get("sha"))


async def _tree(client, base, headers, sha, recursive=False):
    data = await _json(
        client,
        "GET",
        f"{base}/git/trees/{_sha(sha)}",
        headers,
        params={"recursive": "1"} if recursive else {},
    )
    if data.get("truncated") or not isinstance(data.get("tree"), list):
        raise HTTPException(409, "Repository tree is incomplete")
    entries = data["tree"]
    if len(entries) > 2000 or len({item.get("path") for item in entries}) != len(
        entries
    ):
        raise HTTPException(409, "Repository tree exceeds the supported review size")
    return entries


async def _root(client, base, headers, revision):
    commit = await _json(client, "GET", f"{base}/git/commits/{_sha(revision)}", headers)
    return _sha(commit.get("tree", {}).get("sha"))


async def _scope(client, base, headers, root, path):
    entries = await _tree(client, base, headers, root)
    entry = next(
        (
            item
            for item in entries
            if item.get("path") == path and item.get("type") == "tree"
        ),
        None,
    )
    if not entry:
        raise HTTPException(409, "Deployment directory is missing")
    subtree = _sha(entry.get("sha"))
    files = await _tree(client, base, headers, subtree, recursive=True)
    result = {}
    for item in files:
        if item.get("type") == "tree":
            continue
        if item.get("type") != "blob" or item.get("mode") not in {"100644", "100755"}:
            raise HTTPException(409, "Deployment directory contains unsupported files")
        result[item["path"]] = (_sha(item.get("sha")), item["mode"])
    if not result or (path == "helm" and "Chart.yaml" not in result):
        raise HTTPException(409, "Deployment directory has no supported manifests")
    if path == "k8s" and not any(
        name.endswith((".yaml", ".yml"))
        and "/" not in name
        and name != "namespace.yaml"
        for name in result
    ):
        raise HTTPException(409, "Deployment directory has no supported manifests")
    return subtree, result


async def registration_preflight(project, path, token):
    owner, repo, base, headers = _repository(project.github_repo_url, token)
    branch = validate_github_branch(settings.GITHUB_DEFAULT_BRANCH)
    if not branch:
        raise HTTPException(409, "Deployment branch is not configured")
    async with httpx.AsyncClient(timeout=20) as client:
        repository = await _json(client, "GET", base, headers)
        # User credentials don't establish Argo's private-repo access.
        if repository.get("private") is not False:
            raise HTTPException(
                409, "Private repository requires operator-verified Argo CD access"
            )
        # The repository was just readable, so only the branch can be missing.
        head = await _head(
            client, base, headers, branch, missing=DEPLOYMENT_BRANCH_MISSING
        )
        await _scope(
            client, base, headers, await _root(client, base, headers, head), path
        )
    return {
        "repository": f"https://github.com/{owner}/{repo}",
        "branch": branch,
        "revision": head,
        "path": path,
    }


def _repository_identity(url: str | None) -> tuple[str, ...] | None:
    if not url:
        return None
    for prefix in ("git@github.com:", "ssh://git@github.com/"):
        if url.lower().startswith(prefix):
            url = "https://github.com/" + url[len(prefix) :]
            break
    try:
        return tuple(part.lower() for part in github_repo_parts(url))
    except HTTPException:
        return None


def _require_unshared_repository(repo_url: str, app_name: str) -> None:
    """Prevent a proposed branch change from affecting another registered app."""
    linked_repo = tuple(part.lower() for part in github_repo_parts(repo_url))
    for other in argo.list_applications_from_kubernetes():
        if other.get("app_name") == app_name:
            continue
        urls = other.get("source_repos") or [other.get("repo_url")]
        if any(_repository_identity(url) == linked_repo for url in urls):
            raise HTTPException(
                409, "Repository is shared by another registered application"
            )


def _change_type(file, current, previous) -> str:
    if file not in current:
        return "added"
    if file not in previous:
        return "removed"
    return "modified"


def _verify_target(project, app_name: str) -> None:
    verify_project_namespace(project)
    api = argo._custom_api()
    if not api:
        raise HTTPException(503, argo.GITOPS_UNAVAILABLE)
    argo._ensure_isolated_app_project(api, project)
    _require_unshared_repository(project.github_repo_url, app_name)


async def proposal_context(project):
    """Require a settled application that alone deploys the linked repository."""
    if not is_isolated_project(project):
        raise HTTPException(409, "A registered isolated application is required")
    app = await argo.status(project)
    if (
        not app.get("registered")
        or not app.get("single_source")
        or app.get("operation_active")
    ):
        raise HTTPException(409, APPLICATION_NOT_READY)
    branch = validate_github_branch(app.get("target_revision"))
    if branch != settings.GITHUB_DEFAULT_BRANCH or app.get("path") not in {
        "k8s",
        "helm",
    }:
        raise HTTPException(409, "Application source is not supported for changes")
    await run_in_threadpool(_verify_target, project, app["app_name"])
    return app


async def open_pull_request(
    client, base, headers, *, repository, branch, name, commit, summary, body
) -> dict:
    """Offer a commit for review on its own branch; the tracked branch stays as it is."""
    await _json(
        client,
        "POST",
        f"{base}/git/refs",
        headers,
        json={"ref": f"refs/heads/{name}", "sha": commit},
    )
    pull = await _json(
        client,
        "POST",
        f"{base}/pulls",
        headers,
        json={
            "title": f"OpsForge: {summary}",
            "head": name,
            "base": branch,
            "body": body,
        },
    )
    number = pull.get("number")
    if type(number) is not int or number < 1:
        raise HTTPException(502, "Pull request creation could not be verified")
    return {
        "status": "pull_request_created",
        "summary": summary,
        "commit": commit,
        "pull_request_url": f"{repository}/pull/{number}",
        "pull_request_number": number,
    }


async def rollback_context(project, revision):
    if not settings.GITOPS_ROLLBACK_ENABLED:
        raise HTTPException(503, "GitOps rollback is awaiting platform approval")
    app = await proposal_context(project)
    if not any(
        item.get("revision") == revision and item.get("rollback_candidate")
        for item in app.get("history", [])
    ):
        raise HTTPException(
            409, "Revision is not a verified sync history entry for this source"
        )
    return app


async def rollback(
    project,
    revision,
    token,
    *,
    expected_head=None,
    expected_path=None,
    expected_repo=None,
    expected_branch=None,
):
    """Preview or open a pull request; never mutate the tracked branch or live workloads."""
    app = await rollback_context(project, revision)
    owner, repo, base, headers = _repository(project.github_repo_url, token)
    branch, path = app["target_revision"], app["path"]
    repository = f"https://github.com/{owner}/{repo}"
    async with httpx.AsyncClient(timeout=20) as client:
        head = await _head(client, base, headers, branch)
        if expected_head is not None and (
            head != expected_head
            or path != expected_path
            or repository != expected_repo
            or branch != expected_branch
        ):
            raise HTTPException(
                409, "Deployment source changed; preview rollback again"
            )
        if revision == head:
            raise HTTPException(409, "Selected revision is already the branch head")
        comparison = await _json(
            client,
            "GET",
            f"{base}/compare/{revision}...{head}",
            headers,
            params={"per_page": 1},
        )
        if (
            comparison.get("status") != "ahead"
            or comparison.get("merge_base_commit", {}).get("sha") != revision
        ):
            raise HTTPException(
                409, "Selected revision is not an ancestor of the tracked branch"
            )
        head_root = await _root(client, base, headers, head)
        previous_root = await _root(client, base, headers, revision)
        current_tree, current = await _scope(client, base, headers, head_root, path)
        previous_tree, previous = await _scope(
            client, base, headers, previous_root, path
        )
        changes = [
            {
                "path": f"{path}/{file}",
                "change": _change_type(file, current, previous),
            }
            for file in sorted(current.keys() | previous.keys())
            if current.get(file) != previous.get(file)
        ]
        if len(changes) > 300:
            raise HTTPException(409, "Rollback exceeds the supported review size")
        if not changes or current_tree == previous_tree:
            raise HTTPException(
                409, "Deployment directory already matches the selected revision"
            )
        result = {
            "status": "preview",
            "repository": repository,
            "revision": revision,
            "head": head,
            "branch": branch,
            "path": path,
            "changes": changes,
        }
        if expected_head is None:
            return result
        # Build the exact archived directory on top of the current root. No other
        # files, application source, branch protection, or live resources are changed.
        tree = await _json(
            client,
            "POST",
            f"{base}/git/trees",
            headers,
            json={
                "base_tree": head_root,
                "tree": [
                    {
                        "path": path,
                        "mode": "040000",
                        "type": "tree",
                        "sha": previous_tree,
                    }
                ],
            },
        )
        restored_root = _sha(tree.get("sha"))
        # Verify resulting tree before creating a commit: ONLY the scoped directory differs.
        before = {
            item["path"]: (item["type"], item["mode"], item["sha"])
            for item in await _tree(client, base, headers, head_root)
        }
        after = {
            item["path"]: (item["type"], item["mode"], item["sha"])
            for item in await _tree(client, base, headers, restored_root)
        }
        before[path] = ("tree", "040000", previous_tree)
        if before != after:
            raise HTTPException(502, "Rollback tree could not be verified")
        commit = await _json(
            client,
            "POST",
            f"{base}/git/commits",
            headers,
            json={
                "message": f"OpsForge: restore {path} from {revision[:12]}",
                "tree": restored_root,
                "parents": [head],
            },
        )
        commit_sha = _sha(commit.get("sha"))
        if await _head(client, base, headers, branch) != head:
            raise HTTPException(
                409, "Deployment branch changed; preview rollback again"
            )
        pull = await open_pull_request(
            client,
            base,
            headers,
            repository=repository,
            branch=branch,
            name=f"opsforge/rollback-{project.id}-{head[:12]}-{revision[:12]}",
            commit=commit_sha,
            summary=f"restore {path}/ from {revision[:12]}",
            body=f"Restore the {path}/ directory from recorded Argo sync {revision}. Review the full diff, image availability, application compatibility, and CI behavior before merging. No data rollback or healthy deployment is guaranteed.",
        )
        return {**result, **pull}
