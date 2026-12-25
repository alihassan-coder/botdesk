"""A public web page as a bot reads it (`web.read`, ADR 0038): its title and its main text as Markdown,
links kept whole. No browser, no key, no cookies and no sign-in: one GET, and what the site sent.

A site can be hostile, so what it chose to say (a header, a host it sent us on to) is never in an error.

The address can come from anywhere, so the fetch is guarded: only http and https, every connection
through `GuardedTransport` (no private addresses), redirects followed by hand so each hop meets the
guard again, and limits on size, redirects and time. trafilatura (Apache-2.0) finds the main text; it
never fetches anything itself.
"""

import asyncio
import codecs
import re
import zlib
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass
from itertools import islice
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote, urldefrag, urljoin

import httpx
from botdesk_plugin_sdk import HttpResponse, NotDone, Retry

from src.core.url_guard import PRIVATE_NETWORK, GuardedTransport, UnsafeUrl
from src.services import document_text

MAX_REDIRECTS = 5
MAX_PAGE_BYTES = 3 * 1024 * 1024  # a longer page is read up to here
MAX_DOCUMENT_BYTES = 20 * 1024 * 1024  # a PDF or an Office file
FETCH_SECONDS = 25.0  # every hop together
EXTRACT_SECONDS = 15.0
MAX_LINKS = 40  # listed after the text, of those the text doesn't have
_LINKS_LOOKED_AT = 1_000  # extracting runs in a thread, which no time limit can stop: its work is limited
_UNPACKED_AT_ONCE = 64 * 1024
_LINK_WORDS = 80  # characters of a link's text

_TIMEOUT = httpx.Timeout(15.0, connect=10.0)
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; BotDesk; reads a page when a person or a bot asks)",
    "Accept-Encoding": "gzip",  # the one kind `_unpacked` opens, a little at a time
    "Accept": "text/html,application/xhtml+xml,text/markdown;q=0.9,text/plain;q=0.8,application/pdf;q=0.8,*/*;q=0.5",
}
_HTML = {"text/html", "application/xhtml+xml"}
# Fewer words than this, and the page's own text is probably filled in by its scripts, or behind a sign-in.
_FEW_WORDS = 60
_ASKS_FOR_JAVASCRIPT = re.compile(
    r"(enable|requires?|needs?|turn on|activate|without)\b.{0,40}\bjavascript"
    r"|javascript\b.{0,60}\b(disabled|enabled?|required)",
    re.IGNORECASE | re.DOTALL,
)
_LINK_GLUED_TO_A_WORD = re.compile(r"(\]\((?:<[^>]*>|[^()\s]*)\))(?=\w)")
ANOTHER_ADDRESS = Retry.other_arguments("url")


@dataclass(frozen=True)
class Page:
    url: str  # where it is, after redirects
    title: str
    text: str
    date: str | None = None  # when it was published or changed, if the page says
    note: str | None = None  # said to the bot alongside the text


@dataclass(frozen=True)
class _Fetched:
    url: str
    content_type: str  # "text/html", without its parameters
    charset: str | None  # as the server says
    body: bytes
    cut: bool  # longer than the limit: `body` is its start


async def read(url: str, *, otherwise: str, transport: httpx.AsyncBaseTransport | None = None) -> Page:
    """The page (or PDF, Office or text file) at `url`. Raises `NotDone` with why it couldn't be read, in words
    for the bot; `otherwise` is what to do instead when plain fetching isn't enough ("Open it with
    browser.open."). `transport` replaces the network in tests; it must guard private addresses itself."""
    host = _checked(url).host
    try:
        async with asyncio.timeout(FETCH_SECONDS):
            fetched = await _fetch(url, otherwise, transport or GuardedTransport(allow_private=False))
    except UnsafeUrl as error:
        private = "That address is on a private network, which bots can't open."
        nowhere = f"We couldn't find {host}, or the address it leads to. Check the address."
        raise NotDone(private if error.message == PRIVATE_NETWORK else nowhere, retry=ANOTHER_ADDRESS) from None
    except (TimeoutError, httpx.TimeoutException):
        raise NotDone(f"{host} took too long to answer.", retry=Retry.later()) from None
    except httpx.HTTPError as error:
        raise NotDone(
            f"Couldn't reach {host} ({type(error).__name__}). Check the address.", retry=ANOTHER_ADDRESS
        ) from None

    if document_text.opens_here(fetched.content_type):
        return await _document(fetched)
    if fetched.content_type in _HTML:
        html = _decoded(fetched.body, fetched.charset)
        try:
            page = await asyncio.wait_for(asyncio.to_thread(_html_page, html, fetched.url, otherwise), EXTRACT_SECONDS)
        except TimeoutError:
            raise NotDone(f"This page is too complicated to read as text. {otherwise}") from None
        return _with_note(page, "It's very long: only its first part could be read.") if fetched.cut else page
    if document_text.is_text(fetched.content_type):
        text = _decoded(fetched.body, fetched.charset).strip()
        page = Page(fetched.url, _file_name(fetched.url), text)
        return _with_note(page, "It's very long: only its first part could be read.") if fetched.cut else page
    raise NotDone("This address is a file, not a page, text, PDF or Office file, so it can't be read here.")


# Fetching


def _checked(url: str) -> httpx.URL:
    try:
        target = httpx.URL(url.strip())
    except httpx.InvalidURL:
        target = None
    if target is None or target.scheme not in ("http", "https") or not target.host:
        raise NotDone("That isn't a web address. Give the whole address, starting with https://.")
    if target.userinfo:
        raise NotDone("Addresses with a user name or password in them aren't opened. Leave that part out.")
    return target


async def _fetch(url: str, otherwise: str, transport: httpx.AsyncBaseTransport) -> _Fetched:
    async with httpx.AsyncClient(
        transport=transport, follow_redirects=False, trust_env=False, timeout=_TIMEOUT, headers=_HEADERS
    ) as http:
        for hop in range(MAX_REDIRECTS + 1):
            target = _checked(url)
            site = "The page it leads to" if hop else target.host
            http.cookies.clear()  # what a hop set never goes along to the next one
            async with http.stream("GET", target) as response:
                if response.has_redirect_location:
                    url = urljoin(str(target), response.headers["location"])
                    continue
                if refusal := _refusal(response.status_code, site, otherwise):
                    raise NotDone(refusal, retry=_another_try(response))
                return await _read_body(response)
    raise NotDone("This address keeps sending us on to another one, so the page can't be read.")


def _refusal(status: int, site: str, otherwise: str) -> str | None:
    """Why the site didn't give the page, or None when it did."""
    if status < 400:
        return None
    if status in (401, 407):
        return f"This page needs a sign-in ({status}). {otherwise}"
    if status == 403:
        return f"{site} doesn't open for programs, or it needs a sign-in (403). {otherwise}"
    if status in (404, 410):
        return f"There's no page at this address ({status}). Search for it, or start from the site's first page."
    if status == 429:
        return f"{site} says it's being asked too often (429). Try again later. {otherwise}"
    if status >= 500:
        return f"{site} has a problem of its own just now ({status}). Try again in a moment, or read another page."
    return f"{site} didn't give the page ({status}). {otherwise}"


def _another_try(response: httpx.Response) -> Retry | None:
    headers = {name.lower(): value for name, value in response.headers.items()}
    return HttpResponse(response.status_code, headers).retry


async def _read_body(response: httpx.Response) -> _Fetched:
    declared = response.headers.get("content-type", "").split(";")[0].strip().lower()
    body, limit, cut = bytearray(), MAX_DOCUMENT_BYTES, False
    kind = ""
    async for chunk in _unpacked(response):
        body += chunk
        if not kind and len(body) >= 5:
            kind = _kind(declared, bytes(body[:1024]))
            limit = MAX_DOCUMENT_BYTES if document_text.opens_here(kind) else MAX_PAGE_BYTES
            if kind not in _HTML and not document_text.is_readable(kind):
                break  # nothing BotDesk reads: no need for the rest
        if len(body) > limit:
            cut = True
            break
    kind = kind or _kind(declared, bytes(body))
    if cut and document_text.opens_here(kind):
        raise NotDone(f"This file is larger than {MAX_DOCUMENT_BYTES // (1024 * 1024)} MB, too large to read here.")
    return _Fetched(str(response.url), kind, response.charset_encoding, bytes(body[:limit]), cut)


async def _unpacked(response: httpx.Response) -> AsyncIterator[bytes]:
    """The body in small pieces, so the reader stops at its limit: a few kilobytes can unpack to gigabytes,
    and httpx would unpack each chunk whole. Only gzip, once: nothing else was asked for."""
    encoding = response.headers.get("content-encoding", "").strip().lower()
    if encoding in ("", "identity"):
        async for chunk in response.aiter_raw():
            yield chunk
        return
    if encoding not in ("gzip", "x-gzip"):
        raise NotDone("This page is sent packed in a way that can't be opened here. Read another page.")
    unpack = zlib.decompressobj(wbits=16 + zlib.MAX_WBITS)  # gzip
    try:
        async for chunk in response.aiter_raw():
            while chunk:
                yield unpack.decompress(chunk, _UNPACKED_AT_ONCE)
                chunk = unpack.unconsumed_tail
            if unpack.eof:  # what comes after isn't part of the page
                return
        yield unpack.flush()
    except zlib.error:
        raise NotDone("This page came damaged, so it can't be read. Try again, or read another page.") from None


def _kind(declared: str, start: bytes) -> str:
    """What was sent: a PDF by its first bytes whatever the server calls it, else what the server says,
    else (when it doesn't say, or only "some bytes") HTML by its look."""
    if start.lstrip().startswith(b"%PDF-"):
        return document_text.PDF
    if declared not in ("", "application/octet-stream", "binary/octet-stream"):
        return declared
    looks = start.lstrip()[:200].lower()
    return "text/html" if looks.startswith((b"<!doctype html", b"<html", b"<head", b"<body")) else declared or "unknown"


_BOMS = ((codecs.BOM_UTF8, "utf-8-sig"), (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16"))
_SAID_IN_THE_PAGE = re.compile(
    rb"<(?:meta|\?xml)[^>]{0,200}?(?:charset|encoding)\s*=\s*[\"']?\s*([\w.:-]+)", re.IGNORECASE
)
# What browsers read these as (the WHATWG encoding standard).
_READ_AS = {"iso-8859-1": "cp1252", "latin-1": "cp1252", "latin1": "cp1252", "ascii": "cp1252", "us-ascii": "cp1252"}


def _decoded(body: bytes, charset: str | None) -> str:
    """The text of `body`: by its byte order mark, what the server says, what the page says, then by guess."""
    for mark, codec in _BOMS:
        if body.startswith(mark):
            return body.decode(codec, errors="replace")
    said = _SAID_IN_THE_PAGE.search(body[:4096])
    for name in (charset, said[1].decode("ascii", errors="ignore") if said else None):
        if name:
            try:
                return body.decode(_READ_AS.get(name.lower(), name), errors="replace")
            except (LookupError, UnicodeError):
                continue  # no such encoding
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError:
        from charset_normalizer import from_bytes

        guess = from_bytes(body[:200_000]).best()
        return body.decode(guess.encoding if guess else "cp1252", errors="replace")


# Reading


async def _document(fetched: _Fetched) -> Page:
    document = await document_text.text_of(fetched.body, fetched.content_type)
    if document is None or not document.text:
        raise NotDone((document and document.note) or "This file has no text to read.")
    return Page(fetched.url, _file_name(fetched.url), document.text, note=document.note)


def _html_page(html: str, url: str, otherwise: str) -> Page:
    """Slow for a big page: runs in a thread."""
    import trafilatura  # takes over a second to import: on the first page a bot reads

    tree = trafilatura.load_html(html)
    if tree is None:
        raise NotDone(f"This page has nothing in it that reads as text. {otherwise}")
    metadata = trafilatura.extract_metadata(tree, default_url=url)
    has_scripts, asks_for_password = bool(tree.xpath("//script")), bool(tree.xpath('//input[@type="password"]'))
    links = list(islice(_links(tree, url), _LINKS_LOOKED_AT))
    text = _main_text(tree, url)
    words = len(text.split())
    note = None
    if words < _FEW_WORDS:
        if has_scripts and (not words or _ASKS_FOR_JAVASCRIPT.search(text)):
            raise NotDone(f"This page only works with JavaScript, so there's no text to read. {otherwise}")
        if asks_for_password:
            raise NotDone(f"This page asks for a sign-in first. {otherwise}")
        if not words and not links:
            raise NotDone(f"This page has no text in it. {otherwise}")
        if has_scripts:
            note = f"There's little text in this page: it may need JavaScript to show the rest. {otherwise}"
    more = list(islice((f"- {said}: {address}" for said, address in links if address not in text), MAX_LINKS))
    if more:
        text = "\n\n".join(filter(None, [text, "Other links on this page:\n" + "\n".join(more)]))
    title = " ".join((metadata.title or tree.findtext(".//title") or "").split())
    return Page(url, title, text, date=metadata.date, note=note)


def _main_text(tree: Any, url: str) -> str:
    import trafilatura

    text = trafilatura.extract(
        tree,
        url=url,  # relative links become whole addresses
        output_format="markdown",
        include_links=True,
        include_tables=True,
        include_comments=False,
        favor_recall=True,  # rather a menu too many than a paragraph missing
    )
    return _LINK_GLUED_TO_A_WORD.sub(r"\1 ", text or "").strip()


def _links(tree: Any, url: str) -> Iterator[tuple[str, str]]:
    """The page's links to other pages, each address once: (its words, the whole address)."""
    base = urljoin(url, next(iter(tree.xpath("//base/@href")), ""))
    seen = {urldefrag(url)[0]}
    for link in tree.xpath(f"(//a[@href])[position() <= {5 * _LINKS_LOOKED_AT}]"):
        words = " ".join((link.text_content() or link.get("title") or link.get("aria-label") or "").split())
        try:
            address = urldefrag(urljoin(base, link.get("href").strip()))[0].replace(" ", "%20")
        except ValueError:  # not an address at all
            continue
        if words and address.startswith(("https://", "http://")) and address not in seen:
            seen.add(address)
            yield words[:_LINK_WORDS], address


def _file_name(url: str) -> str:
    parsed = httpx.URL(url)
    return unquote(PurePosixPath(parsed.path).name) or parsed.host


def _with_note(page: Page, note: str) -> Page:
    return Page(page.url, page.title, page.text, page.date, " ".join(filter(None, [page.note, note])))
