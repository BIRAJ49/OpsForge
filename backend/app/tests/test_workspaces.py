"""Node apps that share packages with other apps of the same repository."""

import json
from pathlib import Path

import pytest
import yaml

from app.services.workspace_service import find_workspace
from app.tests.sample_repositories import analyze, generate, write_files

API = "apps/api"
WEB = "apps/web"
COMPOSE = "docker-compose.yml"
WORKFLOW = ".github/workflows/ci-cd.yml"
SHARED = "@shop/shared"


def package(name: str, *needs: str, **scripts: str) -> str:
    dependencies = dict.fromkeys(needs, "*")
    return json.dumps({"name": name, "scripts": scripts, "dependencies": dependencies})


def shop(**more: str) -> dict[str, str]:
    """Express and Vite, which both use a package that has to be built first."""
    return {
        "package.json": json.dumps({"workspaces": ["apps/*", "packages/*"]}),
        "package-lock.json": "{}",
        "packages/shared/package.json": package(SHARED, "@shop/text", build="tsc"),
        "packages/text/package.json": package("@shop/text", build="tsc"),
        "packages/icons/package.json": package("@shop/icons", build="tsc"),
        f"{API}/package.json": package(
            "api", "express", SHARED, start="node dist/index.js", build="tsc"
        ),
        f"{API}/index.js": "app.listen(4000)\n",
        f"{WEB}/package.json": package("web", "vite", SHARED, build="vite build"),
        **more,
    }


def found(root: Path, files: dict[str, str], folder: str = API):
    write_files(root, files)
    every = [path for path in root.rglob("*") if path.is_file()]
    return find_workspace(root, root / folder, every)


def test_the_images_are_built_from_the_folder_with_all_packages(tmp_path):
    files = generate(analyze(tmp_path, shop()))
    assert files[f"{API}/Dockerfile"].splitlines() == [
        "FROM node:22-alpine",
        "WORKDIR /app",
        "RUN chown node:node /app",
        "USER node",
        "COPY --chown=node:node . .",
        "RUN npm ci",
        "RUN cd packages/text && npm run build",
        "RUN cd packages/shared && npm run build",
        "WORKDIR /app/apps/api",
        "RUN npm run build",
        "EXPOSE 4000",
        'CMD ["sh", "-c", "node dist/index.js"]',
    ]
    page = files[f"{WEB}/Dockerfile"].splitlines()
    assert page[2:8] == [
        "COPY . .",
        "RUN npm ci",
        "RUN cd packages/text && npm run build",
        "RUN cd packages/shared && npm run build",
        "WORKDIR /app/apps/web",
        "RUN npm run build",
    ]
    assert "COPY --from=build /app/apps/web/dist /usr/share/nginx/html" in page


def test_every_file_uses_the_same_folder_for_the_build(tmp_path):
    files = generate(analyze(tmp_path, shop()))
    services = yaml.safe_load(files[COMPOSE])["services"]
    builds = {name: services[name]["build"] for name in ("backend", "frontend")}
    assert builds == {
        "backend": {"context": ".", "dockerfile": f"{API}/Dockerfile"},
        "frontend": {"context": ".", "dockerfile": f"{WEB}/Dockerfile"},
    }
    steps = yaml.safe_load(files[WORKFLOW])["jobs"]["build"]["steps"]
    images = [step["with"] for step in steps if "build-push" in step.get("uses", "")]
    assert [(image["context"], image["file"]) for image in images] == [
        (".", f"{API}/Dockerfile"),
        (".", f"{WEB}/Dockerfile"),
    ]


def test_private_settings_stay_out_of_the_images(tmp_path):
    files = generate(analyze(tmp_path, shop()))
    ignored = [path for path in files if path.endswith(".dockerignore")]
    assert ignored == [".dockerignore"]
    lines = files[".dockerignore"].splitlines()
    assert {"**/node_modules", "**/.env", "**/.env.*"} <= set(lines)
    assert WEB not in lines
    # Only the page may keep its settings. The last rule about a file counts.
    assert lines[-4:] == [
        f"!{WEB}/.env",
        f"!{WEB}/.env.*",
        f"{WEB}/.env.local",
        f"{WEB}/.env.*.local",
    ]


def test_a_page_alone_in_a_workspace(tmp_path):
    files = {path: text for path, text in shop().items() if API not in path}
    lines = generate(analyze(tmp_path, files))[".dockerignore"].splitlines()
    assert lines[:2] == [".git", "**/node_modules"]
    assert lines.index("**/.env") < lines.index(f"!{WEB}/.env")


def test_a_workspace_in_a_folder(tmp_path):
    files = {f"js/{path}": text for path, text in shop().items() if WEB not in path}
    generated = generate(analyze(tmp_path, files))
    build = yaml.safe_load(generated[COMPOSE])["services"]["backend"]["build"]
    assert build == {"context": "./js", "dockerfile": f"{API}/Dockerfile"}
    assert "WORKDIR /app/apps/api" in generated[f"js/{API}/Dockerfile"]
    assert "js/.dockerignore" in generated


def test_pnpm_lists_the_packages_in_a_file_of_its_own(tmp_path):
    listed = 'catalog:\n  a: 1\npackages:\n  # Ours\n  - "apps/*"\n\n  - packages/** # all\nother:\n  - x\n'
    files = shop(**{"package.json": "{}", "pnpm-workspace.yaml": listed})
    del files["package-lock.json"]
    files["pnpm-lock.yaml"] = ""
    image = generate(analyze(tmp_path, files))[f"{API}/Dockerfile"]
    assert "RUN corepack enable\n" in image
    assert "RUN pnpm install --frozen-lockfile\nRUN cd packages/text" in image


@pytest.mark.parametrize(
    "workspaces",
    [
        ["apps/api"],
        ["./apps/*"],
        ["apps/**"],
        {"packages": ["apps/*"]},
        ["other/*", 7, "apps/a*"],
    ],
)
def test_ways_to_name_a_package(tmp_path, workspaces):
    root = {"package.json": json.dumps({"workspaces": workspaces})}
    workspace = found(tmp_path, shop(**root))
    assert workspace is not None
    assert workspace.directory == tmp_path


@pytest.mark.parametrize(
    "workspaces",
    [None, [], "apps/*", {"packages": None}, ["*"], ["web/*"], ["apps/*", "!apps/api"]],
)
def test_an_app_that_is_not_part_of_the_workspace(tmp_path, workspaces):
    root = {"package.json": json.dumps({"workspaces": workspaces})}
    assert found(tmp_path, shop(**root)) is None


def test_a_folder_that_no_command_can_name(tmp_path):
    folder = "apps/my api"
    files = shop(**{f"{folder}/package.json": package("other", "express")})
    assert found(tmp_path, files, folder) is None


def test_packages_that_need_each_other_are_built_once(tmp_path):
    files = shop(
        **{
            "packages/text/package.json": package("@shop/text", SHARED, build="tsc"),
            "packages/icons/package.json": "[]",
        }
    )
    workspace = found(tmp_path, files)
    assert workspace is not None
    assert workspace.builds == ["packages/text", "packages/shared"]


def test_a_folder_from_the_setup_decides_about_the_workspace(tmp_path):
    analysis = analyze(tmp_path, shop())
    backend = analysis.analysis_json["project_profile"]["backend"]
    backend["workspace_builds"] = ["packages/text", "x && echo added", 7]
    image = generate(analysis)[f"{API}/Dockerfile"]
    assert "echo added" not in image
    assert "RUN cd packages/text && npm run build" in image
    backend["workspace"] = "other"
    alone = generate(analysis)[f"{API}/Dockerfile"]
    assert "WORKDIR /app/apps/api" not in alone
