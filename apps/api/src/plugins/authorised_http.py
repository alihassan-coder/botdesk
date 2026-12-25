"""`ctx.http`: the HTTP client a tool gets, bound to its plugin's hosts and (maybe) one connection.

ADR 0010 §8. A tool never sees a token; this client:

- allows only `https` URLs whose host is in the plugin's manifest `egress` (exact host names),
  checked before anything leaves, with httpx's own URL parser (the host checked is the host called);
- adds the connection's credential itself, after the tool's own headers, so a tool can't replace
  or read it. The credential is decrypted on the first request, not before;
- never follows redirects: a 3xx answer fails the call, so a credential can't be bounced elsewhere;
- connects through `GuardedTransport` (core/url_guard.py) with private addresses always refused,
  so an allowed name that resolves to 10.0.0.1 or 169.254.169.254 is never reached;
- reads at most `max_bytes` of a response, counted as it's unpacked: a few hundred bytes of gzip can hold
  gigabytes. It asks for gzip and opens nothing else (`unpacked`). Gives up after `timeout_seconds`;
- logs method, host, path and status only: never headers, query strings or bodies;
- remembers whether a request that can change something (any method but GET, HEAD and OPTIONS)
  may have reached the other app: `may_have_changed_something`. The tool pipeline reads it when a
  call fails, so a send that may have gone out is never reported as failed (ADR 0004 §2). Such a
  request counts from the moment it is sent, and stops counting only when it certainly had no
  effect: no connection could be made, or the answer was a 4xx refusal.

An organization's own API (ADR 0060) is an app nobody looked at (`vetted=False`): its paths, which can hold a key,
aren't logged.

Every refusal is an SDK `HttpError` whose message is safe for the model and for people.
"""

import logging
import zlib
from collections.abc import AsyncIterator, Callable, Iterable, Mapping, Sequence
from typing import Any, Protocol

import httpx
from botdesk_plugin_sdk import (
    HostNotAllowed,
    HttpError,
    HttpResponse,
    NoAnswer,
    NotConnected,
    NotDone,
    ResponseTooLarge,
    Retry,
)
from botdesk_plugin_sdk.http import Params

from src.core.url_guard import GuardedTransport, UnsafeUrl
from src.services.credential_vault import CredentialUnavailable

logger = logging.getLogger(__name__)

DEFAULT_MAX_BYTES = 10 * 1024 * 1024
REDIRECTS = {301, 302, 303, 307, 308}
# Methods that only read (RFC 9110 "safe"): a request with any other method may change something.
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
# Failures that mean the request never left: no connection was made.
_NEVER_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)
_UNPACKED_AT_ONCE = 64 * 1024
# How an answer can be packed. Some servers write another thing there (`utf-8`, `none`, `binary`), which says nothing.
_CODINGS = frozenset({"gzip", "x-gzip", "deflate", "compress", "x-compress", "br", "zstd", "dcb", "dcz"})
_GZIP = (["gzip"], ["x-gzip"])
_GZIP_STARTS = b"\x1f\x8b"


class Authorises(Protocol):
    """What gives a request its credential: the vault's `Credential`, or an own API's key."""

    def auth_headers(self) -> dict[str, str]: ...


class Redirected(HttpError):
    """The answer sent the request elsewhere. `path`: where, when that's at the same address (outside text)."""

    retry = Retry.never()

    def __init__(self, message: str, *, status: int, path: str | None) -> None:
        super().__init__(message)
        self.status = status
        self.path = path


class CantBeSent(HttpError, NotDone):
    """What it was asked to send can't be put into a request. Nothing left."""

    retry = Retry.other_arguments()


class Unread(HttpError):
    """It answered, and what it said can't be read. `answered`: its status and headers, which tell whether it did
    what it was asked."""

    retry = Retry.never()

    def __init__(self, message: str, *, answered: HttpResponse) -> None:
        super().__init__(message)
        self.answered = answered


class TooLarge(Unread, ResponseTooLarge):
    retry = ResponseTooLarge.retry


class CantUnpack(Exception):
    """It's packed in a way BotDesk doesn't open, or broken. The message goes behind "Its answer"."""


class RebaseHosts(httpx.AsyncBaseTransport):
    """Tests only: sends requests for some hosts to a fake server instead (GMAIL_API_BASE_URL).
    The URL a tool asked for is checked against its egress before this runs."""

    def __init__(self, inner: httpx.AsyncBaseTransport, hosts: Mapping[str, str]) -> None:
        self._inner = inner
        self._hosts = {host: httpx.URL(base) for host, base in hosts.items()}

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if base := self._hosts.get(request.url.host):
            request.url = request.url.copy_with(
                scheme=base.scheme, host=base.host, port=base.port, path=base.path.rstrip("/") + request.url.path
            )
        return await self._inner.handle_async_request(request)

    async def aclose(self) -> None:
        await self._inner.aclose()


def guarded_client(
    timeout_seconds: float,
    transport: httpx.AsyncBaseTransport | None = None,
    *,
    rebase: Mapping[str, str] | None = None,
) -> httpx.AsyncClient:
    """An httpx client for tool calls: guarded transport (private addresses refused), no redirects,
    no proxy from the environment. `transport` replaces the network in tests. `rebase` (tests
    only, {host: fake base URL}) sends those hosts to a fake server, which may be on a private
    address such as 127.0.0.1."""
    inner = transport or GuardedTransport(allow_private=bool(rebase))
    return httpx.AsyncClient(
        transport=RebaseHosts(inner, rebase) if rebase else inner,
        follow_redirects=False,
        trust_env=False,
        timeout=httpx.Timeout(timeout_seconds),
    )


class AuthorisedHttp:
    """The SDK's `HttpClient` for one tool call. Holds no open resources of its own: `client` is
    owned (and closed) by whoever made it."""

    def __init__(
        self,
        *,
        client: httpx.AsyncClient,
        egress: Iterable[str],
        credential: Callable[[], Authorises] | None = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        vetted: bool = True,
    ) -> None:
        self._client = client
        self._vetted = vetted
        self._hosts = frozenset(egress)
        self._open_credential = credential
        self._credential: Authorises | None = None
        self._max_bytes = max_bytes
        self.used = False  # at least one request reached the service
        # Requests that can change something (POST, PUT, PATCH, DELETE…) that were sent and didn't
        # certainly fail before the service acted on them. A count, not a flag: requests sent at
        # once (asyncio.gather) are each taken back only by their own certain failure.
        self._may_have_acted = 0

    @property
    def may_have_changed_something(self) -> bool:
        """A request that can change something was sent and the service may have done it."""
        return self._may_have_acted > 0

    def __repr__(self) -> str:
        return f"AuthorisedHttp(hosts={sorted(self._hosts)})"

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Params | Sequence[tuple[str, str]] | None = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        acts: bool = False,
    ) -> HttpResponse:
        """`acts`: it may change something although its method says it only reads."""
        target = self._allowed(url)
        merged = {name: value for name, value in (headers or {}).items() if name.lower() != "accept-encoding"}
        merged["Accept-Encoding"] = "gzip"
        if self._open_credential is not None:
            auth = self._auth_headers()
            taken = {name.lower() for name in auth}
            # The tool can't set (or overwrite) the credential's own header.
            merged = {name: value for name, value in merged.items() if name.lower() not in taken} | auth
        # Built first, so a request that can't even be built (say, a body that isn't JSON) is
        # refused before anything counts as sent.
        try:
            query = httpx.QueryParams(dict(params) if isinstance(params, Mapping) else list(params or ()))
            request = self._client.build_request(
                method.upper(), target, params=query, json=json, data=data, headers=merged
            )
        except (TypeError, ValueError, RecursionError, httpx.InvalidURL) as error:
            raise CantBeSent(
                "That can't be sent: it's too long, or holds something that isn't text or JSON. Nothing left BotDesk."
            ) from error
        counted = acts or request.method not in SAFE_METHODS
        if counted:
            self._may_have_acted += 1  # from here on the service may act on it

        def had_no_effect() -> None:
            nonlocal counted
            if counted:
                self._may_have_acted -= 1
                counted = False

        try:
            response = await self._client.send(request, stream=True)
            try:
                if 400 <= response.status_code < 500:
                    had_no_effect()  # refused: the service didn't do it
                if response.status_code in REDIRECTS:
                    raise Redirected(
                        f"{target.host} answered with a redirect ({response.status_code}). "
                        "Tools never follow redirects; call the final address directly.",
                        status=response.status_code,
                        path=_path_here(target, response.headers.get("location", "")),
                    )
                content = await self._read_capped(response, target)
            finally:
                await response.aclose()
        except UnsafeUrl as error:  # refused before connecting
            had_no_effect()
            raise HostNotAllowed(
                f"{target.host} resolves to a private network address, which tools can't reach."
            ) from error
        except _NEVER_SENT as error:
            had_no_effect()
            raise NoAnswer(_failure_text(error, target.host)) from error
        except httpx.HTTPError as error:
            raise NoAnswer(_failure_text(error, target.host)) from error
        self.used = True
        path = target.path if self._vetted else ""
        logger.info("Tool request %s %s%s → %s", method.upper(), target.host, path, response.status_code)
        return _answered(response, target, content)

    def _allowed(self, url: str) -> httpx.URL:
        try:
            target = httpx.URL(url)
        except httpx.InvalidURL as error:
            raise HostNotAllowed("That isn't a valid address.") from error
        if target.scheme != "https":
            raise HostNotAllowed(f"Only https addresses are allowed (got {target.scheme or 'none'}).")
        if target.userinfo:
            raise HostNotAllowed("Addresses with a user name or password aren't allowed.")
        if target.host not in self._hosts:
            raise HostNotAllowed(f"{target.host or 'That address'} is not one of this plugin's egress hosts.")
        return target

    def _auth_headers(self) -> dict[str, str]:
        if self._credential is None:
            assert self._open_credential is not None
            try:
                self._credential = self._open_credential()
            except CredentialUnavailable as error:
                raise NotConnected(str(error)) from error
        return self._credential.auth_headers()

    async def _read_capped(self, response: httpx.Response, target: httpx.URL) -> bytes:
        host, answered = target.host, _answered(response, target, b"")
        too_large = TooLarge(
            f"{host}'s answer is larger than {self._max_bytes // 1024} KB, the limit.", answered=answered
        )
        declared = response.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > self._max_bytes:
            raise too_large
        chunks: list[bytes] = []
        size = 0
        try:
            async for chunk in unpacked(response):
                size += len(chunk)
                if size > self._max_bytes:
                    raise too_large
                chunks.append(chunk)
        except CantUnpack as error:
            raise Unread(f"{host}'s answer {error}.", answered=answered) from error
        return b"".join(chunks)


async def unpacked(response: httpx.Response) -> AsyncIterator[bytes]:
    """An answer's content in small pieces, opened when it's gzip, so whoever reads it stops at their limit: httpx
    would open each piece whole. `CantUnpack` when it's packed otherwise."""
    names = (name.strip().lower() for name in response.headers.get("content-encoding", "").split(","))
    packed = [name for name in names if name in _CODINGS]
    if not packed:
        async for chunk in response.aiter_bytes():
            yield chunk
        return
    opening = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)
    start, is_gzip = b"", None
    async for chunk in response.aiter_raw():
        if packed not in _GZIP:
            raise CantUnpack(f"is packed ({', '.join(packed)[:60]}) in a way BotDesk doesn't open")
        if is_gzip is None:
            start += chunk
            if len(start) < len(_GZIP_STARTS):
                continue
            chunk, is_gzip = start, start.startswith(_GZIP_STARTS)
        if not is_gzip:  # it only says so
            yield chunk
            continue
        try:
            while chunk and not opening.eof:
                yield opening.decompress(chunk, _UNPACKED_AT_ONCE)
                chunk = opening.unconsumed_tail
        except zlib.error as error:
            raise CantUnpack("is broken: it can't be unpacked") from error
    yield opening.flush() if is_gzip else b"" if is_gzip is False else start


def _answered(response: httpx.Response, target: httpx.URL, content: bytes) -> HttpResponse:
    return HttpResponse(
        status_code=response.status_code,
        headers={key.lower(): value for key, value in response.headers.items()},
        content=content,
        url=str(target.copy_with(query=None)),
    )


def _path_here(target: httpx.URL, location: str) -> str | None:
    """The path a redirect names, without its query (some services repeat the key there)."""
    try:
        there = target.join(location)
    except (httpx.InvalidURL, ValueError):
        return None
    same = (there.scheme, there.host, there.port) == (target.scheme, target.host, target.port)
    return there.path[:500] if location and same else None


def _failure_text(error: httpx.HTTPError, host: str) -> str:
    if isinstance(error, httpx.TimeoutException):
        return f"{host} took too long to answer."
    return f"Couldn't reach {host} ({type(error).__name__})."
