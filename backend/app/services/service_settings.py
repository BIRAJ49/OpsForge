"""The names under which an app looks for its database and for Redis.

One address is enough for many apps. Others read the host, the user and the password one
by one, and do not start without them.
"""

DATABASE_ENDINGS = {
    "HOST": "host",
    "HOSTNAME": "host",
    "SERVER": "host",
    "PORT": "port",
    "USER": "user",
    "USERNAME": "user",
    "PASSWORD": "password",
    "PASS": "password",
    "NAME": "name",
    "DATABASE": "name",
    "DB": "name",
    "URL": "url",
    "URI": "url",
}
POSTGRES_PREFIXES = ("POSTGRES_", "POSTGRESQL_", "PG_", "PG")
# With a second database in the project, these could belong to either of them.
COMMON_PREFIXES = ("DB_", "DATABASE_", "SQL_", "SQLALCHEMY_DATABASE_")
REDIS_PARTS = {
    "REDIS_URL": "url",
    "REDIS_URI": "url",
    "CACHE_REDIS_URL": "url",
    "CELERY_BROKER": "url",
    "CELERY_BROKER_URL": "url",
    "CELERY_RESULT_BACKEND": "url",
    "REDIS_HOST": "host",
    "REDIS_HOSTNAME": "host",
    "REDIS_PORT": "port",
    "REDIS_PASSWORD": "password",
    "REDIS_DB": "number",
}


def database_parts(names: list[str], *, only_database: bool) -> dict[str, str]:
    """The variables about PostgreSQL, and what each of them stands for."""
    prefixes = POSTGRES_PREFIXES + (COMMON_PREFIXES if only_database else ())
    known = {
        f"{prefix}{ending}": part
        for prefix in prefixes
        for ending, part in DATABASE_ENDINGS.items()
    }
    return {name: known[name] for name in names if name in known}


def redis_parts(names: list[str]) -> dict[str, str]:
    return {name: REDIS_PARTS[name] for name in names if name in REDIS_PARTS}


def redis_values(parts: dict[str, str], host: str) -> dict[str, str]:
    """The Redis next to the app has no password."""
    values = {
        "url": f"redis://{host}:6379/0",
        "host": host,
        "port": "6379",
        "password": "",
        "number": "0",
    }
    return {name: values[part] for name, part in {"REDIS_URL": "url", **parts}.items()}
