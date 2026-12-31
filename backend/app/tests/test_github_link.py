"""Connecting GitHub works only in the browser that started it, and only once."""

from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest

from app.api.routes import integrations
from app.core.database import SessionLocal
from app.models.integration import Integration
from app.tests.test_chatbot_foundation import token_for

START = "/api/integrations/github/oauth/start"
CALLBACK = "/api/integrations/github/oauth/callback"
STATUS = "/api/integrations/github/status"
# Built here so that no scanner takes it for a real one.
GITHUB_ACCESS = "-".join(["access", "from", "github"])


@pytest.fixture
def github(monkeypatch):
    """GitHub accepts every code; the mock tells whether it was asked."""
    session = AsyncMock()
    remote = session.__aenter__.return_value
    remote.post.return_value = httpx.Response(200, json={"access_token": GITHUB_ACCESS})
    remote.get.return_value = httpx.Response(200, json={"login": "octo-owner"})
    monkeypatch.setattr(integrations.httpx, "AsyncClient", lambda **_: session)
    monkeypatch.setattr(integrations.settings, "GITHUB_OAUTH_CLIENT_ID", "client")
    monkeypatch.setattr(
        integrations.settings,
        "GITHUB_OAUTH_CLIENT_SECRET",
        "-".join(["client", "value"]),
    )
    return remote


def start(client, headers):
    response = client.post(START, headers=headers)
    query = urlsplit(response.json()["data"]["auth_url"]).query
    return response, parse_qs(query)["state"][0]


def finish(client, **params):
    response = client.get(CALLBACK, params=params, follow_redirects=False)
    return parse_qs(urlsplit(response.headers["location"]).query)["github"][0]


def connections():
    with SessionLocal() as db:
        return db.query(Integration).count()


def test_the_browser_that_started_can_finish(client, github):
    headers = token_for(client, "link-owner@example.com")
    _, state = start(client, headers)
    assert finish(client, code="one-time", state=state) == "connected"
    saved = client.get(STATUS, headers=headers).json()["data"]
    assert saved["config"]["login"] == "octo-owner"
    assert GITHUB_ACCESS not in str(saved)


def test_another_browser_cannot_finish(client, github):
    _, state = start(client, token_for(client, "link-starter@example.com"))
    client.cookies.clear()
    assert finish(client, code="one-time", state=state) == "failed"
    github.post.assert_not_awaited()
    assert connections() == 0


def test_a_browser_with_its_own_start_cannot_finish_for_someone_else(client, github):
    _, state = start(client, token_for(client, "link-first@example.com"))
    start(client, token_for(client, "link-second@example.com"))
    assert finish(client, code="one-time", state=state) == "failed"
    assert connections() == 0


def test_a_connection_works_once(client, github):
    _, state = start(client, token_for(client, "link-once@example.com"))
    assert finish(client, code="one-time", state=state) == "connected"
    assert finish(client, code="one-time", state=state) == "failed"
    assert github.post.await_count == 1


def test_a_login_token_is_not_accepted_as_a_state(client, github):
    headers = token_for(client, "link-login@example.com")
    start(client, headers)
    login = headers["Authorization"].removeprefix("Bearer ")
    assert finish(client, code="one-time", state=login) == "failed"


def test_refusing_on_github_leads_back_to_the_page(client, github):
    _, state = start(client, token_for(client, "link-cancel@example.com"))
    assert finish(client, error="access_denied", state=state) == "failed"
    github.post.assert_not_awaited()


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(200, json={"error": "bad_verification_code"}),
        httpx.Response(502, text="<html>"),
        httpx.ConnectTimeout("slow"),
    ],
)
def test_a_problem_at_github_leads_back_to_the_page(client, github, answer):
    github.post.side_effect = [answer]
    _, state = start(client, token_for(client, "link-problem@example.com"))
    assert finish(client, code="one-time", state=state) == "failed"
    assert connections() == 0


def test_an_unknown_account_name_does_not_stop_the_connection(client, github):
    github.get.return_value = httpx.Response(403, json={"message": "limited"})
    headers = token_for(client, "link-nameless@example.com")
    _, state = start(client, headers)
    assert finish(client, code="one-time", state=state) == "connected"
    config = client.get(STATUS, headers=headers).json()["data"]["config"]
    assert config.get("login") is None


@pytest.mark.parametrize(
    ("address", "secure"), [("https://ops.example", True), ("http://localhost", False)]
)
def test_scripts_and_other_sites_cannot_use_the_cookie(
    client, github, monkeypatch, address, secure
):
    monkeypatch.setattr(
        integrations.settings, "GITHUB_OAUTH_REDIRECT_URI", f"{address}{CALLBACK}"
    )
    response, state = start(client, token_for(client, "link-cookie@example.com"))
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie
    assert "Path=/api/integrations/github/oauth" in cookie
    assert ("Secure" in cookie) is secure
    value = cookie.split(";")[0].split("=", 1)[1]
    assert value not in str(jwt.decode(state, options={"verify_signature": False}))
