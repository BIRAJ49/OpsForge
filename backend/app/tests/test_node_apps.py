import json

import pytest
import yaml

from app.services.node_app_service import (
    NodePackage,
    angular_output_folder,
    find_port,
    start_command,
    valid_port,
)
from app.services.stack_detector_service import detect_project
from app.tests.sample_repositories import analyze, generate, write_files

LOCK = {"package-lock.json": "{}"}
NEST_SCRIPTS = {
    "build": "nest build",
    "start": "nest start",
    "start:prod": "node dist/main",
}
NEXT_SCRIPTS = {"build": "next build", "start": "next start"}


def package_json(scripts=None, dev=None, **dependencies) -> str:
    return json.dumps(
        {
            "scripts": scripts or {},
            "dependencies": dependencies,
            "devDependencies": dev or {},
        }
    )


def nest_package(**scripts) -> str:
    return json.dumps(
        {
            "scripts": {**NEST_SCRIPTS, **scripts},
            "dependencies": {"@nestjs/core": "^11.0.1", "express": "^5.0.0"},
        }
    )


def test_typescript_backend_is_built_before_it_starts(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": nest_package(),
            "src/main.ts": "await app.listen(process.env.PORT ?? 4000);\n",
            **LOCK,
        },
    )
    assert analysis.detected_stack == ["NestJS"]
    assert generate(analysis)["Dockerfile"].splitlines() == [
        "FROM node:22-alpine",
        "WORKDIR /app",
        "RUN chown node:node /app",
        "USER node",
        "COPY --chown=node:node package*.json ./",
        "RUN npm ci",
        "COPY --chown=node:node . .",
        "RUN npm run build",
        "EXPOSE 4000",
        'CMD ["sh", "-c", "node dist/main"]',
    ]


@pytest.mark.parametrize(
    ("scripts", "main", "command"),
    [
        ({"start": "node server.js"}, "", "node server.js"),
        ({"start": "nest start"}, "", "npm start"),
        ({"start": "nest start", "start:prod": "node dist/main"}, "", "node dist/main"),
        ({"start:prod": "cross-env A=1 node dist/main"}, "", "npm run start:prod"),
        ({}, "", "npm start"),
        ({}, "index.js", "node index.js"),
        ({}, "missing.js", "npm start"),
    ],
)
def test_start_command_finds_installed_programs(tmp_path, scripts, main, command):
    write_files(tmp_path, {"index.js": ""})
    assert start_command(NodePackage(tmp_path, {}, scripts, main)) == command


@pytest.mark.parametrize("start", ["node src/index.js", "tsx src/index.ts"])
def test_code_that_starts_as_it_is_needs_no_build(tmp_path, start):
    runtime = detect_project(
        write_files(
            tmp_path,
            {
                "package.json": package_json(
                    {"start": start, "build": "tsc"}, express="^5.1.0"
                ),
                "src/index.js": "app.listen(3000)\n",
                "src/index.ts": "app.listen(3000)\n",
            },
        )
    )["backend_runtime"]
    assert "build_command" not in runtime


@pytest.mark.parametrize(
    ("code", "port", "default", "reads_env"),
    [
        ("app.listen(process.env.PORT || 5000)", 5000, 5000, True),
        ("const PORT = 8080\napp.listen(PORT)", 8080, 8080, False),
        ("const port: number = 4100;\napp.listen(port)", 4100, 4100, False),
        ("app.listen({ host: '0.0.0.0', port: 7000 })", 7000, 7000, False),
        ("app.listen(config.get('PORT', 4500))", 4500, 4500, True),
        ("app.listen(process.env.PORT)", 3000, None, True),
        ("const { PORT } = process.env\napp.listen(PORT)", 3000, None, True),
        ("server.start()", 3000, None, False),
        ("app.listen(99999)", 3000, None, False),
        (
            "const { PORT, DB = 'mongodb://localhost:27017' } = process.env\napp.listen(PORT)",
            3000,
            None,
            True,
        ),
    ],
)
def test_port_comes_from_the_code(tmp_path, code, port, default, reads_env):
    package = NodePackage(tmp_path, {}, {"start": "node index.js"})
    found = find_port(package, {tmp_path / "index.js": code})
    assert (found.number, found.default, found.reads_env) == (port, default, reads_env)


@pytest.mark.parametrize(
    ("start", "port"),
    [("PORT=5050 node index.js", 5050), ("serve -p 6060", 6060), ("node a.js", 3000)],
)
def test_port_comes_from_the_start_script(tmp_path, start, port):
    package = NodePackage(tmp_path, {}, {"start": start})
    assert find_port(package, {}).number == port


def test_tests_do_not_decide_the_port(tmp_path):
    package = NodePackage(tmp_path, {}, {})
    sources = {
        tmp_path / "app.test.js": "app.listen(9999)",
        tmp_path / "src/index.js": "app.listen(4000)",
    }
    assert find_port(package, sources).number == 4000


def test_port_must_be_a_real_port():
    assert [valid_port(value) for value in ("1", "80", "65536", None)] == [
        None,
        80,
        None,
        None,
    ]


def test_port_in_the_example_settings_wins(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json({"start": "node index.js"}, express="^5.1.0"),
            "index.js": "app.listen(process.env.PORT || 3000)\n",
            ".env.example": "PORT=5000\nNODE_ENV=development\nMAIL_HOST=\n",
        },
    )
    files = generate(analysis)
    assert "ENV PORT=5000\nEXPOSE 5000\n" in files["Dockerfile"]
    assert "containerPort: 5000" in files["k8s/backend-deployment.yaml"]
    # Neither of them is a secret, and the files set the port themselves.
    names = analysis.analysis_json["project_profile"]["environment_variables"]
    assert names == ["MAIL_HOST"]


def test_unknown_port_is_mentioned(tmp_path):
    notes = detect_project(
        write_files(
            tmp_path,
            {"package.json": package_json({"start": "node a.js"}, express="^5.1.0")},
        )
    )["deployment_notes"]
    assert notes == [
        "The port of the backend was not found, so the files use 3000.",
    ]


def test_express_generator_keeps_its_port_in_a_file_without_ending(tmp_path):
    ports = detect_project(
        write_files(
            tmp_path,
            {
                "package.json": package_json(
                    {"start": "node ./bin/www"}, express="^4.21.2"
                ),
                "bin/www": "var port = normalizePort(process.env.PORT || '3100');\n",
            },
        )
    )["detected_ports"]
    assert ports["backend"] == 3100


def test_privileged_port_keeps_the_user_of_the_image(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json({"start": "node index.js"}, express="^5.1.0"),
            "index.js": "app.listen(80)\n",
        },
    )
    files = generate(analysis)
    assert "USER" not in files["Dockerfile"]
    assert "runAsUser" not in files["k8s/backend-deployment.yaml"]


def test_new_dockerfile_never_falls_back_to_root(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json({"start": "node index.js"}, express="^5.1.0"),
            "index.js": "app.listen(3000)\n",
        },
    )
    # The project has a Dockerfile that somebody changed, and asks for a new one.
    changed = {"stored_files": {"Dockerfile": "FROM node:20\n"}}
    assert "USER node\n" in generate(analysis, changed)["Dockerfile"]


def test_scripts_of_the_installation_get_the_code(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                {"start": "node index.js", "postinstall": "patch-package"},
                express="^5.1.0",
            ),
            "pnpm-lock.yaml": "lockfileVersion: 9.0\n",
            "index.js": "app.listen(3000)\n",
        },
    )
    lines = generate(analysis)["Dockerfile"].splitlines()
    assert lines[2] == "RUN corepack enable"
    copy = lines.index("COPY --chown=node:node . .")
    assert lines[copy + 1] == "RUN pnpm install --frozen-lockfile"


SCHEMA = 'datasource db {\n  provider = "%s"\n  url = env("SHOP_DATABASE")\n}\n'


@pytest.mark.parametrize(
    ("provider", "databases"),
    [
        ("postgresql", ["PostgreSQL"]),
        ("mysql", ["MySQL"]),
        ("mongodb", ["MongoDB"]),
        ("sqlite", ["SQLite"]),
        ("oracle", []),
    ],
)
def test_prisma_names_its_database(tmp_path, provider, databases):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                {"start": "node dist/index.js", "build": "tsc"},
                dev={"prisma": "^6.2.1"},
                express="^5.1.0",
            ),
            "prisma/schema.prisma": SCHEMA % provider,
        },
    )
    dockerfile = generate(analysis)["Dockerfile"]
    assert analysis.detected_databases == databases
    assert "RUN apk add --no-cache openssl\n" in dockerfile
    assert "RUN npx prisma generate && npm run build\n" in dockerfile
    names = analysis.analysis_json["project_profile"]["environment_variables"]
    assert names == ["SHOP_DATABASE"]


def test_prisma_without_a_schema_means_postgresql(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                {"start": "node index.js"}, dev={"prisma": "^6.2.1"}, express="^5.1.0"
            )
        },
    )
    assert analysis.detected_databases == ["PostgreSQL"]
    assert "prisma" not in generate(analysis)["Dockerfile"]


@pytest.mark.parametrize("script", ["build", "postinstall"])
def test_prisma_client_is_only_generated_once(tmp_path, script):
    scripts = {"start": "node dist/index.js", "build": "tsc"}
    scripts[script] = "prisma generate && tsc"
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                scripts, dev={"prisma": "^6.2.1"}, express="^5.1.0"
            ),
            "prisma/schema.prisma": SCHEMA % "mysql",
        },
    )
    assert "npx prisma" not in generate(analysis)["Dockerfile"]


def test_next_runs_as_a_server(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(NEXT_SCRIPTS, next="15.1.3", pg="^8.13.1"),
            "app/api/route.ts": "const key = process.env.STRIPE_KEY;\nconst url = process.env.DATABASE_URL;\n",
            **LOCK,
        },
    )
    files = generate(analysis)
    dockerfile = files["Dockerfile"]
    assert "nginx" not in dockerfile
    assert 'RUN npm run build\nEXPOSE 3000\nCMD ["sh", "-c", "npm start"]' in dockerfile
    frontend = yaml.safe_load(files["docker-compose.yml"])["services"]["frontend"]
    assert frontend["ports"] == ["5173:3000"]
    assert "DATABASE_URL" in frontend["environment"]
    assert frontend["depends_on"] == {"postgres": {"condition": "service_healthy"}}
    deployment = yaml.safe_load(files["k8s/frontend-deployment.yaml"])["spec"]
    pod = deployment["template"]["spec"]
    assert deployment["replicas"] == 2
    assert pod["securityContext"]["runAsUser"] == 1000
    assert "readOnlyRootFilesystem" not in pod["containers"][0]["securityContext"]
    assert "STRIPE_KEY=" in files[".env.example"]
    assert "a Next.js server started with `npm start`" in files["README.md"]


def test_next_without_settings_or_scripts(tmp_path):
    files = generate(analyze(tmp_path, {"package.json": package_json(next="15.1.3")}))
    assert "RUN npx next build\n" in files["Dockerfile"]
    assert 'CMD ["sh", "-c", "npx next start"]' in files["Dockerfile"]
    assert "envFrom" not in files["k8s/frontend-deployment.yaml"]


def test_next_uses_the_port_of_its_start_script(tmp_path):
    scripts = {**NEXT_SCRIPTS, "start": "next start -p 4000"}
    files = generate(
        analyze(tmp_path, {"package.json": package_json(scripts, next="15.1.3")})
    )
    assert "EXPOSE 4000\n" in files["Dockerfile"]
    assert "ENV PORT" not in files["Dockerfile"]


def test_next_with_its_own_server_is_one_app(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                {"build": "next build", "start": "node server.js"},
                next="15.1.3",
                express="^5.1.0",
            ),
            "server.js": "server.listen(process.env.PORT || 3300)\n",
        },
    )
    dockerfile = generate(analysis)["Dockerfile"]
    assert analysis.detected_project_type == "frontend"
    assert "RUN npm run build\nEXPOSE 3300\n" in dockerfile


@pytest.mark.parametrize("secret", [None, "SESSION_KEY"])
def test_next_with_a_backend_only_gets_settings_it_reads(tmp_path, secret):
    code = f"process.env.{secret}" if secret else "1"
    files = generate(
        analyze(
            tmp_path,
            {
                "web/package.json": package_json(NEXT_SCRIPTS, next="15.1.3"),
                "web/app/page.tsx": f"const a = {code};\nfetch(process.env.NEXT_PUBLIC_API_URL)\n",
                "backend/requirements.txt": "fastapi\nuvicorn\nasyncpg\n",
                "backend/main.py": "app = FastAPI()\n",
            },
        )
    )
    frontend = yaml.safe_load(files["docker-compose.yml"])["services"]["frontend"]
    started = {"condition": "service_started"}
    healthy = {"condition": "service_healthy"}
    dependencies = {"backend": started, "postgres": healthy} if secret else ["backend"]
    assert frontend["depends_on"] == dependencies
    assert ("envFrom" in files["k8s/frontend-deployment.yaml"]) == bool(secret)
    assert "ARG NEXT_PUBLIC_API_URL\nRUN npm run build\n" in files["web/Dockerfile"]


def test_next_with_sqlite_runs_once(tmp_path):
    analysis = analyze(
        tmp_path,
        {
            "package.json": package_json(
                NEXT_SCRIPTS, dev={"prisma": "^6.2.1"}, next="15.1.3"
            ),
            "prisma/schema.prisma": SCHEMA % "sqlite",
        },
    )
    files = generate(analysis)
    assert "  replicas: 1\n" in files["k8s/frontend-deployment.yaml"]
    assert "SQLite stores data inside the frontend container" in files["README.md"]


def test_next_that_exports_files_uses_nginx(tmp_path):
    files = generate(
        analyze(
            tmp_path,
            {
                "package.json": package_json(NEXT_SCRIPTS, next="15.1.3"),
                "next.config.mjs": "export default { output: 'export' }\n",
            },
        )
    )
    dockerfile = files["Dockerfile"]
    assert "COPY --from=build /app/out /usr/share/nginx/html\n" in dockerfile
    assert "try_files $uri $uri.html $uri/ =404;" in dockerfile


def test_older_analysis_of_next_starts_the_server(tmp_path):
    analysis = analyze(
        tmp_path, {"package.json": package_json(NEXT_SCRIPTS, next="15.1.3")}
    )
    frontend = analysis.analysis_json["project_profile"]["frontend"]
    frontend["start_command"] = "nginx -g 'daemon off;'"
    for key in ("port_default", "server_env"):
        del frontend[key]
    profile = analysis.analysis_json["project_profile"]
    profile["environment_variables"] = ["MAIL_HOST", "NODE_ENV", "PORT"]
    files = generate(analysis)
    assert 'EXPOSE 3000\nCMD ["sh", "-c", "npm start"]' in files["Dockerfile"]
    assert files[".env.example"].splitlines()[1:] == [
        "MAIL_HOST=replace-with-secure-value"
    ]


@pytest.mark.parametrize(
    ("tool", "version", "folder", "build"),
    [
        ("react-scripts", "5.0.1", "build", "npm run build"),
        (
            "react-scripts",
            "^4.0.3",
            "build",
            "NODE_OPTIONS=--openssl-legacy-provider npm run build",
        ),
        ("@vue/cli-service", "~5.0.0", "dist", "npm run build"),
    ],
)
def test_webpack_frontends_become_static_files(tmp_path, tool, version, folder, build):
    analysis = analyze(
        tmp_path,
        {"package.json": json.dumps({"devDependencies": {tool: version}}), **LOCK},
    )
    dockerfile = generate(analysis)["Dockerfile"]
    assert analysis.detected_project_type == "frontend"
    assert f"RUN {build}\n" in dockerfile
    assert f"COPY --from=build /app/{folder} /usr/share/nginx/html\n" in dockerfile


def test_page_refresh_opens_the_app(tmp_path):
    dockerfile = generate(
        analyze(tmp_path, {"package.json": package_json(vite="^7.2.7")})
    )["Dockerfile"]
    rule = "RUN sed -i 's|location / {|& try_files $uri $uri/ /index.html;|' /etc/nginx/conf.d/default.conf"
    lines = dockerfile.splitlines()
    assert lines.index(rule) < lines.index("USER 10001")


def test_vite_stays_the_frontend_next_to_another_one(tmp_path):
    vite = package_json({"build": "vite build"}, vite="^7.2.7")
    detection = detect_project(
        write_files(
            tmp_path,
            {
                "frontend/package.json": vite,
                "docs/package.json": json.dumps(
                    {"dependencies": {"react-scripts": "5.0.1"}}
                ),
            },
        )
    )
    assert detection["frontend_path"] == "frontend"
    assert "output_dir" not in detection["frontend_runtime"]


APPLICATION = "@angular-devkit/build-angular:application"


@pytest.mark.parametrize(
    ("build", "folder"),
    [
        ({"builder": APPLICATION, "options": {}}, "dist/admin/browser"),
        (
            {"builder": APPLICATION, "options": {"outputPath": "dist/web"}},
            "dist/web/browser",
        ),
        (
            {
                "builder": APPLICATION,
                "options": {"outputPath": {"base": "dist", "browser": ""}},
            },
            "dist",
        ),
        (
            {
                "builder": "@angular-devkit/build-angular:browser",
                "options": {"outputPath": "dist/admin"},
            },
            "dist/admin",
        ),
        (
            {"builder": APPLICATION, "options": {"outputPath": "../; rm -rf"}},
            "dist",
        ),
    ],
)
def test_angular_output_folder(tmp_path, build, folder):
    projects = {
        "shared": {"projectType": "library"},
        "admin": {"projectType": "application", "architect": {"build": build}},
    }
    write_files(tmp_path, {"angular.json": json.dumps({"projects": projects})})
    assert angular_output_folder(tmp_path) == folder


def test_angular_app_becomes_static_files(tmp_path):
    build = {"builder": APPLICATION, "options": {}}
    projects = {"admin": {"targets": {"build": build}}}
    analysis = analyze(
        tmp_path,
        {
            "package.json": json.dumps(
                {
                    "scripts": {"build": "ng build"},
                    "dependencies": {"@angular/core": "^19.0.0"},
                    "devDependencies": {"@angular/cli": "^19.0.0"},
                }
            ),
            "angular.json": json.dumps({"projects": projects}),
        },
    )
    assert analysis.detected_stack == ["Angular"]
    assert "/app/dist/admin/browser /usr" in generate(analysis)["Dockerfile"]


def test_unreadable_angular_settings_use_the_default_folder(tmp_path):
    write_files(tmp_path, {"angular.json": "{"})
    assert angular_output_folder(tmp_path) == "dist"
