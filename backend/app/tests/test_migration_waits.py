"""A migration does not hold up the whole site when a table is in use."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy
from alembic import command
from alembic.config import Config
from sqlalchemy.exc import OperationalError

from app.core.config import settings

BACKEND = Path(__file__).parents[2]
IN_USE, AWAY = "55P03", "08006"


@pytest.fixture
def start(monkeypatch):
    """Runs the migrations on a database that refuses with these answers, one for each try."""
    pauses, arguments = [], []

    def run(*codes):
        answers = iter(codes)

        def connect():
            reason = SimpleNamespace(pgcode=next(answers))
            raise OperationalError("ALTER TABLE", {}, reason)

        def engine(*_, **options):
            arguments.append(options["connect_args"])
            return SimpleNamespace(connect=connect)

        monkeypatch.setattr(sqlalchemy, "engine_from_config", engine)
        config = Config()
        config.set_main_option("script_location", str(BACKEND / "alembic"))
        with pytest.raises(OperationalError) as failure:
            command.upgrade(config, "head")
        return failure.value.orig.pgcode

    monkeypatch.setattr("time.sleep", pauses.append)
    return SimpleNamespace(run=run, pauses=pauses, arguments=arguments)


def test_a_table_in_use_is_tried_again_for_two_minutes(start):
    assert start.run(*[IN_USE] * 12) == IN_USE
    assert start.pauses == [5] * 11


def test_any_other_problem_ends_it_at_once(start):
    assert start.run(IN_USE, AWAY) == AWAY
    assert start.pauses == [5]


@pytest.mark.parametrize(
    ("address", "expected"),
    [
        ("postgresql://app@db/shop", {"options": "-c lock_timeout=5s"}),
        ("sqlite:///shop.db", {}),
    ],
)
def test_only_postgresql_knows_the_limit(start, monkeypatch, address, expected):
    monkeypatch.setattr(settings, "DATABASE_URL", address)
    start.run(AWAY)
    assert start.arguments == [expected]
