"""Bounded reader for large multipart request bodies.

Answering an upload before its body has been read makes Uvicorn close the connection
while the client is still sending. Behind Caddy and over a real network, browsers
(WebKit in particular) can then report a reset instead of the HTTP status, which the
web client sees as a fetch ``TypeError``. The reason for the refusal never reaches the
user and nothing appears in the study audit. Routes that refuse a large upload early
therefore drain a bounded amount of the body before answering.
"""

from collections.abc import AsyncGenerator

import anyio
from starlette.requests import ClientDisconnect, Request


class BodyTooLarge(Exception):
    """The request body exceeded the route's byte limit."""


class UploadBody:
    def __init__(self, request: Request, limit: int) -> None:
        self._receive = request.receive
        self._declared = request.headers.get("content-length", "")
        self.limit = limit
        self.received = 0
        self.complete = False
        self.disconnected = False

    async def _next(self) -> bytes:
        message = await self._receive()
        if message["type"] == "http.disconnect":
            self.disconnected = True
            raise ClientDisconnect()
        body = message.get("body", b"")
        self.complete = not message.get("more_body", False)
        self.received += len(body)
        return bytes(body)

    async def chunks(self) -> AsyncGenerator[bytes, None]:
        """Yield the body, raising ``BodyTooLarge`` once ``limit`` bytes are exceeded."""
        while not self.complete:
            body = await self._next()
            if self.received > self.limit:
                raise BodyTooLarge
            if body:
                yield body

    async def discard(self, limit: int, seconds: float) -> bool:
        """Read and drop the rest of the body so an error response is delivered intact.

        Gives up (and lets the server close the connection, as before) when the declared
        or received size exceeds ``limit``, the client disconnects, or ``seconds`` pass.
        Returns whether the whole body was consumed.
        """
        if self.complete:
            return True
        if self.disconnected:
            return False
        if self._declared.isdigit() and int(self._declared) > limit:
            return False
        with anyio.move_on_after(seconds):
            try:
                while not self.complete and self.received <= limit:
                    await self._next()
            except ClientDisconnect:
                return False
        return self.complete
