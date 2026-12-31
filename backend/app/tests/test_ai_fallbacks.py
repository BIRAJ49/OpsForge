import json
import time
from secrets import token_urlsafe
from unittest.mock import Mock

import httpx
import pytest
import yaml
from app.models.project import Environment, Project
from app.models.project_analysis import ProjectAnalysis
from app.services import ai_service as ai
from app.services.generate_from_analysis_service import build_analysis_files


SPEC = {
    "file_name": "Dockerfile",
    "file_path": "Dockerfile",
    "file_type": "docker",
    "content": "FROM scratch",
}


@pytest.fixture
def configured(monkeypatch):
    monkeypatch.setattr(ai.settings, "AI_ENABLED", True)
    monkeypatch.setattr(ai.settings, "AI_PROVIDER", "openrouter")
    monkeypatch.setattr(ai.settings, "OPENROUTER_API_KEY", "example")
    monkeypatch.setattr(ai, "_openrouter_model_candidates", lambda: ["first", "second"])


def response(value):
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": json.dumps(value)}}]},
        request=httpx.Request("POST", "https://example.invalid"),
    )


@pytest.mark.parametrize(
    "operation,args,payload",
    [
        (
            ai.suggest_kubernetes_fix,
            ({}, {}),
            {"likely_cause": "Example cause", "suggested_fix": "Example fix"},
        ),
        (
            ai.suggest_detailed_kubernetes_fix,
            ({}, {}),
            {"likely_cause": "Example cause", "suggested_fix": "Example fix"},
        ),
        (ai.suggest_project_profile, ({}, {}), {"frontend": {"enabled": True}}),
        (
            ai.suggest_generated_file_content,
            (SPEC, {}, {}),
            {"content": "FROM scratch"},
        ),
    ],
)
def test_model_fallback_and_success(monkeypatch, configured, operation, args, payload):
    monkeypatch.setattr(
        ai.httpx, "post", Mock(side_effect=[httpx.Response(429), response(payload)])
    )
    diagnostics = {}
    assert operation(*args, diagnostics) is not None
    assert diagnostics["attempted"] is True
    assert diagnostics["selected_model"] == "second"
    assert diagnostics["last_error"] is None


def test_unavailable_provider_and_redacted_failures(monkeypatch, configured, caplog):
    diagnostics = {}
    monkeypatch.setattr(ai.settings, "AI_ENABLED", False)
    assert ai.suggest_kubernetes_fix({}, {}, diagnostics) is None
    assert diagnostics["attempted"] is False
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    monkeypatch.setattr(ai.settings, "AI_ENABLED", True)
    monkeypatch.setattr(
        ai.httpx,
        "post",
        Mock(
            side_effect=[
                httpx.ReadTimeout("internal diagnostic"),
                RuntimeError("internal diagnostic"),
            ]
        ),
    )
    assert ai.suggest_project_profile({}, {}, diagnostics) is None
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    assert "internal diagnostic" not in caplog.text


def test_invalid_output_and_text_fallback(monkeypatch, configured):
    monkeypatch.setattr(ai.httpx, "post", Mock(return_value=response({})))
    diagnostics = {}
    assert ai.suggest_generated_file_content(SPEC, {}, {}, diagnostics) is None
    assert diagnostics["last_error"] == ai.AI_UNAVAILABLE
    text = httpx.Response(
        200,
        json={"choices": [{"message": {"content": "Inspect the pod status."}}]},
        request=httpx.Request("POST", "https://example.invalid"),
    )
    monkeypatch.setattr(ai.httpx, "post", Mock(return_value=text))
    assert (
        ai.suggest_kubernetes_fix({}, {}, {})["suggested_fix"]
        == "Inspect the pod status."
    )
    assert ai.suggest_detailed_kubernetes_fix({}, {}, {}) is None


@pytest.fixture
def self_hosted(monkeypatch):
    monkeypatch.setattr(ai.settings, "AI_ENABLED", True)
    monkeypatch.setattr(ai.settings, "AI_PROVIDER", "self_hosted")
    monkeypatch.setattr(ai.settings, "AI_MODEL_BASE_URL", "http://127.0.0.1:8081/v1/")
    monkeypatch.setattr(ai.settings, "AI_MODEL_NAME", "opsforge-sft")
    api_key = token_urlsafe()
    monkeypatch.setattr(ai.settings, "AI_MODEL_API_KEY", api_key)
    return api_key


def test_self_hosted_uses_only_the_configured_model(monkeypatch, self_hosted):
    post = Mock(return_value=response({"frontend": {"enabled": True}}))
    discovery = Mock(side_effect=AssertionError("Unexpected external model discovery"))
    monkeypatch.setattr(ai.httpx, "post", post)
    monkeypatch.setattr(ai.httpx, "get", discovery)

    profile = ai.suggest_project_profile({}, {})

    assert profile["ai_provider"] == "self_hosted"
    assert profile["ai_model"] == "opsforge-sft"
    assert post.call_args.args == ("http://127.0.0.1:8081/v1/chat/completions",)
    assert post.call_args.kwargs["headers"]["Authorization"] == f"Bearer {self_hosted}"
    assert post.call_args.kwargs["json"]["response_format"] == {"type": "json_object"}
    discovery.assert_not_called()


def test_self_hosted_keeps_template_when_resource_identity_changes(
    monkeypatch, self_hosted
):
    namespace = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n"
    incorrectly_changed = (
        "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: demo\n"
    )
    monkeypatch.setattr(
        ai.httpx, "post", Mock(return_value=response({"content": incorrectly_changed}))
    )
    spec = {
        "file_name": "namespace.yaml",
        "file_path": "k8s/namespace.yaml",
        "file_type": "kubernetes",
        "content": namespace,
    }

    assert ai.suggest_generated_file_content(spec, {}, {}) is None


def test_self_hosted_corrects_name_on_single_namespace(monkeypatch, self_hosted):
    namespace = "apiVersion: v1\nkind: Namespace\nmetadata:\n  name: demo\n"
    spec = {
        "file_name": "namespace.yaml",
        "file_path": "k8s/namespace.yaml",
        "file_type": "kubernetes",
        "content": namespace,
    }
    post = Mock(return_value=response({"content": namespace.replace("demo", "other")}))
    monkeypatch.setattr(ai.httpx, "post", post)
    diagnostics = {}
    assert (
        ai.suggest_generated_file_content(spec, {"namespace": "demo"}, {}, diagnostics)
        == spec
    )
    assert diagnostics["namespace_name_corrected"] is True
    assert diagnostics["selected_model"] == "opsforge-sft"

    post.return_value = response(
        {"content": namespace + '  annotations: {prometheus.io/scrape: "true"}\n'}
    )
    diagnostics = {}
    assert (
        ai.suggest_generated_file_content(spec, {"namespace": "demo"}, {}, diagnostics)
        == spec
    )
    assert diagnostics["namespace_metadata_reset"] is True


def test_generated_compose_masks_password_without_breaking_yaml(
    monkeypatch, self_hosted
):
    test_value = token_urlsafe()
    template = (
        "services:\n  database:\n    image: postgres:16\n"
        f'    environment: {{POSTGRES_PASSWORD: "{test_value}", MODE: test}}\n'
    )
    spec = {
        "file_name": "docker-compose.yml",
        "file_path": "docker-compose.yml",
        "file_type": "compose",
        "content": template,
    }
    candidate = template.replace(test_value, token_urlsafe())
    post = Mock(return_value=response({"content": candidate}))
    monkeypatch.setattr(ai.httpx, "post", post)
    result = ai.suggest_generated_file_content(spec, {}, {})
    environment = yaml.safe_load(result["content"])["services"]["database"][
        "environment"
    ]
    assert environment == {
        "POSTGRES_PASSWORD": "replace-with-secure-value",
        "MODE": "test",
    }

    post.return_value = response(
        {"content": candidate + "  redis:\n    image: redis:7\n"}
    )
    assert ai.suggest_generated_file_content(spec, {}, {}) is None

    post.return_value = response(
        {"content": candidate + "    health_check: {path: /health}\n"}
    )
    assert ai.suggest_generated_file_content(spec, {}, {}) is None


def test_postgres_compose_and_example_env_use_an_external_password():
    project = Project(name="orchard-inventory", environment=Environment.dev)
    analysis = ProjectAnalysis(
        detected_stack=["Express"],
        backend_path=".",
        detected_databases=["PostgreSQL"],
        detected_env_vars={"DATABASE_URL": "********"},
        security_warnings=[],
        analysis_json={
            "project_profile": {
                "environment_variables": ["POSTGRES_PASSWORD", "DATABASE_URL"]
            }
        },
    )
    paths = ["docker-compose.yml", ".env.example", "README.md"]
    files = {
        file["file_path"]: file["content"]
        for file in build_analysis_files(
            project, analysis, {"selected_file_paths": paths}
        )
    }
    compose = yaml.safe_load(files["docker-compose.yml"])
    password = "${POSTGRES_PASSWORD:?Set POSTGRES_PASSWORD in .env}"
    postgres = compose["services"]["postgres"]["environment"]
    assert postgres["POSTGRES_PASSWORD"] == password
    assert postgres["POSTGRES_DB"] == "orchard_inventory"
    assert compose["services"]["backend"]["environment"]["DATABASE_URL"] == (
        f"postgresql://postgres:{password}@postgres:5432/orchard_inventory"
    )
    example = [
        line for line in files[".env.example"].splitlines() if not line.startswith("#")
    ]
    assert example == ["POSTGRES_PASSWORD="]
    assert "`POSTGRES_PASSWORD` is required" in files["README.md"]


def test_generated_dockerfile_needs_declared_node_scripts(monkeypatch, self_hosted):
    spec = {
        **SPEC,
        "file_path": "backend/Dockerfile",
        "content": "FROM node:22\nRUN npm ci\nEXPOSE 3000\n",
    }
    analysis = {"node_packages": {"backend": {"scripts": ["start"], "versions": {}}}}
    post = Mock(
        return_value=response({"content": spec["content"] + "RUN npm run build\n"})
    )
    monkeypatch.setattr(ai.httpx, "post", post)
    assert ai.suggest_generated_file_content(spec, {}, analysis) is None

    candidate = 'FROM node:22\nCOPY package*.json .\nRUN npm ci\nEXPOSE 3000\nCMD ["npm", "run", "start"]\n'
    post.return_value = response(
        {"content": candidate.replace("EXPOSE 3000", "EXPOSE 5173")}
    )
    assert ai.suggest_generated_file_content(spec, {}, analysis) is None

    post.return_value = response(
        {"content": candidate.replace("npm ci", "npm install")}
    )
    assert ai.suggest_generated_file_content(spec, {}, analysis) is None

    post.return_value = response({"content": candidate})
    assert ai.suggest_generated_file_content(spec, {}, analysis)[
        "content"
    ] == candidate.replace("package*.json .\n", "package*.json ./\n")


def test_generated_readme_keeps_declared_versions(monkeypatch, self_hosted):
    template = (
        "# Sample\n\n## Declared Node dependencies\n- express 5.1.0 (backend)\n\n"
    )
    spec = {
        "file_name": "README.md",
        "file_path": "README.md",
        "file_type": "docs",
        "content": template,
    }
    post = Mock(
        return_value=response({"content": template + "Built against Express 14.17.0."})
    )
    monkeypatch.setattr(ai.httpx, "post", post)
    assert ai.suggest_generated_file_content(spec, {}, {}) is None

    post.return_value = response(
        {"content": template + "Run the backend with npm start."}
    )
    assert ai.suggest_generated_file_content(spec, {}, {}) is not None


def test_self_hosted_incident_analysis_is_advisory(monkeypatch, self_hosted):
    payload = {
        "likely_cause": "Invalid startup flag",
        "suggested_fix": "Review the application logs",
        "safe_to_execute": True,
    }
    monkeypatch.setattr(ai.httpx, "post", Mock(return_value=response(payload)))

    result = ai.suggest_detailed_kubernetes_fix({}, {})

    assert result["ai_provider"] == "self_hosted"
    assert result["safe_to_execute"] is False


def test_dockerfile_copy_and_semver_helpers():
    assert (
        ai._rewrite_docker_copy_dot("FROM node:22\r\n  add\t/app .\r\nCOPY .\r\n")
        == "FROM node:22\r\n  add\t/app ./\r\nCOPY .\r\n"
    )
    assert ai._semver_tokens(
        "Node 18.0.0. IP 10.0.0.1 rc 1.2.3-rc.1. lead .4.5.6 dash 2.3.4- gap 1..2.3"
    ) == {
        "18.0.0",
        "1.2.3-rc.1",
        "2.3.4",
    }
    assert ai._normalize_kubernetes_file("---\n", "---\n", "k8s/app.yaml", None) is None
    assert (
        ai._normalize_kubernetes_file(
            "apiVersion: [unterminated",
            "apiVersion: v1\nkind: Service\nmetadata:\n  name: demo\n",
            "k8s/app.yaml",
            None,
        )
        is None
    )


def test_generated_file_refinement_stops_at_the_deadline(monkeypatch, configured):
    post = Mock(return_value=response({"content": "FROM scratch"}))
    monkeypatch.setattr(ai.httpx, "post", post)
    diagnostics = {}

    expired = time.monotonic() - 1
    assert ai.suggest_generated_file_content(SPEC, {}, {}, diagnostics, expired) is None
    assert post.call_count == 0
    assert diagnostics["last_error"] == ai.AI_TIME_BUDGET_EXCEEDED

    soon = time.monotonic() + 5
    assert ai.suggest_generated_file_content(SPEC, {}, {}, diagnostics, soon)
    assert post.call_args.kwargs["timeout"] <= 5


@pytest.mark.parametrize(
    "changed",
    [
        None,
        "DATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\nPORT=8001\n",
        "DATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\n",
        "DATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\nPORT=8000\nPORT=8001\n",
        "PORT=8000\nDATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\n",
        "DATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=replace-with-secure-value\nPORT=8000\n",
    ],
)
def test_generated_env_rejects_changed_assignments(changed):
    if changed is None:
        synthetic_password = token_urlsafe()
        changed = (
            f"DATABASE_URL=postgres://test:{synthetic_password}@localhost:5432/demo\n"
            f"POSTGRES_PASSWORD={synthetic_password}\nPORT=5432\n"
        )
    spec = {
        "file_name": ".env.example",
        "file_path": ".env.example",
        "file_type": "env",
        "content": "DATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\nPORT=8000\n",
    }

    assert ai._normalize_generated_file({"content": changed}, spec, {}, {}) is None


def test_generated_env_keeps_original_values_and_comments(monkeypatch, self_hosted):
    spec = {
        "file_name": ".env.example",
        "file_path": ".env.example",
        "file_type": "env",
        "content": "# Operator configuration\nDATABASE_URL=replace-with-secure-value\nPOSTGRES_PASSWORD=\nPORT=8000\n",
    }
    candidate = spec["content"].replace(
        "# Operator configuration", "# Model-generated comment"
    )
    assert ai._normalize_generated_file({"content": candidate}, spec, {}, {}) == spec

    post = Mock()
    monkeypatch.setattr(ai.httpx, "post", post)
    diagnostics = {}
    result = ai.suggest_generated_file_content(spec, {}, {}, diagnostics)

    assert result is None
    assert diagnostics["attempted"] is False
    assert diagnostics["last_error"] is None
    assert diagnostics["skipped_reason"] == "environment_template_preserved"
    post.assert_not_called()
