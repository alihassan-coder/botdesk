"""Where a call to an organization's own API goes (ADR 0060). A bot says a path; the address is always the API's own
scheme, host, port and base path with that path behind it, and nothing in the path can lead out of it."""

import re
from collections.abc import Iterable, Mapping, Sequence
from urllib.parse import unquote

import httpx

MAX_ADDRESS = 2000
MAX_QUERY = 60  # names
MAX_HEADERS = 20

Pairs = Sequence[tuple[str, str]]  # names and values as an address or a form carries them

NOT_AN_ADDRESS = "That isn't an address BotDesk can use. It starts with https://, like https://api.acme.dev/v1."
NOT_HTTPS = "The address must start with https://, so nobody on the way can read the key."
NO_ACCOUNT = "Leave the user name and password out of the address. There's a place for the key below."
NO_QUERY = "Leave out what comes after ? or #. A key that goes there has its own choice below."
PATH_START = 'A path starts with one "/", like /orders. BotDesk puts it behind {base}.'
PATH_ONLY = "Give only the path, and put what comes after ? into query."
PATH_LEADS_OUT = "That path leads out of {base}. Give the path itself, without . or .. in it."
PATH_ODD = "That path has a character no address holds. Percent-encode it, like %20 for a space."
TOO_LONG = "That's too long for an address."
TURNS = (
    "{name} turns a request into another one. Leave it out, and use the tool and the method for what you mean to do."
)
HEADER_ODD = "{name} isn't a header BotDesk can send."
HEADER_TAKEN = "BotDesk sets {name} itself. Leave it out."

_ODD = re.compile(r"[\x00-\x20\x7f\\<>\"`^{|}]")
_HIDDEN = re.compile(r"[\x00-\x20\x7f-\xa0]")
_HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}")
# Headers that say who is asking, where the request goes or how it's put on the wire.
_TAKEN = frozenset(
    {
        *("authorization", "cookie", "host", "origin", "referer", "forwarded", "via", "connection", "upgrade"),
        *("content-length", "content-type", "transfer-encoding", "te", "trailer", "expect", "keep-alive"),
        *("accept-encoding", "x-original-url", "x-rewrite-url", "x-real-ip"),
    }
)
_TAKEN_STARTS = ("proxy-", "x-forwarded-", "sec-")
# Names by which many servers let a request say it's really another one (`_method=DELETE`), as `as_read` writes them.
_TURNS = re.compile(r"_+(http_?)?method(_?override)?|(x_)?(http_?)?method_?override|x_(http_?)?method")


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
    """`.` or `..` as a step of the path, also written as %2e, %252e or behind an encoded slash, and as servers may
    read it: Tomcat takes `..;x=1` for `..`, others drop what can't be seen."""
    for _ in range(4):
        steps = re.split(r"[/\\]", path)
        if any(_HIDDEN.sub("", step.partition(";")[0]) in (".", "..") for step in steps):
            return True
        decoded = unquote(path)
        if decoded == path:
            return False
        path = decoded
    return True  # encoded that often, it's hiding something


def refuse_turning(names: Iterable[str]) -> None:
    """No request says it's really another one, whatever it says there: which tool it is decides who is asked."""
    for name in names:
        if _TURNS.fullmatch(as_read(name)):
            raise BadAddress(TURNS.format(name=name.strip()[:64]))


def as_read(name: str) -> str:
    """A name as servers may read it: PHP takes `.method`, ` _method` and `_method[0]` all for `_method`."""
    return re.sub(r"[.\s-]", "_", re.split(r"[\x00\[]", name, maxsplit=1)[0].strip()).lower()


def key_header(name: str) -> str:
    """The name of the header a key goes in, or `BadAddress`: `Authorization` too, for `Token …` and the like."""
    if not _HEADER_NAME.fullmatch(name):
        raise BadAddress("A header name is letters, digits and dashes, like X-API-Key.")
    if _is_taken(name) and name.lower() != "authorization":
        raise BadAddress(HEADER_TAKEN.format(name=name))
    return name


def _is_taken(name: str) -> bool:
    low = _headeras_read(name)
    return low in _TAKEN or low.startswith(_TAKEN_STARTS) or bool(_TURNS.fullmatch(low.replace("-", "_")))


def _headeras_read(name: str) -> str:
    """Many servers can't tell `X_Real_IP` or `X.Real.IP` from `X-Real-IP`."""
    return re.sub(r"[^a-z0-9]", "-", name.lower())


def checked_headers(headers: Mapping[str, str], *, own: str | None = None) -> dict[str, str]:
    """The headers a bot adds, or `BadAddress`. `own`: the header that carries the key."""
    if len(headers) > MAX_HEADERS:
        raise BadAddress(f"That's more than {MAX_HEADERS} headers.")
    for name, value in headers.items():
        plain = value.isascii() and value.isprintable() and len(value) <= MAX_ADDRESS
        if not _HEADER_NAME.fullmatch(name) or not plain:
            raise BadAddress(HEADER_ODD.format(name=name[:64] or "That"))
        if _is_taken(name) or (own and _headeras_read(name) == _headeras_read(own)):
            raise BadAddress(HEADER_TAKEN.format(name=name))
    return dict(headers)
