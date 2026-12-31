"""An account belongs to whoever reads its email, and nobody else learns that it exists."""

from unittest.mock import Mock

import pytest
from sqlalchemy import select

from app.core import permissions, security
from app.core.database import SessionLocal
from app.models.user import User
from app.services import auth_service, email_service
from app.tests.test_chatbot_foundation import token_for

EMAIL = "owner@example.com"
NOBODY = "nobody@example.com"
OWN = "-".join(["the", "owners", "choice", "1"])
STRANGE = "-".join(["a", "strangers", "choice", "2"])
WRONG_CODE = "000000"


@pytest.fixture
def codes(monkeypatch):
    sent = []
    monkeypatch.setattr(
        email_service, "emit_email_code", lambda email, purpose, code: sent.append(code)
    )
    return sent


def _post(client, action, **payload):
    permissions._rate_store.clear()
    return client.post(f"/api/auth/{action}", json={"email": EMAIL, **payload})


def _register(client, secret, name="Owner"):
    assert _post(client, "register", password=secret, name=name).status_code == 202


def _login(client, secret):
    return _post(client, "login", password=secret).status_code


@pytest.mark.parametrize("order", [(OWN, STRANGE), (STRANGE, OWN), (STRANGE,)])
def test_the_password_comes_from_whoever_has_the_code(client, codes, order):
    for secret in order:
        _register(client, secret, "Owner" if secret == OWN else "Stranger")

    # The owner cannot tell which of the emails belongs to whom, and uses the last one.
    verified = _post(client, "verify-email", code=codes[-1], password=OWN, name="Owner")

    assert verified.status_code == 200
    assert (_login(client, OWN), _login(client, STRANGE)) == (200, 401)
    with SessionLocal() as db:
        assert db.scalar(select(User.name).where(User.email == EMAIL)) == "Owner"


def test_the_name_stays_when_none_comes_with_the_code(client, codes):
    _register(client, OWN)
    assert (
        _post(client, "verify-email", code=codes[-1], password=OWN).status_code == 200
    )
    with SessionLocal() as db:
        assert db.scalar(select(User.name).where(User.email == EMAIL)) == "Owner"


def test_a_code_without_a_password_or_for_a_known_address_does_nothing(client, codes):
    _register(client, OWN)
    assert _post(client, "verify-email", code=codes[-1]).status_code == 422
    with SessionLocal() as db:
        db.scalar(select(User).where(User.email == EMAIL)).is_verified = True
        db.commit()
    late = _post(client, "verify-email", code=codes[-1], password=STRANGE)
    assert late.status_code == 400
    _register(client, STRANGE)
    assert len(codes) == 1
    assert (_login(client, OWN), _login(client, STRANGE)) == (200, 401)


@pytest.fixture
def slow_steps(monkeypatch):
    """How often something is encrypted, which is what takes the time of an answer."""
    context = Mock(wraps=security.pwd_context)
    monkeypatch.setattr(security, "pwd_context", context)

    def count(client, action, **payload):
        context.reset_mock()
        answer = _post(client, action, **payload)
        return answer.status_code, answer.json(), len(context.method_calls)

    return count


@pytest.mark.parametrize(
    ("action", "payload"),
    [
        ("login", {"password": STRANGE}),
        ("register", {"password": STRANGE, "name": "Somebody"}),
        ("forgot-password", {}),
        ("resend-verification-code", {}),
        ("verify-email", {"code": WRONG_CODE, "password": STRANGE}),
        ("verify-reset-code", {"code": WRONG_CODE}),
        ("reset-password", {"code": WRONG_CODE, "new_password": STRANGE}),
    ],
)
def test_the_work_does_not_tell_who_has_an_account(
    client, codes, slow_steps, action, payload
):
    token_for(client, EMAIL)
    _post(client, "forgot-password")

    known = slow_steps(client, action, **payload)
    unknown = slow_steps(client, action, **payload, email=NOBODY)

    assert known == unknown
    assert known[2] > 0


def test_emails_are_sent_after_the_answer(client, codes):
    _register(client, OWN)
    with SessionLocal() as db:
        later = Mock()
        auth_service.resend_verification(db, EMAIL, later)
        auth_service.forgot_password(db, EMAIL, later)
        auth_service.forgot_password(db, NOBODY, later)
    assert len(codes) == 1
    assert [call.args[1:3] for call in later.call_args_list] == [
        (EMAIL, "verification"),
        (EMAIL, "password-reset"),
    ]
