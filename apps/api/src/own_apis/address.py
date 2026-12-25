"""Where a call to an organization's own API goes (ADR 0060). A bot says a path; the address is always the API's own
scheme, host, port and base path with that path behind it, and nothing in the path can lead out of it."""

import re
from collections.abc import Mapping, Sequence
from urllib.parse import unquote

import httpx

MAX_ADDRESS = 2000
MAX_QUERY = 60  # names
MAX_HEADERS = 20

QueryValue = str | int | float | bool
Query = Mapping[str, QueryValue | Sequence[QueryValue]]

NOT_AN_ADDRESS = "That isn't an address BotDesk can use. It starts with https://, like https://api.acme.dev/v1."
NOT_HTTPS = "The address must start with https://, so nobody on the way can read the key."
NO_ACCOUNT = "Leave the user name and password out of the address. There's a place for the key below."
NO_QUERY = "Leave out what comes after ? or #. A key that goes there has its own choice below."
PATH_START = 'A path starts with one "/", like /orders. BotDesk puts it behind {base}.'
PATH_ONLY = "Give only the path, and put what comes after ? into query."
PATH_LEADS_OUT = "That path leads out of {base}. Give the path itself, without . or .. in it."
PATH_ODD = "That path has a character no address holds. Percent-encode it, like %20 for a space."
TOO_LONG = "That's too long for an address."
ACTS = (
    '"{word}" sounds like something that changes things, and this tool only reads. Use the change tool with method '
    "GET, or the delete tool."
)
HEADER_ODD = "{name} isn't a header BotDesk can send."
HEADER_TAKEN = "BotDesk sets {name} itself. Leave it out."

_ODD = re.compile(r"[\x00-\x20\x7f\\<>\"`^{|}]")
_HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}")
# Headers that say who is asking, where the request goes, how it's put on the wire, or that turn a reading request
# into another one.
_TAKEN = frozenset(
    {
        *("authorization", "cookie", "host", "origin", "referer", "forwarded", "via", "connection", "upgrade"),
        *("content-length", "content-type", "transfer-encoding", "te", "trailer", "expect", "keep-alive"),
        *("accept-encoding", "x-http-method", "x-http-method-override", "x-method-override", "x-original-url"),
        *("x-rewrite-url", "x-real-ip"),
    }
)
_TAKEN_STARTS = ("proxy-", "x-forwarded-", "sec-")
# First words of a step in a path that say the address does something. Some APIs act on a plain GET
# (`/sendMessage`, `/users/3/delete`): `read` never asks a person, so it doesn't open these.
_ACTS = frozenset(
    {
        *("send", "create", "add", "insert", "update", "edit", "put", "patch", "save", "write", "submit"),
        *("delete", "remove", "destroy", "purge", "clear", "reset", "revoke", "cancel", "pay", "buy", "reserve"),
        *("approve", "accept", "confirm", "reject", "decline", "grant", "publish", "unpublish", "execute"),
        *("enable", "disable", "activate", "deactivate", "restart", "subscribe", "unsubscribe", "logout", "merge"),
    }
)
# These name things as often (`/order/12`, `/post/7`): they count with more behind them (`postMessage`), or where
# an address names what to do (`chat.archive`, `orders/7:close`).
_ACTS_OR_THINGS = frozenset(
    {
        *("post", "set", "new", "close", "archive", "charge", "refund", "transfer", "payout", "purchase"),
        *("checkout", "order", "book", "invite", "share", "start", "stop", "run", "trigger", "register"),
        *("login", "signup", "move", "upload", "import"),
    }
)
_METHOD_NAMES = frozenset({"_method", "method", "http_method", "x-http-method-override"})
_CHANGING = frozenset({"post", "put", "patch", "delete"})
_TOKENS = re.compile(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+")


class BadAddress(ValueError):
    """The message says what's wrong and what to give instead, for people and for bots."""


def base_address(text: str) -> str:
    """The API's address as it's kept: https, no account, no query, no "/" at the end."""
    cleaned = text.strip().rstrip("/")
    if not cleaned or len(cleaned) > MAX_ADDRESS or _ODD.search(cleaned):
        raise BadAddress(NOT_AN_ADDRESS)
    try:
        url = httpx.URL(cleaned)
    except httpx.InvalidURL as error:
        raise BadAddress(NOT_AN_ADDRESS) from error
    if url.scheme == "http":
        raise BadAddress(NOT_HTTPS)
    if url.scheme != "https" or not url.host:
        raise BadAddress(NOT_AN_ADDRESS)
    if url.userinfo:
        raise BadAddress(NO_ACCOUNT)
    if "?" in cleaned or "#" in cleaned:
        raise BadAddress(NO_QUERY)
    if _has_dots(url.path) or _has_dots(cleaned):
        raise BadAddress(NOT_AN_ADDRESS)
    return str(url).rstrip("/")


def host_of(base: str) -> str:
    return httpx.URL(base).host


def same_place(one: str, other: str) -> bool:
    """Whether a key for one address may go to the other: the same scheme, host and port."""
    first, second = httpx.URL(one), httpx.URL(other)
    return (first.scheme, first.host, first.port) == (second.scheme, second.host, second.port)


def target(base: str, path: str) -> str:
    """The whole address of `path` at this API, or `BadAddress`."""
    if len(path) > MAX_ADDRESS:
        raise BadAddress(TOO_LONG)
    if not path.startswith("/") or path.startswith("//"):
        raise BadAddress(PATH_START.format(base=base))
    if "?" in path or "#" in path:
        raise BadAddress(PATH_ONLY)
    if _ODD.search(path):
        raise BadAddress(PATH_ODD)
    if _has_dots(path):
        raise BadAddress(PATH_LEADS_OUT.format(base=base))
    try:
        url = httpx.URL(base + path)
    except httpx.InvalidURL as error:
        raise BadAddress(PATH_ODD) from error
    # Looked at again as the client will read it: whatever the rules above missed ends here.
    if not same_place(str(url), base) or url.userinfo or not str(url).startswith(base + "/"):
        raise BadAddress(PATH_LEADS_OUT.format(base=base))
    return str(url)


def _has_dots(path: str) -> bool:
    """`.` or `..` as a step of the path, also written as %2e, %252e or behind an encoded slash."""
    for _ in range(4):
        if any(step in (".", "..") for step in re.split(r"[/\\]", path)):
            return True
        decoded = unquote(path)
        if decoded == path:
            return False
        path = decoded
    return True  # encoded that often, it's hiding something


def refuse_acting(path: str, query: Query) -> None:
    """`read` never asks a person, so it doesn't open an address that says it changes something."""
    for step in unquote(path).split("/"):
        for position, part in enumerate(re.split(r"[.:]", step)):
            tokens = _TOKENS.findall(part)
            first = tokens[0].lower() if tokens else ""
            if first in _ACTS or (first in _ACTS_OR_THINGS and (position > 0 or len(tokens) > 1)):
                raise BadAddress(ACTS.format(word=step))
    for name, value in query.items():
        if name.lower() in _METHOD_NAMES and str(value).lower() in _CHANGING:
            raise BadAddress(ACTS.format(word=f"{name}={value}"))


def key_header(name: str) -> str:
    """The name of the header a key goes in, or `BadAddress`: `Authorization` too, for `Token …` and the like."""
    low = name.lower()
    if not _HEADER_NAME.fullmatch(name):
        raise BadAddress("A header name is letters, digits and dashes, like X-API-Key.")
    if (low in _TAKEN or low.startswith(_TAKEN_STARTS)) and low != "authorization":
        raise BadAddress(HEADER_TAKEN.format(name=name))
    return name


def checked_headers(headers: Mapping[str, str], *, own: str | None = None) -> dict[str, str]:
    """The headers a bot adds, or `BadAddress`. `own`: the header that carries the key."""
    if len(headers) > MAX_HEADERS:
        raise BadAddress(f"That's more than {MAX_HEADERS} headers.")
    for name, value in headers.items():
        if not _HEADER_NAME.fullmatch(name) or len(value) > MAX_ADDRESS or not value.isprintable():
            raise BadAddress(HEADER_ODD.format(name=name[:64] or "That"))
        low = name.lower()
        if low in _TAKEN or low.startswith(_TAKEN_STARTS) or (own and low == own.lower()):
            raise BadAddress(HEADER_TAKEN.format(name=name))
    return dict(headers)
