from types import SimpleNamespace

import yaml

from app.services.generator_service import build_files

PROJECT = SimpleNamespace(
    name="example", environment=SimpleNamespace(value="dev"), namespace="example"
)


def _starter_pod(files: dict[str, str], path: str) -> dict:
    return yaml.safe_load(files[path])["spec"]["template"]["spec"]


def test_starter_pods_run_as_the_user_of_the_starter_images():
    files = {item["file_path"]: item["content"] for item in build_files(PROJECT)}
    assert "USER app" in files["backend/Dockerfile"]
    assert "USER 10001" in files["frontend/Dockerfile"]
    for role in ("backend", "frontend"):
        pod = _starter_pod(files, f"k8s/{role}-deployment.yaml")
        assert pod["securityContext"]["runAsUser"] == 10001
    assert "runAsUser: 10001" in files["helm/templates/deployment.yaml"]
    service = yaml.safe_load(files["k8s/frontend-service.yaml"])
    assert service["spec"]["ports"] == [{"port": 80, "targetPort": 8080}]


def test_starter_manifests_suit_any_image_without_the_starter_dockerfiles():
    paths = ["k8s/backend-deployment.yaml", "k8s/frontend-deployment.yaml"]
    files = {
        item["file_path"]: item["content"]
        for item in build_files(PROJECT, selected_file_paths=paths)
    }
    for path in paths:
        assert "securityContext" not in files[path]
    container = _starter_pod(files, paths[1])["containers"][0]
    assert container["ports"] == [{"containerPort": 80}]


def test_generated_compose_requires_external_database_credentials():
    generated = {item["file_path"]: item["content"] for item in build_files(PROJECT)}
    compose = generated["docker-compose.yml"]
    assert "${DATABASE_URL:?" in compose
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "POSTGRES_DB: app" in compose
    example = generated[".env.example"]
    assert "# DATABASE_URL\n" in example
    assert "# POSTGRES_PASSWORD\n" in example
    assert "# SECRET_KEY\n" in example

    assert "stringData:" not in generated["k8s/secret.yaml"]
    assert "existingSecret:" in generated["helm/values.yaml"]
    assert ".Values.existingSecret" in generated["helm/templates/deployment.yaml"]
    assert "stringData:" not in generated["helm/templates/secret.yaml"]
