"""Read a large request only for somebody who is signed in, and only a few at a time.

The framework reads the whole body before it checks the login, and keeps it on a small
disk until the request ends. It also waits for a slow body for ever.
"""

import asyncio
import re

from fastapi import HTTPException
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings
from app.core.security import decode_token

MEGABYTE = 1024 * 1024
# Everything that is not an upload is smaller than this.
SMALL_BYTES = MEGABYTE
UPLOADS_AT_ONCE = 4
# Only these take a file.
UPLOADS = re.compile(r"/api/(?:projects/upload|security/scan/project/\d+)/?")
# A slow connection is fine, but one that sends next to nothing keeps a place for ever.
LONGEST_PAUSE_SECONDS = 20
LONGEST_SMALL_SECONDS = 60
LONGEST_UPLOAD_SECONDS = 600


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

    def check_room(self, user: str) -> None:
        if user in self._users or len(self._users) >= UPLOADS_AT_ONCE:
            raise HTTPException(429, "Another upload is running")

    def enter(self, user: str) -> None:
        self.check_room(user)
        self._users.add(user)

    def leave(self, user: str) -> None:
        self._users.discard(user)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        body = _Body(self, scope, receive)
        try:
            await self.app(scope, body.receive, send)
        finally:
            body.close()


class _Body:
    """What one request sends, for as long as it keeps to the limits."""

    def __init__(self, guard: LargeRequests, scope: Scope, receive: Receive) -> None:
        self._guard = guard
        self._headers = Headers(scope=scope)
        self._most = SMALL_BYTES
        if UPLOADS.fullmatch(scope["path"]):
            self._most += settings.MAX_UPLOAD_SIZE_MB * MEGABYTE
        self._receive = receive
        self._received = 0
        self._started: float | None = None
        self._complete = False
        # Who has one of the places for uploads.
        self._user: str | None = None

    def close(self) -> None:
        if self._user is not None:
            self._guard.leave(self._user)
            self._user = None

    async def receive(self) -> Message:
        if self._complete:
            # Only the end of the connection is left, and that can take its time.
            return await self._receive()
        if self._started is None:
            self._started = asyncio.get_running_loop().time()
            self._check_announced(_declared_bytes(self._headers))
        message = await self._next_message()
        self._received += len(message.get("body", b""))
        self._complete = not message.get("more_body", False)
        self._check_received()
        return message

    def _check_announced(self, size: int) -> None:
        """Refuse it before it is sent. The place is for somebody who really sends."""
        self._check_size(size)
        if size > SMALL_BYTES:
            self._guard.check_room(_signed_in_user(self._headers))

    def _check_received(self) -> None:
        self._check_size(self._received)
        if self._received > SMALL_BYTES and self._user is None:
            user = _signed_in_user(self._headers)
            self._guard.enter(user)
            self._user = user

    async def _next_message(self) -> Message:
        longest = LONGEST_UPLOAD_SECONDS if self._user else LONGEST_SMALL_SECONDS
        left = self._started + longest - asyncio.get_running_loop().time()
        try:
            async with asyncio.timeout(min(left, LONGEST_PAUSE_SECONDS)):
                return await self._receive()
        except TimeoutError:
            raise HTTPException(408, "The request took too long") from None

    def _check_size(self, size: int) -> None:
        if size > self._most:
            raise HTTPException(413, "Request too large")
