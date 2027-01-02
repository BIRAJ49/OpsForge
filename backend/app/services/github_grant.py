"""Ends the access that GitHub gave to OpsForge for one account."""

import httpx

from app.core.config import settings
from app.core.logging import log_failure

WAIT_SECONDS = 10


def end_github_token(token: str | None) -> bool:
    """Ask GitHub to end a token, and tell whether it did.

    Only this token ends: the same person may have connected another OpsForge account.
    The copy here is gone by then, so nothing else depends on the answer.
    """
    client_id = settings.GITHUB_OAUTH_CLIENT_ID
    client_secret = settings.GITHUB_OAUTH_CLIENT_SECRET
    if not (token and client_id and client_secret):
        return False
    try:
        answer = httpx.request(
            "DELETE",
            f"https://api.github.com/applications/{client_id}/token",
            auth=(client_id, client_secret),
            headers={"Accept": "application/vnd.github+json"},
            json={"access_token": token},
            timeout=WAIT_SECONDS,
        )
        answer.raise_for_status()
    except httpx.HTTPError as exc:
        log_failure("GitHub token could not be ended", exc)
        return False
    return True
