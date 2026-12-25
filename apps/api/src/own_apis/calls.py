"""Asking an organization's own API (ADR 0060), and saying truthfully what came of it.

    answer = await ask(place, http, "GET", "/orders", query=[("status", "open")])   # {"status": 200, "answer": …}

`ask` returns what the API answered. Otherwise it raises: `NotDone` when nothing can have changed, with the API's own
words when it gave some, and `MayHaveHappened` when a request that can change something went out and nobody can tell
whether it was acted on (ADR 0004 §2). It never asks twice."""

import asyncio
import json
import math
import re
import time
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from typing import Any, Literal
from urllib.parse import urljoin

import httpx
from botdesk_plugin_sdk import HttpError, HttpResponse, NotDone, Retry

from src.core.url_guard import UnsafeUrl
from src.own_apis import address
from src.own_apis.address import Pairs
from src.own_apis.description import MAX_JSON, Description, NotADescription, named_in, read
from src.own_apis.key import Key
from src.plugins.authorised_http import AuthorisedHttp, CantUnpack, Redirected, Unread, unpacked

MAX_ANSWER = 512 * 1024  # a bot reads on in a long answer (`read_result`); more than this it asks for in parts
MAX_REFUSAL = 2000  # characters of an API's own words about what went wrong
AGENT = "BotDesk"
# What an answer says besides its body: where the rest of a list is, what was made, when to come back.
_TELLING = ("link", "location", "x-total-count", "x-total", "x-next-page", "x-ratelimit-remaining")
_NOT_DONE_BY_REDIRECT = (307, 308)  # "ask there instead", which only comes before anything happened
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")

KEY_REFUSED = (
    "{name} didn't accept the key ({status}). An owner or admin can give another one in Connect apps, or one that may "
    "do this."
)
MOVED = "{name} says this is somewhere else ({status}){where}. Nothing was changed."
ANSWERED = "{name} answered with an error ({status})."
DONE_UNREAD = "It was done: {name} said so ({status}). What else it said can't be shown. {why}"


class MayHaveHappened(Exception):
    """A request that can change something went out, and what came of it isn't known."""


@dataclass(frozen=True)
class Place:
    """One API: what calls need of it. `open_key` reads the key only when a call is made."""

    name: str
    base: str
    open_key: Callable[[], Key] = field(repr=False, default=lambda: Key("none"))


async def ask(
    place: Place,
    http: httpx.AsyncClient,
    method: str,
    path: str,
    *,
    query: Pairs = (),
    headers: Mapping[str, str] | None = None,
    body: Any = None,
    form: Pairs = (),
    changes: bool = False,
) -> dict[str, Any]:
    """`changes`: the call may change something, whatever its method says."""
    key = place.open_key()
    client = _client(place, http, key)
    unread: Unread | None = None
    try:
        response = await client.request(
            method,
            address.target(place.base, path),
            params=[*query, *key.params().items()],
            headers={"Accept": "application/json", "User-Agent": AGENT, **(headers or {})},
            json=body,
            data=_form(form),
            acts=changes,
        )
    except Redirected as moved:
        if changes and moved.status not in _NOT_DONE_BY_REDIRECT:
            raise MayHaveHappened(str(moved)) from moved
        where = f": {tidy(key.blank(moved.path))}" if moved.path else ""
        raise NotDone(
            MOVED.format(name=place.name, status=moved.status, where=where), retry=Retry.other_arguments("path")
        ) from moved
    except Unread as error:
        response, unread = error.answered, error
    except HttpError as error:
        if client.may_have_changed_something:
            raise MayHaveHappened(str(error)) from error
        raise NotDone(str(error), retry=error.retry) from error
    if response.status_code >= 500 and changes:
        raise MayHaveHappened(ANSWERED.format(name=place.name, status=response.status_code))
    if response.status_code >= 400:
        raise NotDone(_refusal(place, response, key), retry=response.retry)
    if unread is not None and not changes:
        raise NotDone(str(unread), retry=unread.retry) from unread
    said = {name: tidy(key.blank(value)) for name in _TELLING if (value := response.headers.get(name))}
    # A finished change is done, whatever its answer looks like: in doubt, a person would have to go and see.
    answer = (
        _answer(response, key)
        if unread is None
        else DONE_UNREAD.format(name=place.name, status=response.status_code, why=unread)
    )
    return {"status": response.status_code, **({"headers": said} if said else {}), "answer": answer}


Outcome = Literal["answered", "key_refused", "error", "no_answer"]


async def try_it(place: Place, http: httpx.AsyncClient, path: str) -> tuple[Outcome, int | None, str]:
    """One GET, for an admin who is connecting it: what came of it, the status, and that in words."""
    key = place.open_key()
    client = _client(place, http, key)
    try:
        response = await client.request(
            "GET",
            address.target(place.base, path) if path else place.base,
            params=list(key.params().items()),
            headers={"Accept": "application/json", "User-Agent": AGENT},
        )
    except Redirected as moved:
        return "answered", moved.status, f"It answered, and says this is somewhere else ({moved.status})."
    except Unread as error:
        response = error.answered
        if response.status_code < 400:
            return "error", response.status_code, str(error)
    except HttpError as error:
        return "no_answer", None, str(error)
    status = response.status_code
    if status in (401, 403):
        return "key_refused", status, f"It answered, but didn't accept the key ({status})."
    if status < 400:
        return "answered", status, f"It answered ({status})."
    if status == 404 and not path:
        return "answered", status, "It answered. There's nothing at the address itself (404), which is usual."
    return "error", status, ANSWERED.format(name="It", status=status)


def _client(place: Place, http: httpx.AsyncClient, key: Key) -> AuthorisedHttp:
    return AuthorisedHttp(
        client=http,
        egress=(address.host_of(place.base),),
        credential=lambda: key,
        max_bytes=MAX_ANSWER,
        vetted=False,
    )


def _form(form: Pairs) -> Any:
    if not form:
        return None
    together: dict[str, list[str]] = {}
    for name, value in form:
        together.setdefault(name, []).append(value)
    return together


def _refusal(place: Place, response: HttpResponse, key: Key) -> str:
    status = response.status_code
    said = _answer(response, key)
    words = said if isinstance(said, str) else json.dumps(said, ensure_ascii=False)
    ours = (KEY_REFUSED if status in (401, 403) else ANSWERED).format(name=place.name, status=status)
    return f"{ours} It said: {words[:MAX_REFUSAL]}" if words else ours


def _answer(response: HttpResponse, key: Key) -> Any:
    """An answer as a bot reads it: its JSON, its text, or what it is when it's neither."""
    if not response.content:
        return ""
    kind = response.headers.get("content-type", "").partition(";")[0].strip().lower()
    try:
        return tidy(key.blank_all(response.json()))
    except (ValueError, RecursionError):
        pass
    if kind.startswith("text/") or "json" in kind or "xml" in kind or (not kind and b"\x00" not in response.content):
        return tidy(key.blank(response.text))
    size = max(1, len(response.content) // 1024)
    return f"A file ({kind or 'of no known kind'}, {size} KB), which this tool can't show."


def tidy(value: Any) -> Any:
    """Without what a database can't keep: NUL and other control characters, halves of a character, and numbers
    that aren't one (NaN), which become text."""
    if isinstance(value, str):
        return _CONTROL.sub("", value).encode("utf-8", errors="replace").decode()
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {tidy(name): tidy(each) for name, each in value.items()}
    if isinstance(value, list):
        return [tidy(each) for each in value]
    return value


# Its description

MAX_HOPS = 4
MAX_PAGE = 2 * 1024 * 1024
DOCS_SECONDS = 40.0
# Reading one keeps a processor busy for seconds: two at once at most, the others wait their turn.
_READERS = ThreadPoolExecutor(max_workers=2, thread_name_prefix="api-description")
# Where servers put their description when nobody says otherwise (FastAPI, Spring, ASP.NET, Swagger UI).
USUAL_PLACES = ("/openapi.json", "/swagger.json", "/v3/api-docs", "/swagger/v1/swagger.json")


@dataclass(frozen=True)
class Docs:
    """What was found at an address. `description` is None for a page people read."""

    url: str
    description: Description | None = None


@dataclass(frozen=True)
class _Page:
    content: bytes
    url: str  # where it was in the end
    at_home: bool  # nobody but the API itself sent us there


class DocsUnread(Exception):
    """Nothing usable there; the message says why."""


class NobodyThere(DocsUnread):
    """Nothing answered at all, so nothing else at that place will either."""


async def read_docs(place: Place, http: httpx.AsyncClient, url: str) -> Docs:
    """The description at `url`, or the one a documentation page there names (Swagger UI, Redoc). The key goes
    along to the API's own place, but never where another place sends us."""
    until = time.monotonic() + DOCS_SECONDS
    try:
        async with asyncio.timeout(DOCS_SECONDS):
            page = await _fetch(place, http, url)
            try:
                return Docs(url, await _read(page.content, place, until))
            except NotADescription as not_one:
                if not page.content.lstrip()[:1] == b"<":
                    raise DocsUnread(str(not_one)) from not_one
            for name in named_in(page.content[:MAX_PAGE].decode("utf-8", errors="replace")):
                there = urljoin(page.url, name)
                try:
                    named = await _fetch(place, http, there, with_key=page.at_home)
                    found = await _read(named.content, place, until)
                except (DocsUnread, NotADescription):
                    continue
                # Kept for reading it again: from there, the key would go to an address that only another place names.
                led_home = address.same_place(there, place.base) and not page.at_home
                return Docs(url if led_home else there, found)
            return Docs(url)
    except TimeoutError as error:
        raise DocsUnread("It took too long to answer.") from error


async def find_docs(place: Place, http: httpx.AsyncClient) -> Docs | None:
    """The API's description where servers usually put it, for an admin who didn't say. None: not there."""
    root = str(httpx.URL(place.base).copy_with(path="/")).rstrip("/")
    places = dict.fromkeys(base + usual for usual in USUAL_PLACES for base in (place.base, root))
    until = time.monotonic() + DOCS_SECONDS
    try:
        async with asyncio.timeout(DOCS_SECONDS):
            for url in places:  # one at a time: it's somebody's server
                try:
                    return Docs(url, await _read((await _fetch(place, http, url)).content, place, until))
                except NobodyThere:
                    return None
                except (DocsUnread, NotADescription):
                    continue
    except TimeoutError:
        pass
    return None


async def _read(content: bytes, place: Place, until: float) -> Description:
    """In a thread, which nobody can stop from outside: `until` makes it stop itself, and counts while it waits for
    its turn. Cleaned like any answer: it's kept, and bots read it."""
    key = place.open_key()

    def work() -> Description:
        found = read(content, base=place.base, until=until)
        return replace(found, title=tidy(key.blank(found.title)), operations=tidy(key.blank_all(found.operations)))

    return await asyncio.get_running_loop().run_in_executor(_READERS, work)


async def _fetch(place: Place, http: httpx.AsyncClient, url: str, *, with_key: bool = True) -> _Page:
    """What's at `url`, a few redirects on. The key goes along only to the API's own address, and only as long as
    nobody else sent us there: another server could name an address that does something."""
    key = place.open_key()
    for _ in range(MAX_HOPS):
        try:
            address.base_address(url.partition("?")[0].partition("#")[0])
            with_key = with_key and address.same_place(url, place.base)
            headers = {"User-Agent": AGENT, "Accept": "application/json, */*;q=0.8", "Accept-Encoding": "gzip"}
            asked = httpx.URL(url)
            if with_key:
                headers |= key.auth_headers()
                asked = asked.copy_merge_params(key.params()) if key.params() else asked
            async with http.stream("GET", asked, headers=headers) as response:
                if response.has_redirect_location:
                    url = urljoin(url, response.headers["location"])
                    continue
                if response.status_code != 200:
                    raise DocsUnread(f"It answered {response.status_code}.")
                content = bytearray()
                async for chunk in unpacked(response):
                    content += chunk
                    if len(content) > MAX_JSON:
                        raise DocsUnread(f"It's larger than {MAX_JSON // 1024 // 1024} MB.")
                return _Page(bytes(content), url, with_key)
        except CantUnpack as error:
            raise DocsUnread(f"What it answered {error}.") from error
        except (httpx.HTTPError, httpx.InvalidURL, address.BadAddress, UnsafeUrl, ValueError) as error:
            raise NobodyThere("Nothing answered there.") from error
    raise DocsUnread("It keeps sending us elsewhere.")
