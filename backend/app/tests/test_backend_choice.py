"""Repositories with more than one backend: one gets the files, and people can change which."""

import io
import json
import zipfile

import pytest
import yaml

from app.services.backend_choice_service import detect_apps
from app.services.project_analyzer_service import BACKEND_SETUP_KEYS
from app.tests.sample_repositories import analyze, generate, write_files
from app.tests.test_chatbot_foundation import token_for

FASTAPI = "from fastapi import FastAPI\napp = FastAPI()\n"
FLASK = "from flask import Flask\napp = Flask(__name__)\n"
COMPOSE = "docker-compose.yml"
SHOP = {
    "orders/requirements.txt": "fastapi\nuvicorn\npsycopg2-binary\n",
    "orders/main.py": f"{FASTAPI}import os\nkey = os.environ['ORDER_KEY']\n",
    "orders/.env.example": "ORDER_MAIL=\n",
    "users/requirements.txt": "flask\nredis\n",
    "users/app.py": f"{FLASK}import os\nkey = os.environ['USER_KEY']\n",
    "users/.env.example": "USER_MAIL=\n",
    "page/package.json": '{"scripts": {"build": "vite build"}, "dependencies": {"vite": "^7"}}',
    ".env.example": "MAIL=\n",
}


def express(name: str = "api", port: int = 4000) -> dict[str, str]:
    package = {"scripts": {"start": "node index.js"}, "dependencies": {"express": "^5"}}
    return {
        f"{name}/package.json": json.dumps(package),
        f"{name}/index.js": f"app.listen({port})\n",
    }


def folders(root, files: dict[str, str]) -> list[str | None]:
    return [
        item.found["backend_path"] for item in detect_apps(write_files(root, files))
    ]


def use(analysis, number: int) -> None:
    """What the page does when somebody chooses another backend."""
    details = analysis.analysis_json
    details["project_profile"] |= details["backends"][number]


def test_each_backend_has_a_setup_of_its_own(tmp_path):
    details = analyze(tmp_path, SHOP).analysis_json
    orders, users = details["backends"]
    assert set(orders) == set(BACKEND_SETUP_KEYS)
    assert orders["backend"] == details["project_profile"]["backend"]
    assert orders["backend"]["start_command"].startswith("uvicorn main:app")
    assert orders["databases"] == ["PostgreSQL"]
    assert orders["cache"] == []
    assert orders["environment_variables"] == ["MAIL", "ORDER_KEY", "ORDER_MAIL"]
    assert users["backend"]["framework"] == "Flask"
    assert users["backend"]["port"] == 5000
    assert users["backend"]["start_command"].startswith("flask --app app:app run")
    assert users["databases"] == []
    assert users["cache"] == ["Redis"]
    assert users["environment_variables"] == ["MAIL", "USER_KEY", "USER_MAIL"]


def test_the_analysis_still_describes_the_whole_repository(tmp_path):
    analysis = analyze(tmp_path, SHOP)
    assert analysis.detected_stack == ["Frontend", "Vite", "FastAPI", "Flask"]
    assert analysis.frontend_path == "page"
    assert analysis.analysis_json["file_count"] == len(SHOP)
    assert set(analysis.detected_env_vars) == {"MAIL", "ORDER_MAIL", "USER_MAIL"}


def test_the_files_follow_the_choice(tmp_path):
    analysis = analyze(tmp_path, SHOP)
    first = generate(analysis)
    assert "orders/Dockerfile" in first
    assert "users/Dockerfile" not in first
    use(analysis, 1)
    other = generate(analysis)
    assert "orders/Dockerfile" not in other
    assert "flask --app app:app run" in other["users/Dockerfile"]
    services = yaml.safe_load(other[COMPOSE])["services"]
    assert set(services) == {"backend", "frontend", "redis"}
    use(analysis, 0)
    assert generate(analysis) == first


def test_a_dockerfile_of_the_other_backend_keeps_its_port(tmp_path):
    files = express("api") | express("users", 4001)
    files["users/Dockerfile"] = "FROM node:22\nEXPOSE 9000\n"
    analysis = analyze(tmp_path, files)
    use(analysis, 1)
    chosen = {"selected_file_paths": [COMPOSE]}
    backend = yaml.safe_load(generate(analysis, chosen)[COMPOSE])["services"]["backend"]
    assert backend["ports"] == ["9000:9000"]


def test_one_backend_needs_no_choice(tmp_path):
    files = {path: text for path, text in SHOP.items() if "users" not in path}
    assert "backends" not in analyze(tmp_path, files).analysis_json


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        # A name that tells more comes first, whatever the order on the disk is.
        (express("auth") | express("gateway") | express("orders"), "gateway"),
        (express("orders") | express("auth"), "auth"),
        (express("auth") | express("server"), "server"),
        # As before, Python goes before Node.
        (express("api") | {"ml/requirements.txt": "fastapi", "ml/a.py": FASTAPI}, "ml"),
        # A folder that only looks like a backend does not hide the real one.
        (
            {
                "jobs/requirements.txt": "requests",
                "jobs/main.py": "x = 1\n",
                "orders/requirements.txt": "fastapi",
                "orders/main.py": FASTAPI,
            },
            "orders",
        ),
    ],
)
def test_the_one_to_start_with(tmp_path, files, expected):
    assert folders(tmp_path, files)[0] == expected


@pytest.mark.parametrize(
    "other",
    [
        # Express for other packages to use, which does not start on its own.
        {
            "common/package.json": '{"dependencies": {"express": "^5"}}',
            "common/index.js": "export const log = (request) => request.url\n",
        },
        {"ui/package.json": '{"dependencies": {"next": "^16", "express": "^5"}}'},
        {"old/package.json": '{"dependencies": ["express"]}'},
        {"examples/requirements.txt": "flask", "examples/app.py": FLASK},
        {"tests/requirements.txt": "flask", "tests/app.py": FLASK},
        {"models/requirements.txt": "fastapi", "models/user.py": "x = 1\n"},
        {"requirements.txt": "-r orders/requirements.txt\n"},
        {"mobile/build.gradle": "android {}\n"},
        {"tool/go.mod": "module tool\n", "tool/main.go": "package main\n"},
    ],
)
def test_what_is_no_second_backend(tmp_path, other):
    orders = {"orders/requirements.txt": "fastapi", "orders/main.py": FASTAPI}
    assert folders(tmp_path, orders | other) == ["orders"]


def test_every_kind_of_backend(tmp_path):
    files = {
        "a/requirements.txt": "django\n",
        "a/manage.py": "",
        "b/package.json": '{"dependencies": {"@nestjs/core": "^11"}}',
        "b/src/main.ts": "await app.listen(4000)\n",
        "c/pom.xml": "<parent>org.springframework.boot</parent>",
        "c/module/pom.xml": "<parent>org.springframework.boot</parent>",
        "d/go.mod": "module d\n\ngo 1.24\n",
        "d/main.go": 'package main\n\nfunc main() {\n\thttp.ListenAndServe(":9000", nil)\n}\n',
    }
    detections = detect_apps(write_files(tmp_path, files))
    found = [
        (item.found["backend_path"], item.found["detected_ports"]["backend"])
        for item in detections
    ]
    assert found == [("a", 8000), ("b", 4000), ("c", 8080), ("d", 9000)]
    names = [item.found["detected_stack"] for item in detections]
    assert names == [["Django"], ["NestJS"], ["Java Maven"], ["Go"]]


def test_a_backend_inside_the_folder_of_another_one(tmp_path):
    files = {
        "requirements.txt": "fastapi\n",
        "main.py": FASTAPI,
        "worker/requirements.txt": "flask\npymongo\n",
        "worker/app.py": FLASK,
    }
    outer, inner = analyze(tmp_path, files).analysis_json["backends"]
    assert outer["backend"]["root"] == "."
    assert outer["databases"] == []
    assert inner["backend"]["root"] == "worker"
    assert inner["databases"] == ["MongoDB"]


def test_a_page_with_a_server_of_its_own_stays_the_frontend(tmp_path):
    web = {"express": "^5", "vite": "^7"}
    files = {
        "api/requirements.txt": "fastapi",
        "api/main.py": FASTAPI,
        "web/package.json": json.dumps(
            {"scripts": {"start": "node x.js"}, "dependencies": web}
        ),
    }
    assert folders(tmp_path, files) == ["api"]


def test_the_choice_is_saved_through_the_setup(client):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as content:
        for name, text in SHOP.items():
            content.writestr(name, text)
    headers = token_for(client, "two-backends@example.com")
    uploaded = client.post(
        "/api/projects/upload",
        headers=headers,
        data={"project_name": "Shop"},
        files={"file": ("shop.zip", archive.getvalue(), "application/zip")},
    ).json()["data"]
    address = f"/api/projects/{uploaded['project']['id']}"
    details = client.get(f"{address}/analysis", headers=headers).json()["data"][
        "analysis_json"
    ]
    setup = {**details["project_profile"], **details["backends"][1]}
    saved = client.put(
        f"{address}/analysis/profile", headers=headers, json={"project_profile": setup}
    )
    assert saved.status_code == 200
    assert saved.json()["data"]["analysis_json"]["backends"] == details["backends"]
    options = client.get(f"{address}/analysis/generate/options", headers=headers)
    paths = [item["file_path"] for item in options.json()["data"]]
    assert "users/Dockerfile" in paths
    assert "orders/Dockerfile" not in paths
