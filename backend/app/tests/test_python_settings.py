"""Variables that a Python app reads through a settings library."""

import pytest

from app.services.python_settings_service import settings_variables
from app.tests.sample_repositories import analyze, generate

PYDANTIC = "from pydantic_settings import BaseSettings, SettingsConfigDict\n"
DECOUPLE = "from decouple import config\n"
ENVIRON = "import environ\nenv = environ.Env(DEBUG=(bool, False))\n"
ENV_EXAMPLE = ".env.example"


def needed(*texts: str) -> set[str]:
    return {name for name, needed in settings_variables(texts).items() if needed}


def optional(*texts: str) -> set[str]:
    return {name for name, needed in settings_variables(texts).items() if not needed}


def settings_class(*lines: str, bases: str = "BaseSettings") -> str:
    body = "".join(f"    {line}\n" for line in lines)
    return f"{PYDANTIC}\nclass Settings({bases}):\n{body}\nsettings = Settings()\n"


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("stripe_key: str", "STRIPE_KEY"),
        ("STRIPE_KEY: str  # from the dashboard", "STRIPE_KEY"),
        ("stripe_key: SecretStr = Field(...)", "STRIPE_KEY"),
        ("stripe_key: str = Field(description='The key')", "STRIPE_KEY"),
        ("stripe_key: str = Field(alias='PAYMENT_KEY')", "PAYMENT_KEY"),
        ("stripe_key: str = Field(..., env='PAYMENT_KEY')", "PAYMENT_KEY"),
        (
            "stripe_key: str = Field(validation_alias=AliasChoices('PAYMENT_KEY', 'KEY'))",
            "PAYMENT_KEY",
        ),
        ("stripe_key: Annotated[str, Field(alias='PAYMENT_KEY')]", "PAYMENT_KEY"),
        ("workers: int", "WORKERS"),
        ("origins: dict[str, list[str]]", "ORIGINS"),
        # The app starts without this one, but with a key that everybody can read.
        ("secret_key: str = 'x'", "SECRET_KEY"),
        ("stripe_key: str | None = None", "STRIPE_KEY"),
    ],
)
def test_a_field_of_a_settings_class(line, name):
    assert needed(settings_class(line)) == {name}


@pytest.mark.parametrize(
    "line",
    [
        "token_minutes: int = 30",
        "algorithm: str = 'HS256'",
        "app_name: str = Field('Shop', max_length=40)",
        "app_name: str = Field(default='Shop')",
        "origins: list[str] = Field(default_factory=list)",
        "key_length_of_token: int = Field(default=32)",
    ],
)
def test_a_default_that_works_stays(line):
    found = settings_variables([settings_class(line)])
    assert list(found.values()) == [False]


def test_what_is_no_variable_in_a_settings_class():
    text = settings_class(
        '"""Settings.',
        "",
        "    not_a_field: str",
        '"""',
        "model_config = SettingsConfigDict(",
        "    env_file='.env',",
        ")",
        "kind: ClassVar[str] = 'web'",
        "_cache: dict",
        "",
        "@property",
        "def address(self) -> str:",
        "    inner: str = self.host",
        "    return inner",
    )
    assert settings_variables([text]) == {}


def test_fields_over_several_lines():
    text = settings_class(
        "stripe_key: str = Field(",
        "    ...,",
        "    description='a: b',",
        ")",
        "origins: list[str] = [",
        "    'https://example.com',",
        "]",
        "mail_host: str",
    )
    assert needed(text) == {"STRIPE_KEY", "MAIL_HOST"}
    assert optional(text) == {"ORIGINS"}


@pytest.mark.parametrize(
    "setting",
    [
        "model_config = SettingsConfigDict(env_prefix='SHOP_')",
        "model_config = {'env_file': '.env'} | dict(env_prefix='SHOP_')",
        "class Config:\n        env_prefix = 'SHOP_'",
    ],
)
def test_a_prefix_belongs_to_every_field_without_an_alias(setting):
    text = settings_class(setting, "mail_host: str", "key: str = Field(alias='KEY')")
    assert needed(text) == {"SHOP_MAIL_HOST", "KEY"}


def test_case_matters_when_the_class_says_so():
    config = "model_config = SettingsConfigDict(case_sensitive=True)"
    assert needed(settings_class(config, "mail_host: str")) == {"mail_host"}


def test_classes_that_build_on_each_other_in_several_files():
    base = f"{PYDANTIC}\nclass Base(BaseSettings):\n    mail_host: str\n"
    shop = (
        "from enum import Enum\nfrom core import Base\n\n"
        "class Mode(str, Enum):\n    live: str = 'live'\n\n"
        "class Database(BaseModel):\n    user_name: str\n\n"
        "class Shop(Base):\n    mode: Mode\n    database: Database\n    stripe_key: str\n\n"
        "class Order(BaseModel):\n    customer: str\n"
    )
    assert needed(shop, base) == {"MAIL_HOST", "MODE", "STRIPE_KEY"}


def test_models_without_a_settings_class_are_left_alone():
    assert settings_variables(["class Order(BaseModel):\n    customer: str\n"]) == {}


@pytest.mark.parametrize(
    ("call", "name"),
    [
        ("config('STRIPE_KEY')", "STRIPE_KEY"),
        ("config(\n    'STRIPE_KEY',\n    cast=str,\n)", "STRIPE_KEY"),
        ("config('STRIPE_KEY', default='')", "STRIPE_KEY"),
        ("config('MAIL_PORT', cast=int)", "MAIL_PORT"),
    ],
)
def test_calls_of_decouple(call, name):
    assert needed(f"{DECOUPLE}VALUE = {call}\n") == {name}


@pytest.mark.parametrize(
    "call",
    [
        "config('DEBUG', default=False, cast=bool)",
        "config('MAIL_HOST', 'localhost')",
        "config('TOKEN', default=0, cast=int)",
    ],
)
def test_calls_of_decouple_with_a_default_that_works(call):
    text = f"{DECOUPLE}VALUE = {call}\n"
    assert needed(text) == set()
    assert len(optional(text)) == 1


def test_calls_of_environ():
    text = (
        f"{ENVIRON}SECRET_KEY = env('SECRET_KEY')\nDEBUG = env('DEBUG')\n"
        "HOSTS = env.list('ALLOWED_HOSTS', default=[])\nPORT = env.int('MAIL_PORT')\n"
        "DATABASES = {'default': env.db()}\n"
    )
    assert needed(text) == {"SECRET_KEY", "MAIL_PORT", "DATABASE_URL"}
    assert optional(text) == {"DEBUG", "ALLOWED_HOSTS"}


def test_the_same_names_without_the_library_mean_something_else():
    assert settings_variables(["config('SITE')\nenv('SITE')\n"]) == {}


def test_a_long_or_unfinished_file_ends_the_search_soon():
    text = settings_class("a: str = (" + "(" * 50_000, "b" * 50_000 + ": str")
    spaces = f"class A{' ' * 190_000}"
    assert settings_variables([text, f"{DECOUPLE}config('A', " + "(" * 50_000, spaces])


def test_the_files_name_what_the_app_needs(tmp_path):
    files = {
        "requirements.txt": "fastapi\nuvicorn\npydantic-settings\npsycopg2-binary\n",
        "app/main.py": "from fastapi import FastAPI\napp = FastAPI()\n",
        "app/config.py": settings_class(
            "postgres_server: str = 'localhost'",
            "stripe_key: str",
            "token_minutes: int = 30",
            "port: int = 8000",
        ),
        "tests/test_config.py": settings_class("only_in_tests: str"),
    }
    analysis = analyze(tmp_path, files)
    names = analysis.analysis_json["project_profile"]["environment_variables"]
    assert names == ["POSTGRES_SERVER", "STRIPE_KEY"]
    generated = generate(analysis)
    assert "\nSTRIPE_KEY=" in generated[ENV_EXAMPLE]
    assert "POSTGRES_SERVER: postgres\n" in generated["docker-compose.yml"]


def test_the_address_of_redis_replaces_a_local_default(tmp_path):
    files = {
        "requirements.txt": "flask\nredis\npython-decouple\n",
        "app.py": f"{DECOUPLE}from flask import Flask\napp = Flask(__name__)\n"
        "host = config('REDIS_HOST', default='localhost')\n",
    }
    compose = generate(analyze(tmp_path, files))["docker-compose.yml"]
    assert "REDIS_HOST: redis\n" in compose
