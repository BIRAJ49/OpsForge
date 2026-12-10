from types import SimpleNamespace

from app.services.generator_service import build_files


def test_generated_compose_requires_external_database_credentials():
    project = SimpleNamespace(
        name="example", environment=SimpleNamespace(value="dev"), namespace="example"
    )
    generated = {item["file_path"]: item["content"] for item in build_files(project)}
    compose = generated["docker-compose.yml"]
    assert "${DATABASE_URL:?" in compose
    assert "${POSTGRES_PASSWORD:?" in compose
    assert "POSTGRES_DB: app" in compose
    example = generated[".env.example"]
    assert "DATABASE_URL=\n" in example
    assert "POSTGRES_PASSWORD=\n" in example
    assert "SECRET_KEY=\n" in example
