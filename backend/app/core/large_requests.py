"""Read a large request only for somebody who is signed in, and only a few at a time.

The framework reads the whole body before it checks the login, and keeps it on a small
disk until the request ends.
"""

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.security import decode_token

MEGABYTE = 1024 * 1024
# Everything that is not an upload is smaller than this.
SMALL_BYTES = MEGABYTE
UPLOADS_AT_ONCE = 4


def _signed_in_user(headers: Headers) -> str:
    """Whose token this is. The database is asked later, when the request is handled."""
    scheme, _, token = headers.get("authorization", "").partition(" ")
    payload = decode_token(token) if scheme.lower() == "bearer" else None
    if not payload or payload.get("type") != "access":
        raise HTTPException(401, "Invalid token")
    return payload["sub"]


def _declared_bytes(headers: Headers) -> int:
    length = headers.get("content-length", "")
    return int(length) if length.isdecimal() else 0


class LargeRequests:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._users: set[str] = set()

    def _reserve(self, headers: Headers) -> str:
        user = _signed_in_user(headers)
        if user in self._users or len(self._users) >= UPLOADS_AT_ONCE:
            raise HTTPException(429, "Another upload is running")
        self._users.add(user)
        return user

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = Headers(scope=scope)
        declared = _declared_bytes(headers)
        received = 0
        user = None

        def check(size: int) -> None:
            nonlocal user
            if size > settings.MAX_UPLOAD_SIZE_MB * MEGABYTE + SMALL_BYTES:
                raise HTTPException(413, "Request too large")
            if size > SMALL_BYTES and user is None:
                user = self._reserve(headers)

        async def checked_receive() -> Message:
            nonlocal received
            check(declared)
            message = await receive()
            received += len(message.get("body", b""))
            check(received)
            return message

        try:
            await self.app(scope, checked_receive, send)
        finally:
            self._users.discard(user)
