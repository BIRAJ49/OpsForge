"""Projects without a template get a clear answer instead of files that cannot work."""

import io
import json
import zipfile

import pytest

from app.models.project_analysis import ProjectAnalysis
from app.services.devops_recommendation_service import build_recommendations
from app.services.generate_from_analysis_service import (
    generate_from_analysis,
    require_template,
)
from app.services.project_analyzer_service import _only_with_template
from app.services.unsupported_stack_service import NOTHING_FOUND, NoTemplateError
from app.tests.sample_repositories import analyze, example_project, generate

VITE = json.dumps({"scripts": {"build": "vite build"}, "dependencies": {"vite": "^7"}})
LARAVEL = {"composer.json": "{}", "package.json": VITE, "public/index.php": "<?php\n"}


def message(name: str) -> str:
    return f"OpsForge has no template for {name} yet."


def packages(**dependencies: str) -> str:
    return json.dumps({"dependencies": dependencies})


@pytest.mark.parametrize(
    ("files", "part", "text"),
    [
        (LARAVEL, "backend", message("PHP")),
        (
            {"Gemfile": "gem 'rails'\n", "package.json": VITE},
            "backend",
            message("Ruby"),
        ),
        ({"Shop.csproj": "<Project />\n"}, "backend", message(".NET")),
        ({"Cargo.toml": "[package]\n"}, "backend", message("Rust")),
        ({"mix.exs": ""}, "backend", message("Elixir")),
        (
            {"package.json": json.dumps({"devDependencies": {"@sveltejs/kit": "^2"}})},
            "frontend",
            message("SvelteKit"),
        ),
        ({"package.json": packages(nuxt="^3")}, "frontend", message("Nuxt")),
        ({"package.json": packages(fastify="^5")}, "backend", message("Fastify")),
        ({"requirements.txt": "streamlit\n"}, "backend", message("Streamlit")),
        (
            {"package.json": packages(lodash="^4")},
            "backend",
            message("this kind of Node.js app"),
        ),
        (
            {"main.py": "print(1)\n"},
            "backend",
            message("this kind of Python app"),
        ),
        ({"index.html": "<p>hi</p>\n"}, "frontend", message("plain HTML sites")),
        ({"Gemfile": "gem 'jekyll'\n"}, "backend", NOTHING_FOUND),
    ],
)
def test_project_without_a_template_gets_no_files(tmp_path, files, part, text):
    analysis = analyze(tmp_path, files)
    details = analysis.analysis_json
    assert details["without_template"] == {part: text}
    assert generate(analysis) == {}
    assert details["recommended_next_steps"] == []
    assert analysis.recommended_deployment_strategy is None
    with pytest.raises(NoTemplateError) as refused:
        generate_from_analysis(None, example_project(), analysis)
    assert str(refused.value) == text


def test_supported_part_of_a_mixed_repository_gets_its_files(tmp_path):
    analysis = analyze(tmp_path, {"web/package.json": VITE, "api/composer.json": "{}"})
    files = generate(analysis)
    assert analysis.detected_stack == ["Frontend", "Vite", "PHP"]
    assert "web/Dockerfile" in files
    assert "api/Dockerfile" not in files
    assert "k8s/backend-deployment.yaml" not in files
    assert f"- {message('PHP')}\n" in files["README.md"]


def test_backend_with_an_unsupported_frontend_gets_its_files(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "web/package.json": packages(nuxt="^3"),
            "api/requirements.txt": "fastapi\nuvicorn\n",
        },
    )
    assert analysis.analysis_json["without_template"] == {"frontend": message("Nuxt")}
    assert "api/Dockerfile" in generate(analysis)


def test_supported_projects_have_no_message(tmp_path):
    analysis = analyze(tmp_path, {"requirements.txt": "fastapi\nuvicorn\n"})
    assert analysis.analysis_json["without_template"] == {}


@pytest.mark.parametrize(
    ("framework", "possible"), [("Laravel", False), ("", False), ("Express", True)]
)
def test_backend_added_by_hand_needs_a_known_framework(tmp_path, framework, possible):
    analysis = analyze(tmp_path, LARAVEL)
    backend = {"enabled": True, "framework": framework, "root": "api"}
    files = generate(analysis, {"project_profile": {"backend": backend}})
    assert ("api/Dockerfile" in files) is possible


def test_ai_cannot_add_a_part_without_a_template():
    profile = {"backend": {"enabled": True, "port": 80}, "frontend": {"enabled": True}}
    assert _only_with_template(profile, {"backend": message("PHP")}) == {
        "backend": {"enabled": False, "port": 80},
        "frontend": {"enabled": True},
    }


def test_older_analysis_without_any_app_is_refused():
    analysis = ProjectAnalysis(analysis_json={"project_profile": {}})
    with pytest.raises(NoTemplateError) as refused:
        require_template(analysis)
    assert str(refused.value) == NOTHING_FOUND


def test_unknown_project_without_a_message_keeps_its_warning():
    warnings = build_recommendations({"detected_project_type": "unknown"})
    assert "Project type could not be detected" in warnings["security_warnings"][0]


def test_server_refuses_to_write_files(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as content:
        for name, text in LARAVEL.items():
            content.writestr(name, text)
    uploaded = client.post(
        "/api/projects/upload",
        headers=headers,
        data={
            "project_name": "Laravel shop",
            "environment": "dev",
            "deployment_type": "gitops",
            "upload_type": "zip",
        },
        files={"file": ("app.zip", archive.getvalue(), "application/zip")},
    )
    base = f"/api/projects/{uploaded.json()['data']['project']['id']}"
    options = client.get(f"{base}/analysis/generate/options", headers=headers)
    assert options.json()["data"] == []
    answers = [
        client.post(f"{base}/generate-from-analysis", headers=headers),
        client.post(f"{base}/generate", headers=headers),
        client.get(f"{base}/result", headers=headers),
        client.get(f"{base}/download/zip", headers=headers),
    ]
    assert [answer.status_code for answer in answers] == [409] * 4
    assert {answer.json()["error_code"] for answer in answers} == {
        "STACK_NOT_SUPPORTED"
    }
    assert answers[0].json()["message"] == message("PHP")
