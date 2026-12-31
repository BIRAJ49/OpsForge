"""Databases, settings and files of Go and Java apps."""

import re
from pathlib import Path

GO_DATABASES = {
    "PostgreSQL": (
        "github.com/lib/pq",
        "github.com/jackc/pgx",
        "gorm.io/driver/postgres",
        "github.com/go-pg/pg",
    ),
    "MySQL": ("github.com/go-sql-driver/mysql", "gorm.io/driver/mysql"),
    "MongoDB": ("go.mongodb.org/mongo-driver",),
    "SQLite": (
        "github.com/mattn/go-sqlite3",
        "gorm.io/driver/sqlite",
        "modernc.org/sqlite",
        "github.com/glebarez/sqlite",
    ),
}
GO_CACHES = (
    "github.com/redis/go-redis",
    "github.com/go-redis/redis",
    "github.com/gomodule/redigo",
)
JAVA_DATABASES = {
    "PostgreSQL": ("org.postgresql",),
    "MySQL": ("mysql-connector", "mariadb-java-client"),
    "MongoDB": ("data-mongodb",),
}
SPRING = "org.springframework.boot"
# Spring reads its database address from settings of its own.
SPRING_DATABASE_SCHEME = "jdbc:postgresql"
# Folders that a Go program opens while it runs. The build does not put them into the program.
GO_FOLDERS = ("templates", "static", "public", "views", "assets", "web", "migrations")
GO_LISTEN = re.compile(r"""["'`](?:0\.0\.0\.0)?:(\d{4,5})["'`]""")
GO_PORT_DEFAULT = re.compile(r'"PORT"[\s\S]{0,120}?":?(\d{4,5})"')
GO_READS_PORT = '"PORT"'


def _named(packages: dict[str, tuple[str, ...]], text: str) -> set[str]:
    return {
        database
        for database, names in packages.items()
        if any(name in text for name in names)
    }


def _direct_requirements(module: str) -> str:
    """go.mod also lists what other packages need, for example for their own tests."""
    return "\n".join(line for line in module.splitlines() if "// indirect" not in line)


def go_databases(module: str) -> set[str]:
    return _named(GO_DATABASES, _direct_requirements(module))


def go_uses_redis(module: str) -> bool:
    text = _direct_requirements(module)
    return any(name in text for name in GO_CACHES)


def java_databases(build_files: str) -> set[str]:
    return _named(JAVA_DATABASES, build_files)


def go_port(program: str, packages: list[str]) -> int | None:
    """The port in the program itself, or the only one in the packages it uses."""
    for pattern in (GO_LISTEN, GO_PORT_DEFAULT):
        match = pattern.search(program)
        if match:
            return int(match.group(1))
    found = {
        port
        for text in packages
        for pattern in (GO_LISTEN, GO_PORT_DEFAULT)
        for port in pattern.findall(text)
    }
    return int(found.pop()) if len(found) == 1 else None


def _opens(folder: str, text: str) -> bool:
    if f"go:embed {folder}" in text:
        return False
    starts = (f'"{folder}/', f'"{folder}"', f'"./{folder}', f'file://{folder}"')
    return any(start in text for start in starts)


def go_runtime(directory: Path, sources: list[str], port: int | None) -> dict:
    """The settings that only some programs need, so that the others stay without them."""
    text = "\n".join(sources)
    runtime: dict = {}
    if GO_READS_PORT in text:
        runtime["port_default"] = port
    folders = [
        folder
        for folder in GO_FOLDERS
        if (directory / folder).is_dir() and _opens(folder, text)
    ]
    if folders:
        runtime["asset_folders"] = folders
    return runtime
