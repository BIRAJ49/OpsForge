"""The parts of a generated app find each other: the page, its backend and the database."""

import json

import pytest
import yaml

from app.services.dev_proxy_service import find_proxy
from app.services.frontend_api_service import is_api_address
from app.services.stack_detector_service import exposed_port
from app.tests.sample_repositories import analyze, generate, write_files

COMPOSE = "docker-compose.yml"
WORKFLOW = ".github/workflows/ci-cd.yml"
MANIFEST = "k8s/backend-deployment.yaml"
PAGE_IMAGE = "client/Dockerfile"
LOCAL = "http://localhost:5000"
SERVER = {
    "server/package.json": json.dumps(
        {"scripts": {"start": "node index.js"}, "dependencies": {"express": "^4"}}
    ),
    "server/index.js": "const app = express()\napp.listen(process.env.PORT || 5000)\n",
}


def _shop(page: str = "", **files: str) -> dict[str, str]:
    """An Express backend and a Vite page, with more files in the folder of the page."""
    package = {"scripts": {"build": "vite build"}, "dependencies": {"vite": "^7"}}
    client = {"package.json": json.dumps(package), "src/main.js": page, **files}
    return SERVER | {f"client/{name}": text for name, text in client.items()}


def _vite(proxy: str) -> dict[str, str]:
    return {"vite.config.js": f"export default {{ server: {{ proxy: {proxy} }} }}\n"}


def _build_args(files: dict[str, str]) -> dict[str, str]:
    build = yaml.safe_load(files[COMPOSE])["services"]["frontend"]["build"]
    return build["args"] if isinstance(build, dict) else {}


# --- The address of the backend -------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "VITE_API_URL",
        "REACT_APP_API_BASE_URL",
        "NEXT_PUBLIC_BACKEND_URL",
        "VITE_SERVER_URL",
        "VITE_API_BASE",
        "VUE_APP_BASE_API",
        "VITE_API_HOST",
    ],
)
def test_names_of_an_address(name):
    assert is_api_address(name)


@pytest.mark.parametrize(
    "name",
    [
        "VITE_FIREBASE_API_KEY",
        "REACT_APP_GOOGLE_MAPS_API_KEY",
        "VITE_API_TIMEOUT",
        "NEXT_PUBLIC_API_VERSION",
        "VITE_SITE_URL",
    ],
)
def test_names_of_something_else(name):
    assert not is_api_address(name)


def test_a_key_is_not_replaced_by_the_address_of_the_backend(tmp_path):
    page = "start(import.meta.env.VITE_MAPS_API_KEY, import.meta.env.VITE_API_URL)\n"
    files = generate(analyze(tmp_path, _shop(page)))

    assert _build_args(files) == {"VITE_API_URL": LOCAL}
    assert "VITE_MAPS_API_KEY" not in files[PAGE_IMAGE]
    assert "VITE_MAPS_API_KEY" not in files[WORKFLOW]
    note = "The frontend reads VITE_MAPS_API_KEY when it is built."
    assert note in files["README.md"]
    assert "Put it in `client/.env.production`" in files["README.md"]


def test_a_value_that_is_there_needs_no_note(tmp_path):
    page = "start(import.meta.env.VITE_MAPS_API_KEY)\n"
    values = {".env.production": "VITE_MAPS_API_KEY=from-the-repository\n"}
    files = generate(analyze(tmp_path, _shop(page, **values)))
    assert "when it is built" not in files["README.md"]
    assert not any("from-the-repository" in text for text in files.values())


def test_a_page_in_the_folder_of_the_backend_gets_no_wrong_advice(tmp_path):
    both = {
        "package.json": json.dumps(
            {
                "scripts": {"build": "vite build", "start": "node server.js"},
                "dependencies": {"vite": "^7", "express": "^4"},
            }
        ),
        "server.js": "express().listen(5000)\n",
        "src/main.js": "start(import.meta.env.VITE_MAPS_API_KEY)\n",
    }
    guide = generate(analyze(tmp_path, both))["README.md"]
    assert "reads VITE_MAPS_API_KEY when it is built" in guide
    # The image of such an app leaves out every .env file.
    assert ".env.production" not in guide


@pytest.mark.parametrize(
    ("page", "env"),
    [
        (f'get(import.meta.env.VITE_API_URL || "{LOCAL}/api")\n', ""),
        ("get(import.meta.env.VITE_API_URL)\n", f'VITE_API_URL="{LOCAL}/api"\n'),
        # The address of the live site has the same ending.
        ('get(import.meta.env.VITE_API_URL ?? "https://shop.example.com/api")\n', ""),
        # Only the address on this computer tells what this backend expects.
        (
            'get(import.meta.env.VITE_API_URL || "https://shop.example.com/v1")\n',
            f"VITE_API_URL={LOCAL}/api\n",
        ),
    ],
)
def test_the_path_behind_the_address_stays(tmp_path, page, env):
    files = generate(analyze(tmp_path, _shop(page, **{".env.example": env})))
    assert _build_args(files) == {"VITE_API_URL": f"{LOCAL}/api"}
    assert "VITE_API_URL=//api.shop.local/api\n" in files[WORKFLOW]


def test_a_page_that_asks_its_own_address_keeps_doing_so(tmp_path):
    page = "get(import.meta.env.VITE_API_URL || '/api')\n"
    proxied = _shop(page, **_vite(f"{{ '/api': '{LOCAL}' }}"))
    files = generate(analyze(tmp_path / "proxied", proxied))
    assert _build_args(files) == {"VITE_API_URL": "/api"}
    assert "VITE_API_URL=/api\n" in files[WORKFLOW]

    alone = generate(analyze(tmp_path / "alone", _shop(page)))
    assert _build_args(alone) == {"VITE_API_URL": f"{LOCAL}/api"}


# --- The proxy of the development server -------------------------------------


@pytest.mark.parametrize(
    ("proxy", "rule"),
    [
        ("{ '/api': 'http://localhost:5000' }", "location /api { proxy_pass"),
        (
            "{ '/api': { target: 'http://localhost:5000', rewrite: (path) => path.replace(/^\\/api/, '') } }",
            "location /api { rewrite ^/api/?(.*)$ /$1 break; proxy_pass",
        ),
        (
            "{ '/api': { target: 'http://127.0.0.1:5000/v1', changeOrigin: true } }",
            "location /api { rewrite ^/api/?(.*)$ /v1/api/$1 break; proxy_pass",
        ),
        ("{ '^/api/.*': { target: env.BACKEND } }", "location /api/ { proxy_pass"),
    ],
)
def test_the_image_sends_on_what_the_development_server_does(tmp_path, proxy, rule):
    files = generate(analyze(tmp_path, _shop(**_vite(proxy))))
    assert f"{rule} http://shop-backend:5000;" in files[PAGE_IMAGE]
    assert "try_files $uri $uri/ /index.html;" in files[PAGE_IMAGE]
    backend = yaml.safe_load(files[COMPOSE])["services"]["backend"]
    assert backend["networks"] == {"default": {"aliases": ["shop-backend"]}}
    assert "name: shop-backend\n" in files["k8s/services.yaml"]


def test_only_requests_for_this_backend_are_sent_on(tmp_path):
    config = """export default { server: { proxy: {
      // '/old': 'http://localhost:1',
      '/maps': 'https://maps.example.com',
      '/live': { target: 'ws://localhost:5000', ws: true },
      '/api': { target: 'http://localhost:5000', configure: (p) => { p.on('error', () => {}) } },
    } } }"""
    write_files(tmp_path, {"vite.config.ts": config})
    assert find_proxy(tmp_path) == {
        "proxy_paths": {"/live": "/live", "/api": "/api"},
        "proxy_sockets": ["/live"],
    }


def test_sockets_stay_open(tmp_path):
    proxy = "{ '/live': { target: 'ws://localhost:5000', ws: true } }"
    image = generate(analyze(tmp_path, _shop(**_vite(proxy))))[PAGE_IMAGE]
    assert "proxy_set_header Upgrade $http_upgrade;" in image


def test_angular_has_a_file_for_it(tmp_path):
    options = {"target": LOCAL, "pathRewrite": {"^/api": ""}}
    write_files(tmp_path, {"proxy.conf.json": json.dumps({"/api/**": options})})
    assert find_proxy(tmp_path) == {"proxy_paths": {"/api/": ""}}


def test_create_react_app_sends_on_everything_that_is_no_page(tmp_path):
    package = {"proxy": LOCAL, "dependencies": {"react-scripts": "5"}}
    shop = SERVER | {"client/package.json": json.dumps(package)}
    image = generate(analyze(tmp_path, shop))[PAGE_IMAGE]
    assert (
        'if ($http_accept !~ "text/html") { proxy_pass http://shop-backend:5000;'
        in image
    )
    assert "try_files $uri $uri/ @backend;" in image


@pytest.mark.parametrize("proxy", ["https://api.example.com", f"{LOCAL}/v1"])
def test_another_address_for_everything_is_left_alone(tmp_path, proxy):
    write_files(tmp_path, {"package.json": json.dumps({"proxy": proxy})})
    assert find_proxy(tmp_path) == {}


def test_nginx_gets_no_name_that_it_cannot_find(tmp_path):
    analysis = analyze(tmp_path, _shop(**_vite(f"{{ '/api': '{LOCAL}' }}")))
    own = generate(analysis, {"generate_compose": False})
    assert "proxy_pass" not in own[PAGE_IMAGE]
    advice = "Generate `docker-compose.yml` as well"
    assert advice in own["README.md"]
    nothing = {"generate_compose": False, "generate_docker": False}
    assert advice not in generate(analysis, nothing)["README.md"]

    def image(compose: str) -> str:
        options = {"selected_file_paths": [PAGE_IMAGE]}
        stored = {"stored_files": {COMPOSE: compose}}
        return generate(analysis, options | stored)[PAGE_IMAGE]

    assert "proxy_pass" not in image("services: {}\n")
    assert "proxy_pass" in image(generate(analysis)[COMPOSE])


def test_a_changed_setup_cannot_add_to_the_settings_of_nginx(tmp_path):
    analysis = analyze(tmp_path, _shop("get(import.meta.env.VITE_API_URL)\n"))
    page = analysis.analysis_json["project_profile"]["frontend"]
    page["proxy_paths"] = {
        "/api": "/; } location /x { return 200",
        "/a|e touch x": "",
        "/ok": "/ok",
    }
    page["build_addresses"] = {"VITE_API_URL": {"path": "/a\n  evil: 1"}}
    files = generate(analysis)
    assert files[PAGE_IMAGE].count("proxy_pass") == 1
    assert "location /ok {" in files[PAGE_IMAGE]
    assert _build_args(files) == {"VITE_API_URL": LOCAL}


# --- The database and Redis -------------------------------------------------

SETTINGS = """import os
from fastapi import FastAPI
app = FastAPI()
host, port = os.environ["DB_HOST"], int(os.environ["DB_PORT"])
user, key = os.environ["DB_USER"], os.environ["DB_PASSWORD"]
name, root = os.environ["DB_NAME"], os.environ["POSTGRES_PASSWORD"]
cache = os.environ["REDIS_HOST"], int(os.environ["REDIS_PORT"]), os.environ["REDIS_PASSWORD"]
broker = os.environ["CELERY_BROKER_URL"]
mail = os.environ["SMTP_HOST"]
"""
API = {
    "requirements.txt": "fastapi\nuvicorn\npsycopg2-binary\nredis\ncelery\n",
    "main.py": SETTINGS,
}


def test_an_app_that_reads_its_database_settings_one_by_one(tmp_path):
    files = generate(analyze(tmp_path, API))

    services = yaml.safe_load(files[COMPOSE])["services"]
    settings = services["backend"]["environment"]
    from_env = services["postgres"]["environment"]["POSTGRES_PASSWORD"]
    assert settings == {
        "DATABASE_URL": f"postgresql://postgres:{from_env}@postgres:5432/shop",
        "DB_HOST": "postgres",
        "DB_NAME": "shop",
        "DB_PORT": "5432",
        "DB_USER": "postgres",
        "REDIS_URL": "redis://redis:6379/0",
        "CELERY_BROKER_URL": "redis://redis:6379/0",
        "REDIS_HOST": "redis",
        "REDIS_PASSWORD": "",
        "REDIS_PORT": "6379",
        # The same one that the database starts with.
        **dict.fromkeys(("DB_PASSWORD", "POSTGRES_PASSWORD"), from_env),
    }
    pod = yaml.safe_load(files[MANIFEST])["spec"]["template"]["spec"]
    variables = pod["containers"][0]["env"]
    names = [item["name"] for item in variables]
    assert len(names) == len(set(names))
    values = {item["name"]: item.get("value") for item in variables}
    assert values["DB_HOST"] == "shop-postgres"
    # Kubernetes only fills in a variable that comes earlier in the list.
    assert names[0] == "POSTGRES_PASSWORD"
    assert values["DB_PASSWORD"] == "$(POSTGRES_PASSWORD)"
    settings = yaml.safe_load(files["k8s/configmap.yaml"])["data"]
    assert settings["REDIS_HOST"] == "shop-redis"
    assert settings["REDIS_PORT"] == "6379"
    assert settings["REDIS_PASSWORD"] == ""


def test_only_the_other_settings_are_left_to_fill_in(tmp_path):
    files = generate(analyze(tmp_path, API))
    example = files[".env.example"].splitlines()
    open_lines = [line for line in example if line and not line.startswith("#")]
    assert open_lines == ["POSTGRES_PASSWORD=", "SMTP_HOST=replace-with-secure-value"]
    assert "DB_HOST=replace-me" not in files["README.md"]
    assert "DB_HOST" in files[".env.example"]


def test_a_second_database_keeps_the_names_that_could_be_its_own(tmp_path):
    second = {"requirements.txt": API["requirements.txt"] + "pymysql\n"}
    files = generate(analyze(tmp_path, API | second))
    settings = yaml.safe_load(files[COMPOSE])["services"]["backend"]["environment"]
    assert "DB_HOST" not in settings
    assert "DB_HOST=replace-with-secure-value" in files[".env.example"]


# --- The port of an own Dockerfile --------------------------------------------


@pytest.mark.parametrize(
    ("dockerfile", "port"),
    [
        ("FROM python:3.13\nEXPOSE 9000\n", 9000),
        ("FROM python:3.13\n  expose 9000/tcp 9001\n", 9000),
        ("FROM node:22\nENV NODE_ENV=production PORT=4100\nEXPOSE $PORT\n", 4100),
        ("FROM node:22\nARG PORT=4100\nEXPOSE ${PORT}\n", 4100),
        ("FROM node:22 AS build\nEXPOSE 1234\nFROM nginx\nEXPOSE 8080\n", 8080),
        ("FROM node:22 AS build\nEXPOSE 1234\nFROM nginx\n", None),
        ("FROM node:22\nEXPOSE $PORT\n", None),
        ("FROM node:22\nEXPOSE 99999\n", None),
        ("FROM node:22\n# EXPOSE 9000\n", None),
    ],
)
def test_the_port_that_a_dockerfile_exposes(dockerfile, port):
    assert exposed_port(dockerfile) == port


OWN = {"server/Dockerfile": "FROM node:22\nCOPY . .\nENV PORT=9000\nEXPOSE 9000\n"}


def test_the_files_use_the_port_of_an_own_dockerfile(tmp_path):
    page = "get(import.meta.env.VITE_API_URL)\n"
    analysis = analyze(tmp_path, _shop(page) | OWN)

    files = generate(analysis, {"generate_docker": False})

    services = yaml.safe_load(files[COMPOSE])["services"]
    assert services["backend"]["ports"] == ["9000:9000"]
    assert _build_args(files) == {"VITE_API_URL": "http://localhost:9000"}
    assert "containerPort: 9000\n" in files[MANIFEST]
    assert "targetPort: 9000\n" in files["k8s/services.yaml"]


def test_a_new_dockerfile_does_not_take_over_the_old_port(tmp_path):
    analysis = analyze(tmp_path, _shop() | OWN)
    assert "EXPOSE 5000\n" in generate(analysis)["server/Dockerfile"]
    again = {
        "selected_file_paths": ["server/Dockerfile"],
        "stored_files": {"server/Dockerfile": OWN["server/Dockerfile"]},
    }
    assert "EXPOSE 5000\n" in generate(analysis, again)["server/Dockerfile"]


def test_an_edited_dockerfile_counts_as_well(tmp_path):
    options = {
        "selected_file_paths": [MANIFEST],
        "stored_files": {"server/Dockerfile": OWN["server/Dockerfile"]},
    }
    files = generate(analyze(tmp_path, _shop()), options)
    assert "containerPort: 9000\n" in files[MANIFEST]


def test_a_port_that_somebody_chose_stays(tmp_path):
    analysis = analyze(tmp_path, _shop() | OWN)
    analysis.analysis_json["project_profile"]["backend"]["port"] = 7000
    files = generate(analysis, {"generate_docker": False})
    assert "containerPort: 7000\n" in files[MANIFEST]
