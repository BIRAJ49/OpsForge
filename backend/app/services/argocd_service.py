import logging
from urllib.parse import quote

import httpx
import yaml
from kubernetes import client, config
from kubernetes.client import ApiException

from fastapi import HTTPException

from app.core.config import settings
from app.core.logging import log_failure
from app.models.project import Project
from app.services.namespace_service import (
    ensure_project_namespace,
    is_isolated_project,
    project_labels,
    user_app_namespace,
    verify_project_namespace,
)


GITOPS_UNAVAILABLE = "GitOps unavailable"
GITOPS_FAILURE = "GitOps operation failed"
LOCAL_CLUSTER = "https://kubernetes.default.svc"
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
    return client.CustomObjectsApi()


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
        "history": [
            {
                key: item.get(key)
                for key in ("revision", "deployedAt", "deployStartedAt")
            }
            for item in status_data.get("history") or []
        ],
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
        raise HTTPException(404, "Application not found")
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


def _ensure_isolated_app_project(
    api, project: Project, *, create: bool = False
) -> None:
    manifest = isolated_app_project_manifest(project)
    params = {
        "group": "argoproj.io",
        "version": "v1alpha1",
        "namespace": settings.ARGOCD_NAMESPACE,
        "plural": "appprojects",
    }
    try:
        actual = api.get_namespaced_custom_object(**params, name=app_name(project))
    except ApiException as exc:
        if exc.status != 404 or not create:
            raise HTTPException(
                502 if exc.status != 404 else 409, "Project Argo CD scope unavailable"
            ) from exc
        try:
            actual = api.create_namespaced_custom_object(**params, body=manifest)
        except ApiException as create_error:
            if create_error.status != 409:
                raise HTTPException(
                    502, "Project Argo CD scope creation failed"
                ) from create_error
            try:
                actual = api.get_namespaced_custom_object(
                    **params, name=app_name(project)
                )
            except ApiException as read_error:
                raise HTTPException(
                    502, "Project Argo CD scope verification failed"
                ) from read_error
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
            group="argoproj.io",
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


def list_applications_from_kubernetes() -> list[dict]:
    api = _custom_api()
    if not api:
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    data = api.list_namespaced_custom_object(
        group="argoproj.io",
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
            group="argoproj.io",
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
                group="argoproj.io",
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
            "items": list_applications_from_kubernetes(),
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
    app = _get_application_from_kubernetes(name)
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


async def sync(project: Project) -> dict:
    if not configured():
        raise HTTPException(503, GITOPS_UNAVAILABLE)
    application = await status(project)
    if not application.get("registered"):
        raise HTTPException(404, "Application not found")
    if is_isolated_project(project):
        verify_project_namespace(project)
        api = _custom_api()
        if not api:
            raise HTTPException(503, GITOPS_UNAVAILABLE)
        _ensure_isolated_app_project(api, project)
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{settings.ARGOCD_SERVER}/api/v1/applications/{quote(app_name(project), safe='')}/sync",
                headers={"Authorization": f"Bearer {settings.ARGOCD_TOKEN}"},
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
            group="argoproj.io",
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
            raise HTTPException(404, "Application not found") from exc
        if exc.status == 409:
            raise HTTPException(409, "Application changed; retry refresh") from exc
        raise HTTPException(502, GITOPS_FAILURE) from exc
    return {
        "status": "pending",
        "app_name": name,
        "message": "Argo CD refresh requested through Kubernetes",
    }


async def history(project: Project) -> list[dict]:
    app = await status(project)
    if app.get("history"):
        return [
            {
                "revision": item.get("revision")
                or item.get("deployStartedAt")
                or "unknown",
                "deployed_at": item.get("deployedAt") or item.get("deployStartedAt"),
                "status": "deployed",
                "message": item.get("source", {}).get("path")
                or "Argo CD deployment history",
            }
            for item in app["history"]
        ]
    return []
