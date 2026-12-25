"""Read workflow-run and failed-step metadata using the caller's GitHub connection.

The repository is resolved server-side. No platform token, arbitrary URLs,
workflow dispatch, log downloads, or artifact access.
"""

import json
import re
from datetime import UTC, datetime
from time import monotonic

import httpx

from app.core.config import settings
from app.services import github_service
from app.services.chatbot.tools.operations import text
from app.services.integration_service import get_user_secret

SAFE_PATH = re.compile(r"^[A-Za-z0-9_.-]{1,100}$")


def resolve_ci_access(db, project, user):
    if not settings.CHATBOT_RUNTIME_ENABLED or project is None:
        return None
    repo, branch = github_service.project_repository(db, project)
    token = get_user_secret(db, "github", user)
    if not repo or not token:
        return None
    try:
        owner, name = github_service.github_repo_parts(repo)
    except Exception:
        return None
    if not all(
        SAFE_PATH.fullmatch(part) and part not in {".", ".."} for part in (owner, name)
    ):
        return None
    return owner, name, branch, token


def _github_json(path, token, params, deadline):
    remaining = deadline - monotonic()
    if remaining <= 0:
        raise TimeoutError
    with httpx.Client(
        timeout=min(4.0, remaining), follow_redirects=False, trust_env=False
    ) as client:
        with client.stream(
            "GET",
            "https://api.github.com" + path,
            headers=github_service.github_headers(token),
            params=params,
        ) as response:
            response.raise_for_status()
            payload = bytearray()
            for chunk in response.iter_bytes():
                payload.extend(chunk)
                if len(payload) > 512_000 or monotonic() >= deadline:
                    raise TimeoutError
    return json.loads(payload)


def _status(project, status, reason=None, **payload):
    metadata = {
        "id": "ci",
        "source_type": "ci",
        "resource_id": project.id,
        "name": "GitHub Actions",
        "origin": "live",
        "status": status,
        "environment": "unspecified",
        "observed_at": datetime.now(UTC).isoformat(),
        "reason": reason,
    }
    return metadata, {**metadata, **payload}


def _verified_runs(runs, expected_repo, branch, run_id):
    rows = []
    for run in runs[:3]:
        repository = run.get("repository") or {}
        if str(repository.get("full_name", "")).casefold() != expected_repo:
            continue
        if type(run.get("id")) is not int or run["id"] <= 0:
            continue
        if run_id is not None and run["id"] != run_id:
            continue
        if branch and run.get("head_branch") != branch:
            continue
        rows.append(
            {
                "id": run["id"],
                "name": text(run.get("name")),
                "status": text(run.get("status")),
                "conclusion": text(run.get("conclusion")),
                "branch": text(run.get("head_branch")),
                "commit": text(run.get("head_sha")),
                "updated_at": text(run.get("updated_at")),
            }
        )
    return rows


def _failed_steps(base, token, failed, deadline):
    if failed is None:
        return [], False
    try:
        data = _github_json(
            f"{base}/runs/{failed['id']}/jobs", token, {"per_page": 10}, deadline
        )
        jobs = data.get("jobs") or []
        partial = (data.get("total_count") or 0) > len(jobs)
        steps = []
        for job in jobs[:10]:
            if job.get("run_id") != failed["id"]:
                partial = True
                continue
            if job.get("conclusion") == "failure":
                steps.extend(
                    {
                        "job": text(job.get("name")),
                        "step": text(step.get("name")),
                        "status": "failure",
                    }
                    for step in (job.get("steps") or [])[:15]
                    if step.get("conclusion") == "failure"
                )
        return steps[:10], partial
    except Exception:
        return [], True


def collect_ci(project, access, run_id):
    if not settings.CHATBOT_RUNTIME_ENABLED:
        return _status(project, "unavailable", "Live chatbot evidence is disabled")
    if not access:
        return _status(
            project,
            "unavailable",
            "A linked repository and the caller's GitHub connection are required",
        )
    owner, name, branch, token = access
    base = f"/repos/{owner}/{name}/actions"
    expected_repo = f"{owner}/{name}".casefold()
    deadline = monotonic() + settings.CHATBOT_RUNTIME_BUDGET_SECONDS
    try:
        if run_id:
            runs = [_github_json(f"{base}/runs/{run_id}", token, {}, deadline)]
        else:
            params = {"per_page": 3}
            if branch:
                params["branch"] = branch
            runs = (
                _github_json(f"{base}/runs", token, params, deadline).get(
                    "workflow_runs"
                )
                or []
            )
        rows = _verified_runs(runs, expected_repo, branch, run_id)
        if not rows:
            return _status(project, "not_found", "No verified matching workflow runs")
        failed = next((row for row in rows if row["conclusion"] == "failure"), None)
        steps, partial = _failed_steps(base, token, failed, deadline)
        return _status(
            project,
            "partial" if partial else "ok",
            "Some job metadata was unavailable" if partial else None,
            runs=rows,
            failed_steps=steps,
            logs_available=False,
        )
    except Exception:
        return _status(project, "unavailable", "GitHub Actions metadata unavailable")
