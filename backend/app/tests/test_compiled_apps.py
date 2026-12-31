"""Databases, settings and files of uploaded Go and Java apps."""

import pytest
import yaml

from app.tests.sample_repositories import analyze, generate

GO_MOD = "module shop\n\ngo 1.24\n\nrequire (\n{})\n"
GO_MAIN = "package main\n\nfunc main() {\n%s}\n"
SPRING = "plugins { id 'org.springframework.boot' version '3.4.1' }\n"


def backend_environment(files: dict[str, str]) -> dict[str, str]:
    deployment = yaml.safe_load(files["k8s/backend-deployment.yaml"])
    container = deployment["spec"]["template"]["spec"]["containers"][0]
    return {item["name"]: item.get("value") for item in container.get("env", [])}


def test_go_app_gets_its_database_port_and_folders(tmp_path):
    port = '\tport := os.Getenv("PORT")\n\tif port == "" {\n\t\tport = "9000"\n\t}\n'
    code = (
        '\tr.LoadHTMLGlob("templates/*")\n\tr.Static("/x", "./static")\n'
        + port
        + '\tdsn := os.Getenv("DATABASE_URL")\n\tkey := os.Getenv("API_KEY")\n'
    )
    analysis = analyze(
        tmp_path,
        {
            "go.mod": GO_MOD.format(
                "\tgithub.com/lib/pq v1.10.9\n"
                "\tgithub.com/redis/go-redis/v9 v9.7.0\n"
                "\tgithub.com/go-sql-driver/mysql v1.8.1 // indirect\n"
            ),
            "main.go": GO_MAIN % code,
            "templates/index.html": "",
            "static/app.css": "",
            "migrations/1.sql": "",
        },
    )
    files = generate(analysis)
    assert analysis.detected_databases == ["PostgreSQL"]
    assert analysis.detected_cache == ["Redis"]
    assert backend_environment(files)["DATABASE_URL"].endswith("shop?sslmode=disable")
    dockerfile = files["Dockerfile"]
    assert "COPY --from=build /src/templates ./templates\n" in dockerfile
    assert "COPY --from=build /src/static ./static\nUSER app\n" in dockerfile
    assert "migrations" not in dockerfile
    assert "EXPOSE 9000\n" in dockerfile
    assert "ENV PORT" not in dockerfile
    assert "API_KEY=" in files[".env.example"]


@pytest.mark.parametrize(
    ("files", "port", "setting"),
    [
        ({"main.go": GO_MAIN % '\tlisten(":" + os.Getenv("PORT"))\n'}, 8080, True),
        (
            {
                "cmd/server/main.go": GO_MAIN % "",
                "internal/app.go": 'package internal\n\nvar address = ":9090"\n',
            },
            9090,
            False,
        ),
        (
            {
                "main.go": GO_MAIN % "",
                "a.go": 'package a\n\nvar one = ":9090"\n',
                "b.go": 'package b\n\nvar two = ":9091"\n',
            },
            8080,
            False,
        ),
    ],
)
def test_go_port(tmp_path, files, port, setting):
    dockerfile = generate(analyze(tmp_path, {"go.mod": "module shop\n", **files}))[
        "Dockerfile"
    ]
    assert f"EXPOSE {port}\n" in dockerfile
    assert (f"ENV PORT={port}\n" in dockerfile) == setting


def test_go_folder_inside_the_program_is_not_copied(tmp_path):
    code = '//go:embed static\nvar files embed.FS\n\nvar page = "static/a.html"\n'
    files = {
        "go.mod": "module shop\n",
        "main.go": GO_MAIN % "" + code,
        "static/a.html": "",
    }
    assert "static" not in generate(analyze(tmp_path, files))["Dockerfile"]


@pytest.mark.parametrize(
    ("build", "settings"),
    [
        ("dependencies { runtimeOnly 'org.postgresql:postgresql' }\n", ""),
        ("", "spring.datasource.url=jdbc:postgresql://localhost:5432/shop\n"),
    ],
)
def test_spring_gets_its_own_database_settings(tmp_path, build, settings):
    analysis = analyze(
        tmp_path,
        {
            "build.gradle": SPRING + build,
            "src/main/resources/application.properties": settings
            + "mail.key=${MAIL_KEY}\n",
            "src/main/java/App.java": 'String a = System.getenv("API_KEY");\n',
            "src/test/resources/application.properties": "x=${ONLY_FOR_TESTS}\n",
        },
    )
    files = generate(analysis)
    environment = backend_environment(files)
    assert environment["SPRING_DATASOURCE_URL"] == (
        "jdbc:postgresql://shop-postgres:5432/shop"
    )
    assert environment["SPRING_DATASOURCE_USERNAME"] == "postgres"
    assert environment["SPRING_DATASOURCE_PASSWORD"] == "$(POSTGRES_PASSWORD)"
    assert "DATABASE_URL" not in environment
    assert "# SPRING_DATASOURCE_URL, " in files[".env.example"]
    names = analysis.analysis_json["project_profile"]["environment_variables"]
    assert names == ["API_KEY", "MAIL_KEY"]


def test_other_java_apps_get_the_usual_address(tmp_path):
    build = "dependencies { implementation 'org.postgresql:postgresql:42.7.4' }\n"
    environment = backend_environment(
        generate(analyze(tmp_path, {"build.gradle": build}))
    )
    assert environment["DATABASE_URL"].startswith("postgresql://postgres:")


def test_java_with_mysql_names_the_missing_server(tmp_path):
    pom = "<project><artifactId>mysql-connector-j</artifactId></project>"
    analysis = analyze(tmp_path, {"pom.xml": pom})
    assert analysis.detected_databases == ["MySQL"]
    assert (
        "MySQL was detected but is not provisioned" in generate(analysis)["README.md"]
    )
