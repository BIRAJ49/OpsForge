"""The usual forms of tokens and passwords are found, and stay out of everything that is kept."""

import json

import pytest
from sqlalchemy import select

from app.core.database import SessionLocal
from app.models.chatbot import ChatTurn
from app.services.ai_service import sanitize_ai_text
from app.services.chatbot.redaction import redact
from app.services.secret_scanner_service import (
    MASK,
    masked_env_vars,
    scan_text_for_secrets,
)
from app.tests.test_chatbot_attachments import ask, seen
from app.tests.test_chatbot_foundation import enabled, start, token_for

__all__ = ["enabled", "seen"]

# The values are put together here, so that no scanner takes them for real ones.
BODY = "a1B2c3D4e5" * 6
VALUE = "-".join(["blue", "tractor", "71"])
TOKENS = {
    "github": "github_pat_" + BODY[:30],
    "aws": "ASIA" + "Q7" * 8,
    "gitlab": "glpat-" + BODY[:20],
    "openai": "sk-" + "proj-" + BODY[:40],
    "older openai": "sk-" + BODY[:48],
    "anthropic": "sk-" + "ant-api03-" + BODY[:40],
    "openrouter": "sk-" + "or-v1-" + BODY[:40],
    "slack": "xoxb-" + "1234567890-" + BODY[:20],
    "slack address": "hooks.slack.com/" + "services/T01/B02/" + BODY[:20],
    "stripe": "sk_" + "live_" + BODY[:24],
    "google": "AI" + "za" + BODY[:35],
    "npm": "npm_" + BODY[:36],
    "sendgrid": "SG." + BODY[:22] + "." + BODY[:43],
    "telegram": "123456789:" + "AA" + BODY[:33],
    "age": "AGE-SECRET-" + "KEY-1" + "Q7" * 29,
}
ASSIGNMENTS = [
    "DB_PASS={}",
    "DB_PWD={}",
    "Server=db;Uid=app;Pwd={};",
    "passphrase: {}",
    "x-api-key: {}",
    "SECRET_KEY_BASE={}",
    "JWT_SIGNING_KEY={}",
    "ENCRYPTION_KEY={}",
    "APP_KEY={}",
    "REDIS_URL=redis://:{}@cache:6379/0",
    "- name: DB_PASSWORD\n  value: {}",
    "- name: DB_PASSWORD\n  value: '{}'",
    '{{"name": "DB_PASSWORD", "value": "{}"}}',
]
COMMANDS = ["mysql -u root -p{} shop", "curl -u ada:{} https://ops.example"]
HARMLESS = [
    "3 tests pass: all of them",
    "PWD=/home/app",
    "key: app.kubernetes.io/name",
    "- name: LOG_LEVEL\n  value: debug",
    "- name: DB_PASSWORD\n  valueFrom:\n    secretKeyRef:\n      name: shop\n      key: password",
    "docker run --name mysql -p3306:3306 mysql",
    "curl --user-agent check https://ops.example",
    "task-sk-overview-of-everything-in-this-project",
    "bypass: enabled",
]


@pytest.mark.parametrize("token", TOKENS.values(), ids=TOKENS)
def test_known_tokens_are_found_everywhere(token):
    masked, warnings = scan_text_for_secrets(f"call({token!r})", "src/app.py")
    assert warnings == ["Secret detected and masked in src/app.py"]
    assert token not in masked
    assert token not in redact(f"failed with {token} at start")


@pytest.mark.parametrize("line", ASSIGNMENTS)
def test_named_values_are_found_in_configuration(line):
    text = line.format(VALUE)
    masked, warnings = scan_text_for_secrets(text, "deploy/config.yaml")
    assert len(warnings) == 1
    assert VALUE not in masked
    assert VALUE not in redact(text)


@pytest.mark.parametrize("line", COMMANDS)
def test_passwords_of_commands_are_hidden(line):
    hidden = redact(line.format(VALUE))
    assert VALUE not in hidden
    assert hidden.startswith(line.split("{}")[0])


@pytest.mark.parametrize("line", HARMLESS)
def test_usual_lines_stay_readable(line):
    assert scan_text_for_secrets(line, "deploy/config.yaml") == (line, [])
    assert redact(line) == line


@pytest.mark.parametrize(
    ("line", "found"),
    [
        ('os.getenv("DB_PASSWORD", "{}")', True),
        ("os.environ.get('API_TOKEN', '{}')", True),
        ('os.getenv("DB_PASSWORD", "changeme")', False),
        ('os.getenv("LOG_FORMAT", "{}")', False),
        ('os.getenv("DB_PASSWORD")', False),
    ],
)
def test_a_default_in_the_code_counts_as_a_secret(line, found):
    _, warnings = scan_text_for_secrets(line.format(VALUE), "src/app.py")
    assert bool(warnings) is found


@pytest.mark.parametrize("path", ["tests/values.yaml", "README.md"])
def test_examples_in_tests_and_guides_are_no_secrets(path):
    text = f"- name: DB_PASSWORD\n  value: {VALUE}"
    assert scan_text_for_secrets(text, path) == (text, [])


def test_an_attached_file_is_saved_without_its_secrets(client, enabled, seen):
    lines = [*TOKENS.values(), *(line.format(VALUE) for line in ASSIGNMENTS)]
    person = token_for(client, "secret-forms@example.com")
    conversation = start(client, person)["id"]
    content = "\n".join(["Error: the container stopped", *lines])
    question = f"Why does it stop? I use {TOKENS['github']}"
    answer = ask(
        client, person, conversation, question, name="app.log", content=content
    )
    assert answer.status_code == 201
    with SessionLocal() as db:
        turn = db.scalars(select(ChatTurn)).one()
        saved = str({c.name: getattr(turn, c.name) for c in turn.__table__.columns})
    for text in (saved, json.dumps(seen, default=str)):
        assert [secret for secret in (*TOKENS.values(), VALUE) if secret in text] == []


def test_text_for_the_generator_model_has_no_secrets():
    jwt = ".".join(["eyJ" + BODY[:20], BODY[:20], BODY[:20]])
    log = f"token check {jwt}\nconnect postgresql://app:{VALUE}@db/shop\nready"
    cleaned = sanitize_ai_text(log)
    assert jwt not in cleaned
    assert VALUE not in cleaned
    assert cleaned.endswith("ready")


def names(text):
    return list(masked_env_vars(text, ".env")[0])


def test_an_env_file_gives_only_the_names_of_its_variables():
    key = [f"-----BEGIN {' '.join(['PRIVATE', 'KEY'])}-----", BODY, "bGFzdA=="]
    end = f"-----END {' '.join(['PRIVATE', 'KEY'])}-----"
    text = "\n".join(
        [
            "# OLD_NAME=1",
            "export API_KEY=abc",
            'QUOTED_KEY="' + "\n".join([*key, end]) + '"',
            "PLAIN_KEY=" + "\n".join([*key, end]),
            "CERTIFICATE='first==",
            "second=='",
            "SPACED = 1",
            'WITH_NOTE="a" # it is "fine"',
            "two words=3",
            "9LIVES=1",
            f"{'L' * 101}=1",
            "LAST=",
        ]
    )
    expected = "API_KEY QUOTED_KEY PLAIN_KEY CERTIFICATE SPACED WITH_NOTE".split()
    found = names(text)
    assert [name for name in found if len(name) <= 100] == [*expected, "LAST"]
    assert set(masked_env_vars(text, ".env")[0].values()) == {MASK}


def test_a_quote_without_an_end_does_not_hide_the_next_variables():
    assert names("FIRST=\"open\nSECOND=2\nTHIRD='open\nFOURTH=4") == [
        "FIRST",
        "SECOND",
        "THIRD",
        "FOURTH",
    ]


def test_a_large_env_file_is_read_quickly():
    line = f"A=-----BEGIN {' '.join(['PRIVATE', 'KEY'])}-----\n"
    assert names(line * 20_000) == ["A"]
