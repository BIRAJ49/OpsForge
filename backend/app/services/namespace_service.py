"""Server-owned project deployment scopes and explicitly gated provisioning."""

import re
from uuid import uuid4

from fastapi import HTTPException
from kubernetes import client
from kubernetes.client import ApiException

from app.core.config import settings
from app.services.cluster_client import cluster_client

PLATFORM_NAMESPACE = "opsforge-system"
# deploy/k8s/projects/project-limits.yaml
PROJECT_LIMITS_POLICY = "opsforge-project-limits"
NAMESPACE_NAME_LABEL = "kubernetes.io/metadata.name"
LEGACY_ISOLATION_REQUIRED = "Legacy project requires an isolated deployment target"
PROJECT_NAMESPACE_PATTERN = re.compile(
    r"opsforge-tenant-[a-f0-9]{32}-(dev|staging|prod)"
)


def environment_value(environment) -> str:
    return str(getattr(environment, "value", environment) or "").lower()


def new_project_namespace(environment) -> str:
    env = environment_value(environment)
    if env not in {"dev", "staging", "prod"}:
        raise ValueError("Unsupported environment")
    return f"opsforge-tenant-{uuid4().hex}-{env}"


def is_project_namespace(namespace: str | None, environment=None) -> bool:
    match = PROJECT_NAMESPACE_PATTERN.fullmatch(namespace or "")
    return bool(
        match
        and (environment is None or match.group(1) == environment_value(environment))
    )


def is_isolated_project(project) -> bool:
    return is_project_namespace(
        getattr(project, "namespace", None), getattr(project, "environment", None)
    )


def user_app_namespace(
    environment: str | None = None, stored_namespace: str | None = None
) -> str:
    env = environment_value(environment)
    if is_project_namespace(stored_namespace):
        if not is_project_namespace(stored_namespace, env):
            raise HTTPException(
                409, "Project environment does not match its dedicated namespace"
            )
        return stored_namespace
    if env == "prod":
        return settings.KUBERNETES_PRODUCTION_NAMESPACE
    if stored_namespace and stored_namespace != PLATFORM_NAMESPACE:
        return stored_namespace
    return (
        settings.KUBERNETES_DEFAULT_NAMESPACE
        if settings.KUBERNETES_DEFAULT_NAMESPACE != PLATFORM_NAMESPACE
        else "opsforge"
    )


def project_labels(project) -> dict[str, str]:
    return {
        "app.kubernetes.io/managed-by": "opsforge",
        "opsforge.io/project-id": str(project.id),
        "opsforge.io/owner-id": str(project.owner_id),
        "opsforge.io/environment": environment_value(project.environment),
    }


def namespace_manifest(project) -> dict:
    if not is_isolated_project(project):
        raise HTTPException(409, LEGACY_ISOLATION_REQUIRED)
    return {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {
            "name": project.namespace,
            "labels": {
                **project_labels(project),
                "pod-security.kubernetes.io/enforce": "baseline",
                "pod-security.kubernetes.io/warn": "restricted",
                "pod-security.kubernetes.io/audit": "restricted",
            },
        },
    }


def network_policy_manifest(project) -> dict:
    # Default isolation: same namespace, DNS, ingress and monitoring only.
    # External egress requires an operator-managed exception.
    return {
        "apiVersion": "networking.k8s.io/v1",
        "kind": "NetworkPolicy",
        "metadata": {
            "name": "opsforge-tenant-isolation",
            "namespace": project.namespace,
            "labels": project_labels(project),
        },
        "spec": {
            "podSelector": {},
            "policyTypes": ["Ingress", "Egress"],
            "ingress": [
                {
                    "from": [
                        {"podSelector": {}},
                        {
                            "namespaceSelector": {
                                "matchLabels": {
                                    NAMESPACE_NAME_LABEL: settings.PROJECT_INGRESS_NAMESPACE
                                }
                            }
                        },
                        {
                            "namespaceSelector": {
                                "matchLabels": {NAMESPACE_NAME_LABEL: "monitoring"}
                            }
                        },
                    ]
                }
            ],
            "egress": [
                {"to": [{"podSelector": {}}]},
                {
                    "to": [
                        {
                            "namespaceSelector": {
                                "matchLabels": {NAMESPACE_NAME_LABEL: "kube-system"}
                            }
                        }
                    ],
                    "ports": [
                        {"protocol": "UDP", "port": 53},
                        {"protocol": "TCP", "port": 53},
                    ],
                },
            ],
        },
    }


def _resource_manifests(project) -> tuple[dict, dict]:
    quota = settings.PROJECT_NAMESPACE_QUOTA
    limits = settings.PROJECT_CONTAINER_LIMITS
    required = {
        "pods",
        "requests.cpu",
        "requests.memory",
        "limits.cpu",
        "limits.memory",
        "requests.storage",
        "persistentvolumeclaims",
        "limits.ephemeral-storage",
    }
    if not required.issubset(quota) or not all(
        set(limits.get(key, {})) >= {"cpu", "memory", "ephemeral-storage"}
        for key in ("default", "defaultRequest")
    ):
        raise HTTPException(
            503,
            "Project resource quotas and container defaults require operator configuration",
        )
    metadata = {
        "name": "opsforge-tenant-resources",
        "namespace": project.namespace,
        "labels": project_labels(project),
    }
    return (
        {
            "apiVersion": "v1",
            "kind": "ResourceQuota",
            "metadata": metadata,
            "spec": {"hard": quota},
        },
        {
            "apiVersion": "v1",
            "kind": "LimitRange",
            "metadata": metadata,
            "spec": {"limits": [{"type": "Container", **limits}]},
        },
    )


def _cluster_apis():
    from app.services.kubernetes_service import kubernetes_service

    if not kubernetes_service._load_config():
        raise HTTPException(503, "Cluster unavailable")
    return kubernetes_service.core, kubernetes_service.networking


def _serialize(value) -> dict:
    return (
        value
        if isinstance(value, dict)
        else client.ApiClient().sanitize_for_serialization(value)
    )


def _verify_namespace(project, namespace) -> None:
    data = _serialize(namespace)
    labels = data.get("metadata", {}).get("labels") or {}
    expected = namespace_manifest(project)["metadata"]["labels"]
    if data.get("metadata", {}).get("name") != project.namespace or any(
        labels.get(key) != value for key, value in expected.items()
    ):
        raise HTTPException(
            409, "Project namespace ownership or security labels could not be verified"
        )
    if (
        data.get("metadata", {}).get("deletionTimestamp")
        or (data.get("status") or {}).get("phase") == "Terminating"
    ):
        raise HTTPException(409, "Project namespace is terminating")


def verify_project_namespace(project, *, request_timeout=None) -> str:
    """Read-only proof of ownership before using namespace-scoped operations."""
    if not is_isolated_project(project):
        raise HTTPException(409, "Project does not have an isolated deployment target")
    core, _ = _cluster_apis()
    try:
        options = (
            {} if request_timeout is None else {"_request_timeout": request_timeout}
        )
        _verify_namespace(project, core.read_namespace(project.namespace, **options))
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(
                409, "Project namespace has not been provisioned"
            ) from exc
        raise HTTPException(502, "Project namespace verification failed") from exc
    return project.namespace


def _read_or_create(read, create, manifest: dict):
    """Never replace a pre-existing object or claim it by name."""
    try:
        return read()
    except ApiException as exc:
        if exc.status != 404:
            raise
    try:
        return create(manifest)
    except ApiException as exc:
        if exc.status != 409:
            raise
        return read()


def _verify_resource(project, actual, manifest: dict) -> None:
    data = _serialize(actual)
    labels = data.get("metadata", {}).get("labels") or {}
    if data.get("spec") != manifest["spec"] or any(
        labels.get(key) != value for key, value in project_labels(project).items()
    ):
        raise HTTPException(409, "Project isolation policy could not be verified")


def _require_network_policy(project, networking, policy: dict) -> None:
    """Only a trusted platform operator may install the baseline policy."""
    try:
        actual = networking.read_namespaced_network_policy(
            policy["metadata"]["name"], project.namespace
        )
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(
                409, "Project network policy requires operator provisioning"
            ) from exc
        raise
    _verify_resource(project, actual, policy)


def _require_project_limits(admission) -> None:
    """Project namespaces may only use their own hosts, and Kubernetes has to enforce it."""
    try:
        policy = _serialize(
            admission.read_validating_admission_policy(PROJECT_LIMITS_POLICY)
        )
        binding = _serialize(
            admission.read_validating_admission_policy_binding(PROJECT_LIMITS_POLICY)
        )
    except ApiException as exc:
        if exc.status == 404:
            raise HTTPException(
                409, "Project limits policy requires operator provisioning"
            ) from exc
        raise
    if policy["spec"].get("failurePolicy") != "Fail" or binding["spec"] != {
        "policyName": PROJECT_LIMITS_POLICY,
        "validationActions": ["Deny"],
    }:
        raise HTTPException(409, "Project limits policy could not be verified")


def _ensure_resource(project, desired, read, create) -> None:
    actual = _read_or_create(
        lambda: read(desired["metadata"]["name"], project.namespace),
        lambda body: create(project.namespace, body=body),
        desired,
    )
    _verify_resource(project, actual, desired)


def ensure_project_namespace(project) -> str:
    """Provision only an explicitly registered, server-owned dedicated namespace."""
    if not settings.PROJECT_NAMESPACE_PROVISIONING_ENABLED:
        raise HTTPException(
            503, "Project namespace provisioning is disabled pending platform approval"
        )
    manifest = namespace_manifest(project)
    quota, limit_range = _resource_manifests(project)
    policy = network_policy_manifest(project)
    core, networking = _cluster_apis()
    target = project.namespace
    try:
        _require_project_limits(client.AdmissionregistrationV1Api(cluster_client()))
        namespace = _read_or_create(
            lambda: core.read_namespace(target),
            lambda body: core.create_namespace(body=body),
            manifest,
        )
        _verify_namespace(project, namespace)

        _require_network_policy(project, networking, policy)
        for desired, read, create in (
            (
                quota,
                core.read_namespaced_resource_quota,
                core.create_namespaced_resource_quota,
            ),
            (
                limit_range,
                core.read_namespaced_limit_range,
                core.create_namespaced_limit_range,
            ),
        ):
            _ensure_resource(project, desired, read, create)
    except ApiException as exc:
        raise HTTPException(502, "Project namespace provisioning failed") from exc
    return target
