from logging.config import fileConfig
from time import sleep

from alembic import context
from sqlalchemy import Engine, engine_from_config, make_url, pool
from sqlalchemy.exc import OperationalError

from app.core.config import settings
from app.core.database import Base
from app import models  # noqa: F401

config = context.config
# Escape percent signs for ConfigParser while preserving encoded URL components.
config.set_main_option("sqlalchemy.url", settings.DATABASE_URL.replace("%", "%%"))

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# What PostgreSQL answers when it waited longer than lock_timeout.
TABLE_IN_USE = "55P03"
# Together about two minutes. The longest request, a push to GitHub, ends before that.
TRIES = 12
PAUSE_SECONDS = 5


def run_migrations_offline() -> None:
    context.configure(
        url=settings.DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def _connect_args() -> dict:
    """Give up after a few seconds when somebody uses a table.

    A change that waits for a table makes every later request wait behind it.
    """
    is_postgres = make_url(settings.DATABASE_URL).get_backend_name() == "postgresql"
    return {"options": "-c lock_timeout=5s"} if is_postgres else {}


def _migrate(connectable: Engine) -> None:
    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, compare_type=True
        )
        with context.begin_transaction():
            context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
        connect_args=_connect_args(),
    )
    for tries_left in reversed(range(TRIES)):
        try:
            return _migrate(connectable)
        except OperationalError as exc:
            in_use = getattr(exc.orig, "pgcode", None) == TABLE_IN_USE
            if not in_use or not tries_left:
                raise
        # Nothing was changed yet: all steps belong to one transaction.
        sleep(PAUSE_SECONDS)


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
