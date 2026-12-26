"""ASGI middleware: checks a request passes before any route reads it, and what an answer waits for. Wired in
`main.py`."""

import asyncio
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.jobs import waking


class BodySizeLimit:
    """Refuses a request body over `max_bytes` with 413: at once when its Content-Length says so,
    else as soon as the bytes read pass the limit. So an upload is never spooled whole to disk
    before the route's own size check sees it."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes
        self.message = f"That request is too big: requests can be up to {max_bytes // (1024 * 1024)} MB."

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self.max_bytes:
            await JSONResponse({"detail": self.message}, status_code=413)(scope, receive, send)
            return
        received = 0

        async def counted() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    # FastAPI passes an HTTPException raised while it reads the body on to its
                    # handler, which answers {"detail": …} like every other error.
                    raise HTTPException(413, self.message)
            return message

        await self.app(scope, counted, send)


SERVER_TROUBLE = "Something went wrong on our side. Try again in a moment."


class ServerTrouble:
    """Answers an unexpected error with a 500 the web app can read. Starlette's own answer leaves
    outside CORS, where a browser hides it, so people would read "Can't reach botdesk. Check your
    connection" about our own mistake. The error goes on, to be logged as before."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        answering = False

        async def watched(message: Message) -> None:
            nonlocal answering
            answering = True
            await send(message)

        try:
            await self.app(scope, receive, watched)
        except Exception:
            if not answering:
                await JSONResponse({"detail": SERVER_TROUBLE}, status_code=500)(scope, receive, send)
            raise


class WakesFirst:
    """Where the worker sleeps (ADR 0061): a request that saved work for it is answered once the worker was asked to
    wake. After the answer it could be too late: a container on Vercel may stand still until the next request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        with waking.gathered() as wakes:

            async def later(message: Message) -> None:
                if message["type"] == "http.response.start" and wakes:
                    await asyncio.gather(*wakes)
                await send(message)

            await self.app(scope, receive, later)


UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
FROM_ANOTHER_SITE = "This request came from another site, so it was refused."


class OriginCheck:
    """Refuses changes (POST, PUT, PATCH, DELETE) a browser sends from a page on a site not in
    `allowed`: the session cookie can ride along on those, and SameSite=Lax is the only other guard.
    A request with no Origin header isn't from a browser page (apps, scripts, tests) and passes."""

    def __init__(self, app: ASGIApp, allowed: Iterable[str]) -> None:
        self.app = app
        self.allowed = frozenset(allowed)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Webhook events (ADR 0027) and unsubscribe links use no cookie: the secret in their URL is the credential.
        if scope["type"] == "http" and scope["method"] in UNSAFE_METHODS and not _has_its_own_secret(scope):
            origin = Headers(scope=scope).get("origin")
            if origin is not None and origin not in self.allowed:
                await JSONResponse({"detail": FROM_ANOTHER_SITE}, status_code=403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _has_its_own_secret(scope: Scope) -> bool:
    return str(scope.get("path", "")).startswith(("/api/v1/hooks/", "/api/v1/away/unsubscribe/"))


DEFAULT_PORTS = {"http": 80, "https": 443}


def origin_of(url: str) -> str:
    """The Origin a browser sends for pages at `url`: scheme and host, and the port only when it
    isn't the scheme's default (browsers leave out :443 and :80)."""
    parts = urlsplit(url)
    port = f":{parts.port}" if parts.port and parts.port != DEFAULT_PORTS.get(parts.scheme) else ""
    return f"{parts.scheme}://{parts.hostname}{port}"
