"""Where a call to an organization's own API goes (ADR 0060). A bot says a path; the address is always the API's own
scheme, host, port and base path with that path behind it, and nothing in the path can lead out of it."""

import re
from collections.abc import Iterable, Mapping, Sequence
from itertools import pairwise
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
ACTS = (
    '"{word}" sounds like something that changes things, and this tool only reads. Use the change tool with method '
    "GET, or the delete tool."
)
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
# Names by which many servers let a request say it's really another one (`_method=DELETE`), as `_as_read` writes them.
_TURNS = re.compile(r"_+(http_?)?method(_?override)?|(x_)?(http_?)?method_?override|x_(http_?)?method")
# Words in a step of a path that say the address does something. Some APIs act on a plain GET (`/sendMessage`,
# `/users/3/delete`): `read` never asks a person, so it doesn't open these. A word too many costs one question.
_ACTS = frozenset(
    {
        *("send", "create", "add", "insert", "update", "edit", "put", "patch", "save", "write", "submit"),
        *("delete", "remove", "destroy", "purge", "clear", "reset", "revoke", "cancel", "pay", "buy", "reserve"),
        *("approve", "accept", "confirm", "reject", "decline", "grant", "publish", "unpublish", "execute"),
        *("enable", "disable", "activate", "deactivate", "restart", "subscribe", "unsubscribe", "logout", "merge"),
        *("void", "capture", "forward", "resend", "ban", "unban", "kick", "mark", "unmark", "assign", "unassign"),
        *("shutdown", "reboot", "terminate", "kill", "suspend", "wipe", "erase", "drop", "truncate", "flush"),
        *("rename", "replace", "overwrite", "upsert", "restore", "revert", "rollback", "undo", "trash", "expire"),
        *("invalidate", "regenerate", "rotate", "install", "uninstall", "deploy", "undeploy", "upgrade", "downgrade"),
        *("attach", "detach", "unlink", "unlock", "unblock", "mute", "unmute", "unpin", "unfollow", "unlike"),
        *("unarchive", "reopen", "redeem", "withdraw", "fulfill", "finalize", "promote", "demote", "notify"),
        *("broadcast", "apply", "toggle", "increment", "decrement", "signout", "logoff", "exec", "eval", "retry"),
    }
)
# These name things as often (`/order/12`, `/post/7`): they count with more behind them (`postMessage`), where an
# address names what to do (`chat.archive`, `orders/7:close`), and alone at its end behind one thing's number
# (`/orders/7/refund`).
_ACTS_OR_THINGS = frozenset(
    {
        *("post", "set", "new", "close", "archive", "charge", "refund", "transfer", "payout", "purchase"),
        *("checkout", "order", "book", "invite", "share", "start", "stop", "run", "trigger", "register"),
        *("login", "signup", "move", "upload", "import", "block", "follow", "like", "vote", "release", "copy"),
        *("clone", "duplicate", "pin", "reply", "lock", "link", "sync", "process", "pause", "resume", "join"),
        *("leave", "deposit", "claim", "complete", "finish", "ship", "call"),
    }
)
# Names in a query whose value says what to do: `?action=delete_order`, `?method=flickr.photos.delete`.
_SAYS_WHAT = frozenset(
    {
        *("action", "method", "cmd", "op", "command", "operation", "do", "act", "func", "function", "task"),
        *("http_method", "httpmethod"),
    }
)
_NUMBER = re.compile(r"[0-9a-fA-F-]{16,}")  # `3add…`: letters that only look like a word
_VERSION = re.compile(r"v\d.*|\d+\.\d.*|\d{4}-\d\d.*", re.I)  # `/v1/checkout` isn't the checkout of number v1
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
        if _TURNS.fullmatch(_as_read(name)):
            raise BadAddress(TURNS.format(name=name.strip()[:64]))


def _as_read(name: str) -> str:
    """A name as servers may read it: PHP takes `.method`, ` _method` and `_method[0]` all for `_method`."""
    return re.sub(r"[.\s-]", "_", re.split(r"[\x00\[]", name, maxsplit=1)[0].strip()).lower()


def refuse_acting(path: str, query: Pairs) -> None:
    """`read` never asks a person, so it doesn't open an address that says it changes something."""
    steps = _decoded(path).strip("/").split("/")
    for step in steps:
        if _acts(step):
            raise BadAddress(ACTS.format(word=step[:100]))
    before, last = steps[-2] if len(steps) > 1 else "", steps[-1]
    if last.lower() in _ACTS_OR_THINGS and re.search(r"\d", before) and not _VERSION.fullmatch(before):
        raise BadAddress(ACTS.format(word=last))
    for name, value in query:
        if _as_read(name).strip("_") in _SAYS_WHAT and (_acts(value) or _ACTS_OR_THINGS.intersection(_words(value))):
            raise BadAddress(ACTS.format(word=f"{name}={value}"[:100]))


def _decoded(path: str) -> str:
    for _ in range(4):
        path = unquote(path)
    return path


def _words(text: str) -> list[str]:
    """The words of `batch-delete`, `deleteUser` or `log_out`, and each two of them as one (`logout`)."""
    words = [word.lower() for word in _TOKENS.findall(text)]
    return words + [one + other for one, other in pairwise(words)]


def _acts(step: str) -> bool:
    if _NUMBER.fullmatch(step):
        return False
    for position, part in enumerate(re.split(r"[.:;,]", step)):
        words = _words(part)
        if _ACTS.intersection(words) or (words and words[0] in _ACTS_OR_THINGS and (position > 0 or len(words) > 1)):
            return True
    return False


def key_header(name: str) -> str:
    """The name of the header a key goes in, or `BadAddress`: `Authorization` too, for `Token …` and the like."""
    if not _HEADER_NAME.fullmatch(name):
        raise BadAddress("A header name is letters, digits and dashes, like X-API-Key.")
    if _is_taken(name) and name.lower() != "authorization":
        raise BadAddress(HEADER_TAKEN.format(name=name))
    return name


def _is_taken(name: str) -> bool:
    low = _header_as_read(name)
    return low in _TAKEN or low.startswith(_TAKEN_STARTS) or bool(_TURNS.fullmatch(low.replace("-", "_")))


def _header_as_read(name: str) -> str:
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
        if _is_taken(name) or (own and _header_as_read(name) == _header_as_read(own)):
            raise BadAddress(HEADER_TAKEN.format(name=name))
    return dict(headers)
