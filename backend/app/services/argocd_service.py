import logging
import re
from urllib.parse import quote

import httpx
import yaml
from kubernetes import client, config
from kubernetes.client import ApiException
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.core.database import release_connection
from app.core.logging import log_failure
from app.models.gitops_operation import GitOpsOperation
from app.models.project import Project
from app.services.cluster_client import cluster_client
from app.services.namespace_service import (
    ensure_project_namespace,
    is_isolated_project,
    project_labels,
    user_app_namespace,
    verify_project_namespace,
)


ARGO_GROUP = "argoproj.io"
APPLICATION_NOT_FOUND = "Application not found"
GITOPS_UNAVAILABLE = "GitOps unavailable"
# Argo CD refused it, did not answer, or has not answered yet.
UNREGISTERED = ("rejected", "not_confirmed", "requested")
GITOPS_FAILURE = "GitOps operation failed"
LOCAL_CLUSTER = "https://kubernetes.default.svc"
SHA_PATTERN = re.compile(r"[a-f0-9]{40}")
ACTIVE_PHASES = {"Running", "Terminating"}
FAILED_PHASES = {"Failed", "Error"}


def operation_failure(status_data: dict) -> str | None:
    # Never return arbitrary upstream diagnostics (which can contain credentials).
    operation = status_data.get("operationState") or {}
    types = {item.get("type") for item in status_data.get("conditions") or []}
    if "ComparisonError" in types:
        return "Git revision or manifest comparison failed"
    if "InvalidSpecError" in types:
        return "Application specification is invalid"
    if "SyncError" in types or operation.get("phase") in FAILED_PHASES:
        result = operation.get("syncResult") or {}
        if any(
            item.get("status") == "SyncFailed" for item in result.get("resources") or []
        ):
            return "One or more resources failed to synchronize"
        return "Argo CD synchronization failed"
    if (status_data.get("health") or {}).get("status") == "Degraded":
        return "One or more workloads are degraded"
    return None


def _history_entry(item: dict, source: dict) -> dict:
    previous = item.get("source") or {}
    # Older/multi-source/parameterized history cannot safely authorize rollback.
    supported_source = (
        source.get("targetRevision") == settings.GITHUB_DEFAULT_BRANCH
        and source.get("path") in {"k8s", "helm"}
        and set(source) <= {"repoURL", "path", "targetRevision", "directory"}
        and (
            not source.get("directory")
            or (
                source.get("path") == "k8s"
                and source["directory"] == {"exclude": "namespace.yaml"}
            )
        )
    )
    matches = (
        supported_source
        and bool(previous)
        and previous == source
        and not item.get("sources")
    )
    revision = item.get("revision")
    return {
        "revision": revision,
        "deployedAt": item.get("deployedAt"),
        "deployStartedAt": item.get("deployStartedAt"),
        "rollback_candidate": bool(
            matches
            and SHA_PATTERN.fullmatch(str(revision or ""))
            and item.get("deployedAt")
        ),
    }


ALLOWED_TENANT_KINDS = (
    ("", "ConfigMap"),
    ("", "Secret"),
    ("", "Service"),
    ("", "PersistentVolumeClaim"),
    ("", "Pod"),
    ("apps", "Deployment"),
    ("apps", "StatefulSet"),
    ("apps", "ReplicaSet"),
    ("batch", "Job"),
    ("batch", "CronJob"),
    ("networking.k8s.io", "Ingress"),
    ("autoscaling", "HorizontalPodAutoscaler"),
    ("policy", "PodDisruptionBudget"),
)


def app_name(project: Project) -> str:
    if is_isolated_project(project):
        return project.namespace
    environment = getattr(project.environment, "value", project.environment)
    return settings.ARGOCD_APP_FORMAT.replace("{project-name}", project.name).replace(
        "{environment}", environment
    )


def configured() -> bool:
    return bool(settings.ARGOCD_SERVER and settings.ARGOCD_TOKEN)


def _load_kubernetes_config() -> bool:
    try:
        if settings.KUBERNETES_MODE == "incluster":
            config.load_incluster_config()
        elif settings.KUBECONFIG_PATH:
            config.load_kube_config(
                config_file=settings.KUBECONFIG_PATH,
                context=settings.KUBERNETES_CONTEXT,
            )
        else:
            config.load_kube_config(context=settings.KUBERNETES_CONTEXT)
        return True
    except Exception as exc:
        log_failure("Argo cluster configuration failed", exc)
        return False


def _custom_api():
    if not _load_kubernetes_config():
        return None
    return client.CustomObjectsApi(cluster_client())


def _application_from_crd(data: dict) -> dict:
    metadata = data.get("metadata", {})
    spec = data.get("spec", {})
    status_data = data.get("status", {})
    sync_status = status_data.get("sync", {})
    health_status = status_data.get("health", {})
    source = spec.get("source", {})
    destination = spec.get("destination", {})
    operation = status_data.get("operationState", {})
    automated = spec.get("syncPolicy", {}).get("automated") or {}
    history = [
        _history_entry(item, source) for item in status_data.get("history") or []
    ]
    history = sorted(
        history, key=lambda item: item.get("deployedAt") or "", reverse=True
    )
    last_synced = next(
        (item for item in history if item.get("deployedAt") and item.get("revision")),
        None,
    )
    # Argo's status.sync.revision is the compared revision, not a successful deployment.
    return {
        "registered": True,
        "project_id": (metadata.get("labels") or {}).get("opsforge.io/project-id"),
        "owner_id": (metadata.get("labels") or {}).get("opsforge.io/owner-id"),
        "environment": (metadata.get("labels") or {}).get("opsforge.io/environment"),
        "managed_by": (metadata.get("labels") or {}).get(
            "app.kubernetes.io/managed-by"
        ),
        "resource_version": metadata.get("resourceVersion"),
        "app_name": metadata.get("name"),
        "namespace": metadata.get("namespace"),
        "project": spec.get("project"),
        "repo_url": source.get("repoURL"),
        "source_repos": [
            entry.get("repoURL")
            for entry in [source, *(spec.get("sources") or [])]
            if entry.get("repoURL")
        ],
        "path": source.get("path"),
        "target_revision": source.get("targetRevision")
        or settings.GITHUB_DEFAULT_BRANCH,
        "destination_namespace": destination.get("namespace"),
        "destination_server": destination.get("server"),
        "sync_status": sync_status.get("status", "unknown"),
        "health_status": health_status.get("status", "unknown"),
        "current_revision": sync_status.get("revision"),
        "last_sync_time": operation.get("finishedAt") or operation.get("startedAt"),
        "operation_phase": operation.get("phase"),
        "operation_active": bool(data.get("operation"))
        or operation.get("phase") in ACTIVE_PHASES,
        "operation_revision": (operation.get("syncResult") or {}).get("revision"),
        "last_synced_revision": last_synced["revision"] if last_synced else None,
        "failure_reason": operation_failure(status_data),
        "single_source": bool(source) and not bool(spec.get("sources")),
        "rollback_enabled": settings.GITOPS_ROLLBACK_ENABLED,
        "auto_sync": bool(automated),
        "prune": bool(automated.get("prune")),
        "self_heal": bool(automated.get("selfHeal")),
        "message": "Argo CD application loaded",
        "resources": [
            {
                "kind": item.get("kind"),
                "name": item.get("name"),
                "namespace": item.get("namespace"),
                "sync_status": item.get("status"),
                "health_status": (item.get("health") or {}).get("status"),
            }
            for item in status_data.get("resources") or []
            if item.get("namespace") == destination.get("namespace")
            and item.get("namespace")
        ],
        "history": history,
    }


def _base_status(
    project: Project, message: str = "Application status unavailable"
) -> dict:
    name = app_name(project)
    namespace = _destination_namespace(project)
    return {
        "registered": False,
        "scope_type": "isolated" if is_isolated_project(project) else "legacy",
        "provisioning_enabled": settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED,
        "sync_status": "not_connected",
        "health_status": "unknown",
        "current_revision": None,
        "target_revision": settings.GITHUB_DEFAULT_BRANCH,
        "app_name": name,
        "namespace": namespace,
        "destination_namespace": namespace,
        "repo_url": project.github_repo_url or project.gitops_repo_url,
        "path": None,
        "last_sync_time": None,
        "operation_phase": None,
        "operation_active": False,
        "operation_revision": None,
        "last_synced_revision": None,
        "failure_reason": None,
        "rollback_enabled": settings.GITOPS_ROLLBACK_ENABLED,
        "message": message,
        "auto_sync": settings.ARGOCD_AUTO_SYNC,
        "prune": settings.ARGOCD_PRUNE,
        "self_heal": settings.ARGOCD_SELF_HEAL,
        "history": [],
        "resources": [],
    }


def _repo_url_for_project(project: Project) -> str:
    repo = settings.GITHUB_PROJECT_REPO_FORMAT.replace("{project-name}", project.name)
    return (
        project.github_repo_url
        or f"https://github.com/{settings.GITHUB_USERNAME}/{repo}"
    )


def _destination_namespace(project: Project) -> str:
    return user_app_namespace(
        getattr(project.environment, "value", project.environment), project.namespace
    )


def application_belongs_to_project(application: dict, project: Project) -> bool:
    """Shared namespaces and application names are not ownership boundaries."""
    matches = (
        application.get("project_id") == str(project.id)
        and application.get("app_name") == app_name(project)
        and application.get("destination_namespace") == _destination_namespace(project)
    )
    if is_isolated_project(project):
        labels = project_labels(project)
        return bool(
            matches
            and project.github_repo_url
            and application.get("owner_id") == labels["opsforge.io/owner-id"]
            and application.get("environment") == labels["opsforge.io/environment"]
            and application.get("managed_by") == "opsforge"
            and application.get("project") == app_name(project)
            and application.get("destination_server") == LOCAL_CLUSTER
            and application.get("repo_url") == project.github_repo_url
        )
    return matches


def _require_owned_application(application: dict | None, project: Project) -> dict:
    if not application:
        raise HTTPException(404, APPLICATION_NOT_FOUND)
    if not application_belongs_to_project(application, project):
        raise HTTPException(409, "Application ownership could not be verified")
    return application


def isolated_app_project_manifest(
    project: Project, repo_url: str | None = None
) -> dict:
    if not is_isolated_project(project):
        raise HTTPException(409, "Project does not have an isolated deployment target")
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "AppProject",
        "metadata": {
            "name": app_name(project),
            "namespace": settings.ARGOCD_NAMESPACE,
            "labels": project_labels(project),
        },
        "spec": {
            "description": "OpsForge isolated project deployment scope",
            "sourceRepos": [repo_url or _repo_url_for_project(project)],
            "destinations": [{"server": LOCAL_CLUSTER, "namespace": project.namespace}],
            "clusterResourceWhitelist": [],
            "namespaceResourceWhitelist": [
                {"group": group, "kind": kind} for group, kind in ALLOWED_TENANT_KINDS
            ],
        },
    }


def application_manifest(
    project: Project, path: str = "k8s", repo_url: str | None = None
) -> dict:
    name = app_name(project)
    isolated = is_isolated_project(project)
    tenant_project = name if isolated else settings.ARGOCD_TENANT_PROJECT
    source = {
        "repoURL": repo_url or _repo_url_for_project(project),
        "targetRevision": settings.GITHUB_DEFAULT_BRANCH,
        "path": path,
    }
    sync_policy: dict = {
        "automated": {
            "prune": settings.ARGOCD_PRUNE,
            "selfHeal": settings.ARGOCD_SELF_HEAL,
        }
    }
    if isolated:
        # Only the platform may provision and label the isolated namespace.
        if path == "k8s":
            source["directory"] = {"exclude": "namespace.yaml"}
    elif tenant_project != "default":
        # A tenant project admits no cluster-scoped resources, so Argo CD creates the
        # namespace itself. The generated k8s folder also holds a Namespace manifest.
        sync_policy["syncOptions"] = ["CreateNamespace=true"]
        if path.strip("/") == "k8s":
            source["directory"] = {"exclude": "namespace.yaml"}
    return {
        "apiVersion": "argoproj.io/v1alpha1",
        "kind": "Application",
        "metadata": {
            "name": name,
            "namespace": settings.ARGOCD_NAMESPACE,
            "labels": project_labels(project)
            if isolated
            else {
                "app.kubernetes.io/managed-by": "opsforge",
                "opsforge.io/project-id": str(project.id),
            },
        },
        "spec": {
            "project": tenant_project,
            "source": source,
            "destination": {
                "server": LOCAL_CLUSTER,
                "namespace": _destination_namespace(project),
            },
            "syncPolicy": sync_policy,
        },
    }


def _create_app_project(api, params: dict, name: str, manifest: dict) -> dict:
    try:
        return api.create_namespaced_custom_object(**params, body=manifest)
    except ApiException as exc:
        if exc.status != 409:
            raise HTTPException(502, "Project Argo CD scope creation failed") from exc
    try:
        return api.get_namespaced_custom_object(**params, name=name)
    except ApiException as exc:
        raise HTTPException(502, "Project Argo CD scope verification failed") from exc


def _ensure_isolated_app_project(
    api, project: Project, *, create: bool = False
) -> None:
    manifest = isolated_app_project_manifest(project)
    params = {
        "group": ARGO_GROUP,
        "version": "v1alpha1",
        "namespace": settings.ARGOCD_NAMESPACE,
        "plural": "appprojects",
    }
    name = app_name(project)
    try:
        actual = api.get_namespaced_custom_object(**params, name=name)
    except ApiException as exc:
        if exc.status != 404 or not create:
            raise HTTPException(
                502 if exc.status != 404 else 409, "Project Argo CD scope unavailable"
            ) from exc
        actual = _create_app_project(api, params, name, manifest)
    labels = actual.get("metadata", {}).get("labels") or {}
    if actual.get("spec") != manifest["spec"] or any(
        labels.get(key) != value for key, value in project_labels(project).items()
    ):
        raise HTTPException(409, "Project Argo CD scope could not be verified")


def _get_application_from_kubernetes(name: str) -> dict | None:
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    try:
        data = api.get_namespaced_custom_object(
            group=ARGO_GROUP,
            version="v1alpha1",
            namespace=settings.ARGOCD_NAMESPACE,
            plural="applications",
            name=name,
        )
        return _application_from_crd(data)
    except ApiException as exc:
        if exc.status == 404:
            return None
        raise HTTPException(502, GITOPS_FAILURE) from exc


def _registered_ids(
    db: Session,
    project_ids: list[int] | Select,
    refused: tuple[str, ...] = UNREGISTERED,
) -> set[int]:
    registrations = select(GitOpsOperation.project_id).where(
        GitOpsOperation.project_id.in_(project_ids),
        GitOpsOperation.kind == "registration",
        GitOpsOperation.status.not_in(refused),
    )
    return set(db.scalars(registrations.distinct()))


def can_deploy(db: Session, owner_id: int) -> bool:
    """Whether this person can deploy new projects here, or one from before."""
    own = select(Project.id).where(Project.owner_id == owner_id)
    return settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED or bool(
        _registered_ids(db, own)
    )


def deployable_ids(db: Session, project_ids: list[int]) -> set[int]:
    """The projects that can be deployed here.

    While new deployments are switched off, those are only the ones from before.
    """
    if settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED:
        return set(project_ids)
    return _registered_ids(db, project_ids)


def runs_here(db: Session, project: Project) -> bool:
    """Whether it makes sense to ask the cluster of this server about a project."""
    return bool(deployable_ids(db, [project.id]))


def require_unregistered(db: Session, project: Project) -> None:
    """Without its project, nobody could manage or stop a running application."""
    # A registration that was not confirmed may have arrived all the same.
    if not _registered_ids(db, [project.id], refused=("rejected",)):
        return
    release_connection(db)
    try:
        application = _get_application_from_kubernetes(app_name(project))
    except HTTPException:
        # A server where nothing can be deployed may have no access to a cluster.
        if settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED:
            raise
        return
    if application:
        raise HTTPException(409, "Application is still registered")


def list_applications_from_kubernetes() -> list[dict]:
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    data = api.list_namespaced_custom_object(
        group=ARGO_GROUP,
        version="v1alpha1",
        namespace=settings.ARGOCD_NAMESPACE,
        plural="applications",
    )
    apps = [_application_from_crd(item) for item in data.get("items", [])]
    return sorted(apps, key=lambda app: app.get("app_name") or "")


def create_or_update_application(project: Project, path: str = "k8s") -> dict:
    name = app_name(project)
    manifest = application_manifest(project, path)
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    if is_isolated_project(project):
        ensure_project_namespace(project)
        _ensure_isolated_app_project(api, project, create=True)
    try:
        api.create_namespaced_custom_object(
            group=ARGO_GROUP,
            version="v1alpha1",
            namespace=settings.ARGOCD_NAMESPACE,
            plural="applications",
            body=manifest,
        )
        status_value = "created"
    except ApiException as exc:
        if exc.status != 409:
            raise HTTPException(502, GITOPS_FAILURE) from exc
        # Never claim or overwrite an existing application by name alone.
        existing = _require_owned_application(
            _get_application_from_kubernetes(name), project
        )
        if not existing.get("resource_version"):
            raise HTTPException(409, "Application version could not be verified")
        manifest["metadata"]["resourceVersion"] = existing["resource_version"]
        try:
            api.patch_namespaced_custom_object(
                group=ARGO_GROUP,
                version="v1alpha1",
                namespace=settings.ARGOCD_NAMESPACE,
                plural="applications",
                name=name,
                body=manifest,
            )
        except ApiException as patch_error:
            if patch_error.status == 409:
                raise HTTPException(
                    409, "Application changed; retry registration"
                ) from patch_error
            raise HTTPException(502, GITOPS_FAILURE) from patch_error
        status_value = "updated"
    return {
        "status": status_value,
        "app_name": name,
        "repo_url": manifest["spec"]["source"]["repoURL"],
        "path": manifest["spec"]["source"]["path"],
        "namespace": manifest["spec"]["destination"]["namespace"],
        "manifest": yaml.safe_dump(manifest, sort_keys=False),
        "message": f"Argo CD application {name} {status_value}",
    }


async def list_applications() -> dict:
    if configured():
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{settings.ARGOCD_SERVER}/api/v1/applications",
                    headers={"Authorization": f"Bearer {settings.ARGOCD_TOKEN}"},
                )
            if resp.status_code == 200:
                items = resp.json().get("items", [])
                return {
                    "mode": "argocd_api",
                    "items": [_application_from_crd(item) for item in items],
                    "error": None,
                }
        except Exception as exc:
            log_failure("Argo API fallback", exc)
            fallback_error = "GITOPS_FALLBACK"
        else:
            fallback_error = "GITOPS_FALLBACK"
            logging.getLogger(__name__).warning(
                "Argo API returned %s", resp.status_code
            )
    else:
        fallback_error = None
    try:
        return {
            "mode": "kubernetes_crd",
            "items": await run_in_threadpool(list_applications_from_kubernetes),
            "error": fallback_error,
        }
    except ApiException as exc:
        raise HTTPException(502, GITOPS_FAILURE) from exc


async def status(project: Project) -> dict:
    name = app_name(project)
    base = _base_status(project)
    if configured():
        try:
            async with httpx.AsyncClient(timeout=20) as client:
                resp = await client.get(
                    f"{settings.ARGOCD_SERVER}/api/v1/applications/{quote(name, safe='')}",
                    headers={"Authorization": f"Bearer {settings.ARGOCD_TOKEN}"},
                )
            application = (
                _application_from_crd(resp.json()) if resp.status_code == 200 else None
            )
        except (httpx.HTTPError, ValueError) as exc:
            log_failure("Argo status API fallback", exc)
            application = None
        if application is not None:
            _require_owned_application(application, project)
            return {
                **base,
                **application,
                "mode": "argocd_api",
                "message": "Argo CD status loaded from API",
            }
    app = await run_in_threadpool(_get_application_from_kubernetes, name)
    if app:
        _require_owned_application(app, project)
        return {
            **base,
            **app,
            "mode": "kubernetes_crd",
            "message": "Argo CD status loaded from Kubernetes",
        }
    base["sync_status"] = "pending"
    base["message"] = "Argo CD application is not available yet"
    return base


def _accepted_revision(response: httpx.Response) -> str | None:
    """The commit Argo CD resolved for the sync operation it accepted."""
    try:
        return response.json()["operation"]["sync"]["revision"]
    except (KeyError, TypeError, ValueError):
        return None


def _require_syncable(
    project: Project, application: dict, require_failed: bool, revision: str | None
) -> None:
    if not application.get("registered"):
        raise HTTPException(404, APPLICATION_NOT_FOUND)
    if application.get("operation_active"):
        raise HTTPException(409, "A GitOps operation is already in progress")
    if revision is not None and (
        not application.get("single_source")
        or application.get("current_revision") != revision
    ):
        raise HTTPException(
            409, "Reviewed Git revision changed; refresh before syncing"
        )
    if require_failed and (
        not is_isolated_project(project)
        or application.get("operation_phase") not in FAILED_PHASES
    ):
        raise HTTPException(
            409, "No failed isolated GitOps operation is available to retry"
        )


def _verify_isolated_target(project: Project) -> None:
    verify_project_namespace(project)
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    _ensure_isolated_app_project(api, project)


async def sync(
    project: Project, *, require_failed: bool = False, revision: str | None = None
) -> dict:
    if not configured():
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    application = await status(project)
    _require_syncable(project, application, require_failed, revision)
    if is_isolated_project(project):
        await run_in_threadpool(_verify_isolated_target, project)
    # Argo CD refuses a pinned revision while auto-sync is on: it resolves the
    # tracked branch itself and reports the commit it started.
    pinned = revision is not None and not application.get("auto_sync")
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{settings.ARGOCD_SERVER}/api/v1/applications/{quote(app_name(project), safe='')}/sync",
                headers={"Authorization": f"Bearer {settings.ARGOCD_TOKEN}"},
                # Always send JSON: Argo CD answers 415 to any other content type.
                json={"revision": revision} if pinned else {},
            )
    except httpx.HTTPError as exc:
        log_failure("Argo sync request failed", exc)
        raise HTTPException(502, GITOPS_FAILURE) from exc
    if resp.status_code not in (200, 202):
        logging.getLogger(__name__).warning("Argo sync returned %s", resp.status_code)
        raise HTTPException(502, "GitOps sync failed")
    return {
        "status": "pending",
        "app_name": app_name(project),
        "revision": _accepted_revision(resp) or revision,
        "message": "Sync requested",
    }


def refresh(project: Project) -> dict:
    name = app_name(project)
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    existing = _require_owned_application(
        _get_application_from_kubernetes(name), project
    )
    if is_isolated_project(project):
        verify_project_namespace(project)
        _ensure_isolated_app_project(api, project)
    if not existing.get("resource_version"):
        raise HTTPException(409, "Application version could not be verified")
    try:
        api.patch_namespaced_custom_object(
            group=ARGO_GROUP,
            version="v1alpha1",
            namespace=settings.ARGOCD_NAMESPACE,
            plural="applications",
            name=name,
            body={
                "metadata": {
                    "resourceVersion": existing["resource_version"],
                    "annotations": {"argocd.argoproj.io/refresh": "hard"},
                }
            },
        )
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(404, APPLICATION_NOT_FOUND) from exc
        if exc.status == 409:
            raise HTTPException(409, "Application changed; retry refresh") from exc
        raise HTTPException(502, GITOPS_FAILURE) from exc
    return {
        "status": "pending",
        "app_name": name,
        "message": "Argo CD refresh requested through Kubernetes",
    }


async def retry(project: Project) -> dict:
    """Retry reconciliation of the latest desired Git state, never an arbitrary revision."""
    return await sync(project, require_failed=True)


async def history(project: Project) -> list[dict]:
    app = await status(project)
    entries = [
        {
            "revision": item["revision"],
            "deployed_at": item["deployedAt"],
            "status": "synced",
            "rollback_candidate": bool(
                item.get("rollback_candidate")
                and app.get("single_source")
                and item["revision"] != app.get("current_revision")
            ),
        }
        for item in app.get("history", [])
        if item.get("revision") and item.get("deployedAt")
    ]
    # Argo retains successful sync history, not every attempt. Include its latest
    # failed/running operation separately without inventing historical failures.
    phase = app.get("operation_phase")
    if phase in FAILED_PHASES | ACTIVE_PHASES:
        entries.insert(
            0,
            {
                "revision": app.get("operation_revision"),
                "deployed_at": app.get("last_sync_time"),
                "status": phase.lower(),
                "rollback_candidate": False,
            },
        )
    return entries
