"""The generated autoscaler has to be the only one that sets the backend's pod count."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import yaml

from app.models.generated_file import GeneratedFile
from app.models.project import Environment, Project
from app.services.generate_from_analysis_service import (
    build_analysis_files,
    regenerate_one_file,
)
from app.services.generator_service import build_files
from app.services.manifest_edit_service import scale_workload
from app.tests.test_generator_from_analysis import (
    _analysis,
    _django_repo,
    _fastapi_vite_repo,
    _write,
)

BACKEND = "k8s/backend-deployment.yaml"
AUTOSCALER = "k8s/ingress-hpa.yaml"
STARTER = SimpleNamespace(
    name="shop", environment=SimpleNamespace(value="dev"), namespace="shop"
)


def _files(specs: list[dict[str, str]]) -> dict[str, str]:
    return {spec["file_path"]: spec["content"] for spec in specs}


def _generated(root, options: dict | None = None) -> dict[str, str]:
    project = Project(name="shop", environment=Environment.dev)
    return _files(
        build_analysis_files(project, _analysis(root), options or {}, "BIRAJ49")
    )


def _spec(files: dict[str, str], path: str, kind: str) -> dict:
    documents = yaml.safe_load_all(files[path])
    return next(doc["spec"] for doc in documents if doc["kind"] == kind)


def test_only_the_autoscaler_sets_the_backend_pod_count(tmp_path):
    frontend = {"frontend/package.json": '{"dependencies": {"vite": "^7"}}'}
    files = _generated(_write(_django_repo(tmp_path), frontend))

    assert "replicas" not in _spec(files, BACKEND, "Deployment")
    assert _spec(files, "k8s/frontend-deployment.yaml", "Deployment")["replicas"] == 2
    assert _spec(files, AUTOSCALER, "HorizontalPodAutoscaler")["minReplicas"] == 2
    assert "replicas:" not in files["helm/templates/backend-deployment.yaml"]
    assert (
        "minReplicas: {{ .Values.backend.replicaCount }}"
        in files["helm/templates/ingress-hpa.yaml"]
    )


def test_deployments_without_an_autoscaler_keep_their_pod_count(tmp_path):
    # SQLite allows one backend pod, so there is no autoscaler.
    files = _generated(_fastapi_vite_repo(tmp_path))
    assert _spec(files, BACKEND, "Deployment")["replicas"] == 1
    assert _spec(files, "k8s/frontend-deployment.yaml", "Deployment")["replicas"] == 2


def test_backend_keeps_its_pod_count_when_the_autoscaler_is_deselected(tmp_path):
    paths = [BACKEND, "helm/templates/backend-deployment.yaml"]
    paths.append("helm/templates/ingress-hpa.yaml")
    files = _generated(_django_repo(tmp_path), {"selected_file_paths": paths})
    assert _spec(files, BACKEND, "Deployment")["replicas"] == 2
    # The Helm chart still has its autoscaler.
    assert "replicas:" not in files["helm/templates/backend-deployment.yaml"]


def test_regenerated_deployment_fits_the_stored_files(tmp_path):
    analysis = _analysis(_django_repo(tmp_path))

    def regenerate(*stored: str) -> dict:
        project = Project(name="shop", environment=Environment.dev)
        project.generated_files = [
            GeneratedFile(file_path=path, file_type="kubernetes", content="")
            for path in stored
        ]
        file = regenerate_one_file(MagicMock(), project, analysis, BACKEND, "BIRAJ49")
        return yaml.safe_load(file.content)["spec"]

    assert "replicas" not in regenerate(BACKEND, AUTOSCALER)
    assert regenerate(BACKEND)["replicas"] == 2


def test_scaling_a_generated_app_only_changes_its_autoscaler(tmp_path):
    files = _generated(_django_repo(tmp_path))
    manifests = {path: files[path] for path in files if path.startswith("k8s/")}
    namespace = yaml.safe_load(files["k8s/namespace.yaml"])["metadata"]["name"]

    changed = scale_workload(manifests, namespace, "shop-backend", 4)

    assert changed.keys() == {AUTOSCALER}
    assert _spec(changed, AUTOSCALER, "HorizontalPodAutoscaler")["minReplicas"] == 4


def test_starter_backend_leaves_the_pod_count_to_its_autoscaler():
    files = _files(build_files(STARTER))
    assert "replicas" not in _spec(files, BACKEND, "Deployment")
    assert _spec(files, "k8s/hpa.yaml", "HorizontalPodAutoscaler")["minReplicas"] == 2

    files = _files(build_files(STARTER, selected_file_paths=[BACKEND]))
    assert _spec(files, BACKEND, "Deployment")["replicas"] == 2
