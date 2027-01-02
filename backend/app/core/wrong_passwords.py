"""How often somebody typed a wrong password for an account, from wherever."""

from datetime import UTC, datetime, timedelta
from threading import Lock

MOST = 20
REMEMBERED = timedelta(hours=1)
MANY_ACCOUNTS = 10_000

_tries: dict[str, list[datetime]] = {}
_lock = Lock()


def _recent(email: str, now: datetime) -> list[datetime]:
    return [at for at in _tries.get(email, []) if at > now - REMEMBERED]


def too_many_wrong_passwords(email: str) -> bool:
    with _lock:
        return len(_recent(email.lower(), datetime.now(UTC))) >= MOST


def count_wrong_password(email: str) -> None:
    now = datetime.now(UTC)
    with _lock:
        if len(_tries) >= MANY_ACCOUNTS:
            for known in [known for known in _tries if not _recent(known, now)]:
                del _tries[known]
        _tries[email.lower()] = [*_recent(email.lower(), now), now][-MOST:]


def forget_wrong_passwords(email: str) -> None:
    with _lock:
        _tries.pop(email.lower(), None)
