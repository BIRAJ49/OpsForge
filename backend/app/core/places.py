"""Room for work that takes long, so that the rest of the site still has enough."""

from collections.abc import Generator
from contextlib import contextmanager
from threading import BoundedSemaphore, Lock

from fastapi import HTTPException


class Places:
    """A few at the same time, and only one of them for each user."""

    def __init__(self, count: int, *, wait_seconds: float, busy: str) -> None:
        self._free = BoundedSemaphore(count)
        self._users: set[int] = set()
        self._lock = Lock()
        self._wait_seconds = wait_seconds
        self._busy = busy

    def _enter(self, user_id: int) -> None:
        with self._lock:
            if user_id in self._users:
                raise HTTPException(429, self._busy)
            self._users.add(user_id)

    @contextmanager
    def one_for(self, user_id: int) -> Generator[None]:
        self._enter(user_id)
        try:
            if not self._free.acquire(timeout=self._wait_seconds):
                raise HTTPException(429, self._busy)
            try:
                yield
            finally:
                self._free.release()
        finally:
            with self._lock:
                self._users.discard(user_id)
