"""What people without the admin role see of the connections of the platform."""

import pytest

from app.tests.test_admin_accounts import _bearer
from app.tests.test_chatbot_foundation import token_for

BASE = "/api/integrations"
PROVIDERS = ("ghcr", "argocd", "kubernetes")
DETAILS = {"server": "https://platform.internal", "username": "platform-operator"}


@pytest.fixture
def connected(client, admin_token):
    """Every connection of the platform, set up by an admin."""
    headers = _bearer(admin_token)
    secret = "-".join(["platform", "example", "value"])
    for provider in ("github", *PROVIDERS):
        payload = {**DETAILS, "token": secret}
        path = f"{BASE}/{provider}/connect"
        assert client.post(path, headers=headers, json=payload).status_code == 200
    return headers


def _status(client, headers, provider):
    return client.get(f"{BASE}/{provider}/status", headers=headers).json()["data"]


def test_only_admins_see_the_details_of_the_platform(client, connected):
    person = token_for(client, "person@example.com")
    for provider in PROVIDERS:
        assert _status(client, person, provider) == {
            "provider": provider,
            "status": "configured",
        }
        seen = _status(client, connected, provider)
        assert DETAILS.items() <= seen["config"].items()
        assert seen["token"]


def test_the_list_has_no_details_either(client, connected):
    person = token_for(client, "person@example.com")
    listed = client.get(BASE, headers=person).json()["data"]
    assert [set(entry) for entry in listed] == [{"provider", "status"}] * 4
    for entry in client.get(BASE, headers=connected).json()["data"]:
        assert DETAILS.items() <= entry["config"].items()


def test_people_still_see_their_own_connection(client, connected):
    person = token_for(client, "person@example.com")
    own = {"username": "person", "token": "-".join(["person", "example", "value"])}
    path = f"{BASE}/github/user/connect"
    assert client.post(path, headers=person, json=own).status_code == 200
    seen = _status(client, person, "github")
    assert (seen["scope"], seen["config"]["username"]) == ("user", "person")
