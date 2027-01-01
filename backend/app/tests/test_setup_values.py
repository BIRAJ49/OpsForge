"""Text of a setup stays in its place in the generated files."""

import pytest
import yaml

from app.services.setup_values import clean_folder, clean_setup
from app.tests.sample_repositories import analyze, generate
from app.tests.test_chatbot_foundation import token_for
from app.tests.test_project_analyzer import _sample_project_zip

WORKFLOW = ".github/workflows/ci-cd.yml"
BREAK = "x\n      - run: echo added"
FULLSTACK = {
    "api/requirements.txt": "fastapi\nuvicorn\n",
    "api/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
    "web/package.json": '{"scripts": {"build": "vite build"}, "dependencies": {"vite": "^7"}}',
}


@pytest.mark.parametrize(
    ("typed", "folder"),
    [
        ("apps/web", "apps/web"),
        (" ./apps//web/ ", "apps/web"),
        ("apps\\web", "apps/web"),
        ("packages/@acme/my app (new)", "packages/@acme/my app (new)"),
        ("dossier-été_2.0", "dossier-été_2.0"),
        ("", "."),
        (".", "."),
        ("../secrets", "."),
        ("a/../b", "."),
        (BREAK, "."),
        ("${{ github.token }}", "."),
        ("a: b", "."),
        ("web #1", "."),
        ("@web", "."),
        ('"web"', "."),
    ],
)
def test_folders(typed, folder):
    assert clean_folder(typed) == folder


def test_only_what_could_leave_its_place_changes():
    commands = {"install_command": 'npm ci && echo "a: b" # c', "port": 80}
    setup = {
        "notes": ["Two parts."],
        "confidence": "high",
        "frontend": {**commands, "build_env": ["VITE_API_URL"]},
        "backend": None,
        "environment_variables": ["SMTP_HOST", "spring.data-url"],
    }
    assert clean_setup(setup) == setup


def test_a_line_break_never_adds_to_a_generated_file(tmp_path):
    analysis = analyze(tmp_path, FULLSTACK)
    before = generate(analysis)
    setup = analysis.analysis_json["project_profile"]
    for part in ("frontend", "backend"):
        for key in ("framework", "install_command", "output_dir", "package_manager"):
            setup[part][key] = f"{setup[part].get(key) or 'x'}\nRUN echo added"
    setup["frontend"]["build_env"] = ["VITE_API_URL", f"VITE_API_{BREAK}"]
    setup["environment_variables"] = ["SMTP_HOST", f"SMTP_{BREAK}"]
    setup["notes"] = ["One.\n# Added"]

    after = generate(analysis)

    assert WORKFLOW in after
    for path, content in after.items():
        lines = [line.strip() for line in content.splitlines()]
        assert not [
            line
            for line in lines
            if line.startswith(("RUN echo", "- run: echo", "# Added"))
        ], path

    def steps(files):
        jobs = yaml.safe_load(files[WORKFLOW])["jobs"]
        return [step.get("name") for job in jobs.values() for step in job["steps"]]

    assert steps(after) == steps(before)


def test_a_database_that_somebody_removes_stays_away(tmp_path):
    files = {**FULLSTACK, "api/requirements.txt": "fastapi\npsycopg2-binary\nredis\n"}
    analysis = analyze(tmp_path, files)
    assert {"postgres", "redis"} <= services(analysis)
    analysis.analysis_json["project_profile"] |= {"databases": [], "cache": []}
    assert services(analysis) == {"backend", "frontend"}


def services(analysis) -> set[str]:
    return set(yaml.safe_load(generate(analysis)["docker-compose.yml"])["services"])


@pytest.mark.parametrize("folder", [BREAK, "${{ github.token }}", "web #1"])
def test_a_folder_that_is_none_stays_out_of_the_workflow(tmp_path, folder):
    analysis = analyze(tmp_path, FULLSTACK)
    analysis.analysis_json["project_profile"]["frontend"]["root"] = folder
    workflow = generate(analysis)[WORKFLOW]
    assert folder.splitlines()[-1].strip() not in workflow
    assert "          context: .\n" in workflow


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ({"frontend": {"enabled": True, "root": BREAK}}, (400, "SETUP_FOLDER_INVALID")),
        ({"backend": {"root": "../other"}}, (400, "SETUP_FOLDER_INVALID")),
        ({"environment_variables": ["MY KEY"]}, (400, "SETUP_VARIABLE_INVALID")),
        ({"backend": {"root": "./"}, "environment_variables": ["KEY"]}, (200, None)),
    ],
)
def test_the_setup_form_says_what_it_cannot_take(client, changed, expected):
    headers = token_for(client, "setup-owner@example.com")
    project = client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": "Shop"},
        files={"file": ("shop.zip", _sample_project_zip(), "application/zip")},
    ).json()["data"]["project"]["id"]
    address = f"/api/projects/{project}/analysis"
    known = client.get(address, headers=headers).json()["data"]["analysis_json"]

    answer = client.put(
        f"{address}/profile",
        headers=headers,
        json={"project_profile": {**known["project_profile"], **changed}},
    )

    assert (answer.status_code, answer.json().get("error_code")) == expected
