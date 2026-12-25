import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from fastapi import HTTPException
from sqlalchemy import select

from app.api.routes import gitops as routes
from app.core.database import SessionLocal
from app.models.audit_log import AuditLog
from app.models.project import Project
from app.services import argocd_service as argo
from app.services import gitops_lifecycle_service as lifecycle
from app.services.namespace_service import new_project_namespace
from app.tests.test_project_operations import _create_project, _token

REPO = "https://github.com/example/shop"
OLD, HEAD, ROOT, OLD_ROOT, TREE, OLD_TREE, RESULT_TREE, RESULT_COMMIT = [
    str(i) * 40 for i in range(1, 9)
]


def _project():
    return SimpleNamespace(
        id=7,
        owner_id=123,
        name="shop",
        environment="dev",
        namespace=new_project_namespace("dev"),
        github_repo_url=REPO,
    )


def _application():
    source = {"repoURL": REPO, "path": "k8s", "targetRevision": "main"}
    return argo._application_from_crd(
        {
            "metadata": {"name": "shop"},
            "spec": {"source": source},
            "status": {
                "sync": {"status": "OutOfSync", "revision": HEAD},
                "health": {"status": "Degraded"},
                "operationState": {
                    "phase": "Failed",
                    "finishedAt": "2026-12-25T01:00:00Z",
                    "message": "password=secret-value",
                    "syncResult": {
                        "revision": HEAD,
                        "resources": [{"status": "SyncFailed"}],
                    },
                },
                "history": [
                    {
                        "revision": OLD,
                        "source": source,
                        "deployedAt": "2026-12-24T01:00:00Z",
                    },
                    {
                        "revision": "a" * 40,
                        "source": {"path": "helm"},
                        "deployedAt": "2026-12-23T01:00:00Z",
                    },
                ],
            },
        }
    )


def test_sync_history_distinguishes_compared_revision_and_failure(monkeypatch):
    app = _application()
    assert app["current_revision"] == HEAD
    assert app["last_synced_revision"] == OLD
    assert app["failure_reason"] == "One or more resources failed to synchronize"
    assert "secret-value" not in str(app)
    monkeypatch.setattr(argo, "status", AsyncMock(return_value=app))
    history = asyncio.run(argo.history(_project()))
    assert history[0]["status"] == "failed"
    assert history[0]["revision"] == HEAD
    assert history[1]["status"] == "synced"
    assert history[1]["rollback_candidate"] is True
    assert history[2]["rollback_candidate"] is False


def _entry(path, sha, kind="blob"):
    return {
        "path": path,
        "sha": sha,
        "type": kind,
        "mode": "040000" if kind == "tree" else "100644",
    }


def _remote(monkeypatch, *, private=False, corrupt_tree=False, diverged=False):
    head_tree = [_entry("k8s", TREE, "tree"), _entry("README.md", "a" * 40)]
    old_tree = [_entry("k8s", OLD_TREE, "tree"), _entry("README.md", "b" * 40)]
    restored = [
        _entry("k8s", OLD_TREE, "tree"),
        _entry("README.md", ("b" if corrupt_tree else "a") * 40),
    ]
    tree = {
        ROOT: head_tree,
        OLD_ROOT: old_tree,
        TREE: [_entry("deploy.yaml", "c" * 40), _entry("new.yaml", "d" * 40)],
        OLD_TREE: [_entry("deploy.yaml", "e" * 40), _entry("old.yaml", "f" * 40)],
        RESULT_TREE: restored,
    }

    async def send(client, method, url, headers, **kwargs):
        assert headers["Authorization"] == "Bearer token"
        if method == "GET":
            if url.endswith("/repos/example/shop"):
                return {"private": private}
            if "/git/ref/heads/" in url:
                return {"object": {"sha": HEAD}}
            if "/compare/" in url:
                return {
                    "status": "diverged" if diverged else "ahead",
                    "merge_base_commit": {"sha": OLD},
                }
            if "/git/commits/" in url:
                return {"tree": {"sha": ROOT if url.endswith(HEAD) else OLD_ROOT}}
            if "/git/trees/" in url:
                return {"tree": tree[url.split("/")[-1]], "truncated": False}
        assert method == "POST"
        if url.endswith("/git/trees"):
            assert kwargs["json"] == {
                "base_tree": ROOT,
                "tree": [_entry("k8s", OLD_TREE, "tree")],
            }
            return {"sha": RESULT_TREE}
        if url.endswith("/git/commits"):
            assert kwargs["json"]["parents"] == [HEAD]
            assert kwargs["json"]["tree"] == RESULT_TREE
            return {"sha": RESULT_COMMIT}
        if url.endswith("/git/refs"):
            assert kwargs["json"]["ref"].startswith("refs/heads/opsforge/rollback-7-")
            assert kwargs["json"]["sha"] == RESULT_COMMIT
            return {}
        if url.endswith("/pulls"):
            assert kwargs["json"]["base"] == "main"
            assert kwargs["json"]["head"].startswith("opsforge/rollback-7-")
            return {"number": 32}
        raise AssertionError(url)

    remote = AsyncMock(side_effect=send)
    monkeypatch.setattr(lifecycle, "_json", remote)
    return remote


def _enabled(monkeypatch, app=None):
    monkeypatch.setattr(lifecycle.settings, "GITOPS_ROLLBACK_ENABLED", True)
    monkeypatch.setattr(argo, "status", AsyncMock(return_value=app or _application()))
    monkeypatch.setattr(lifecycle, "verify_project_namespace", Mock())
    monkeypatch.setattr(argo, "_custom_api", Mock(return_value=object()))
    monkeypatch.setattr(argo, "_ensure_isolated_app_project", Mock())
    monkeypatch.setattr(
        argo, "list_applications_from_kubernetes", Mock(return_value=[])
    )


def test_rollback_preview_and_reviewed_pr_never_touch_base_branch(monkeypatch):
    _enabled(monkeypatch)
    remote = _remote(monkeypatch)
    project = _project()
    preview = asyncio.run(lifecycle.rollback(project, OLD, "token"))
    assert preview["head"] == HEAD
    assert preview["changes"] == [
        {"path": "k8s/deploy.yaml", "change": "modified"},
        {"path": "k8s/new.yaml", "change": "removed"},
        {"path": "k8s/old.yaml", "change": "added"},
    ]
    assert all(call.args[1] == "GET" for call in remote.await_args_list)
    remote.reset_mock()
    created = asyncio.run(
        lifecycle.rollback(
            project,
            OLD,
            "token",
            expected_head=HEAD,
            expected_path="k8s",
            expected_repo=REPO,
            expected_branch="main",
        )
    )
    assert created["status"] == "pull_request_created"
    assert created["pull_request_url"] == REPO + "/pull/32"
    assert [
        call.args[2].rsplit("/", 1)[-1]
        for call in remote.await_args_list
        if call.args[1] == "POST"
    ] == ["trees", "commits", "refs", "pulls"]
    assert all(call.args[1] in {"GET", "POST"} for call in remote.await_args_list)


@pytest.mark.parametrize(
    "failure",
    ["disabled", "unrecorded", "active", "shared", "stale", "diverged", "corrupt_tree"],
)
def test_rollbacks_fail_closed(monkeypatch, failure):
    app = _application()
    if failure == "active":
        app["operation_active"] = True
    _enabled(monkeypatch, app)
    if failure == "disabled":
        monkeypatch.setattr(lifecycle.settings, "GITOPS_ROLLBACK_ENABLED", False)
    if failure == "shared":
        monkeypatch.setattr(
            argo,
            "list_applications_from_kubernetes",
            Mock(return_value=[{"app_name": "different", "repo_url": REPO + ".git"}]),
        )
    remote = _remote(
        monkeypatch,
        corrupt_tree=failure == "corrupt_tree",
        diverged=failure == "diverged",
    )
    with pytest.raises(HTTPException):
        asyncio.run(
            lifecycle.rollback(
                _project(),
                "b" * 40 if failure == "unrecorded" else OLD,
                "token",
                expected_head="9" * 40 if failure == "stale" else HEAD,
                expected_path="k8s",
                expected_repo=REPO,
                expected_branch="main",
            )
        )
    assert not any(
        call.args[2].endswith(("/git/refs", "/pulls"))
        for call in remote.await_args_list
    )


def test_registration_checks_branch_directory_and_private_access(monkeypatch):
    remote = _remote(monkeypatch)
    result = asyncio.run(lifecycle.registration_preflight(_project(), "k8s", "token"))
    assert result["revision"] == HEAD
    assert all(call.args[1] == "GET" for call in remote.await_args_list)
    with pytest.raises(HTTPException):
        asyncio.run(lifecycle.registration_preflight(_project(), "helm", "token"))
    _remote(monkeypatch, private=True)
    with pytest.raises(HTTPException, match="Private repository"):
        asyncio.run(lifecycle.registration_preflight(_project(), "k8s", "token"))


def test_retry_requires_failed_inactive_isolated_app(monkeypatch):
    monkeypatch.setattr(argo, "configured", lambda: True)
    status = AsyncMock(
        return_value={"registered": True, "operation_phase": "Succeeded"}
    )
    monkeypatch.setattr(argo, "status", status)
    with pytest.raises(HTTPException, match="No failed isolated"):
        asyncio.run(argo.retry(_project()))
    status.return_value = {
        "registered": True,
        "operation_phase": "Failed",
        "operation_active": True,
    }
    with pytest.raises(HTTPException, match="already in progress"):
        asyncio.run(argo.retry(_project()))


def test_rollback_routes_enforce_project_ownership_confirmation_and_audit(
    client, monkeypatch
):
    first = _token(client, "rollback-owner@example.com")
    second = _token(client, "rollback-other@example.com")
    project = _create_project(client, first, "shop")
    with SessionLocal() as db:
        db.get(Project, project["id"]).github_repo_url = REPO
        db.commit()
    path = f"/api/projects/{project['id']}/gitops"
    headers = {"Authorization": f"Bearer {first}"}
    other = {"Authorization": f"Bearer {second}"}
    remote = AsyncMock(
        return_value={
            "status": "pull_request_created",
            "commit": RESULT_COMMIT,
            "pull_request_url": REPO + "/pull/32",
        }
    )
    monkeypatch.setattr(routes.gitops_lifecycle_service, "rollback", remote)
    payload = {
        "revision": OLD,
        "expected_head": HEAD,
        "expected_path": "k8s",
        "expected_repo": REPO,
        "expected_branch": "main",
        "confirmed": True,
    }
    assert (
        client.get(
            path + "/rollback-preview", params={"revision": OLD}, headers=other
        ).status_code
        == 404
    )
    assert (
        client.post(path + "/rollback", json=payload, headers=other).status_code == 404
    )
    assert (
        client.post(
            path + "/rollback", json={**payload, "confirmed": False}, headers=headers
        ).status_code
        == 400
    )
    remote.assert_not_called()
    assert (
        client.post(path + "/rollback", json=payload, headers=headers).status_code
        == 200
    )
    assert remote.await_args.kwargs == {
        "expected_head": HEAD,
        "expected_path": "k8s",
        "expected_repo": REPO,
        "expected_branch": "main",
    }
    with SessionLocal() as db:
        audit = db.scalar(
            select(AuditLog).where(AuditLog.action == "GitOps rollback proposal")
        )
        assert audit.status == "pull_request_created"
    assert client.get(path + "/operations", headers=other).status_code == 404
    operations = client.get(path + "/operations", headers=headers).json()["data"]
    assert len(operations) == 1
    assert operations[0]["revision"] == OLD
    assert operations[0]["commit_sha"] == RESULT_COMMIT
    assert operations[0]["pull_request_url"] == REPO + "/pull/32"
