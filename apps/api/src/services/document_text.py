"""The text of a file a bot reads (`files.read`): text files as they are, PDFs through pypdf (BSD), and Word,
Excel and PowerPoint files through a reader of our own, bounded in the same way (`src/office/reading.py`).

PDFs come from people and the web, and a tiny one can unpack to gigabytes or draw the same text thousands of
times. So reading one is bounded: at most `MAX_PDF_PAGES` pages and `MAX_PDF_TEXT` characters, each page within
`MAX_PAGE_TEXT` and pypdf's limits below, in a worker thread that stops by itself after `PDF_SECONDS`, also
in the middle of a page. A PDF with no text layer (a scan) says so instead of returning nothing.
"""

import asyncio
import io
import logging
import time
from dataclasses import dataclass

from pypdf import PageObject, PdfReader, apply_configuration
from pypdf.errors import LimitReachedError, PyPdfError

from src.office.reading import is_office, office_text
from src.office.unpack import READ_SECONDS

logger = logging.getLogger(__name__)

MAX_PDF_PAGES = 200
MAX_PDF_TEXT = 2_000_000  # characters: a very long book
MAX_PAGE_TEXT = 500_000  # characters: no page a person reads has as many
PDF_SECONDS = 20.0
# For each packed part of a PDF. A page's drawing steps take about 150 bytes of memory each.
MAX_UNPACKED = 20_000_000
MAX_STEPS = 500_000

PDF = "application/pdf"
_TEXT_TYPES = {
    "application/json",
    "application/xml",
    "application/javascript",
    "application/x-yaml",
    "application/yaml",
    "application/toml",
    "application/sql",
    "image/svg+xml",
}


@dataclass(frozen=True)
class DocumentText:
    text: str
    note: str | None = None  # said to the bot alongside the text (pages left out, no text layer)


def is_text(content_type: str) -> bool:
    return content_type.startswith("text/") or content_type.split(";")[0] in _TEXT_TYPES


def is_readable(content_type: str) -> bool:
    """Whether `text_of` can give this file's words: text files, PDFs and Office files."""
    return is_text(content_type) or content_type.split(";")[0] == PDF or is_office(content_type)


async def text_of(data: bytes, content_type: str) -> DocumentText | None:
    """The file's text, or None when it isn't a kind BotDesk reads (images, video, archives)."""
    if is_text(content_type):
        return DocumentText(data.decode("utf-8", errors="replace"))
    if is_office(content_type):
        return await _office_text(data, content_type)
    if content_type.split(";")[0] != PDF:
        return None
    try:
        return await asyncio.wait_for(asyncio.to_thread(_pdf_text, data), PDF_SECONDS)
    except TimeoutError:
        return DocumentText("", note="This PDF took too long to read. Ask a person to share its text another way.")


async def _office_text(data: bytes, content_type: str) -> DocumentText:
    try:
        found = await asyncio.wait_for(asyncio.to_thread(office_text, data, content_type), READ_SECONDS + 5)
    except TimeoutError:  # its reader looks at the clock itself, so only a server that's overloaded gets here
        return DocumentText("", note="This file took too long to read. Try again later.")
    return DocumentText(found.text, note=" ".join(found.notes) or None)


def opens_here(content_type: str) -> bool:
    """Whether BotDesk can look inside such a file, to say that it opens."""
    return content_type == PDF or is_office(content_type)


async def contents_of(data: bytes, content_type: str) -> str | None:
    """What an Office file or a PDF holds, in a few words ("2 sheets, 14 rows"): BotDesk's own look at one it made.
    None: it doesn't open."""
    try:
        if content_type == PDF:
            pages = await asyncio.wait_for(asyncio.to_thread(_pages_of, data), READ_SECONDS + 5)
            return f"{pages} page{'s' if pages != 1 else ''}" if pages else None
        found = await asyncio.wait_for(asyncio.to_thread(office_text, data, content_type), READ_SECONDS + 5)
        return found.contents if found.holds else None
    except Exception as error:  # a broken file breaks its reader in ways no list has, or keeps it busy
        logger.info("A file of type %s doesn't open: %s", content_type, type(error).__name__)
        return None


def _pages_of(data: bytes) -> int:
    try:
        return len(PdfReader(io.BytesIO(data)).pages)
    except (PyPdfError, ValueError, KeyError, RecursionError):
        return 0


def _pdf_text(data: bytes) -> DocumentText:
    with apply_configuration(
        zlib_maximum_output_length=MAX_UNPACKED,
        lzw_maximum_output_length=MAX_UNPACKED,
        run_length_maximum_output_length=MAX_UNPACKED,
        stream_parsing_work_maximum_count=MAX_STEPS,
    ):
        return _read_pages(data)


class _Enough(Exception):
    """This page goes on for too long."""


class _Watch:
    """Looks up from a page at each of its drawing steps. pypdf goes on after an error inside a part that a page
    draws again, but asks here before the next step too, so it stops all the same."""

    def __init__(self, ends: float) -> None:
        self.ends, self.size = ends, 0

    def step(self, *_: object) -> None:
        if self.over:
            raise _Enough

    def words(self, text: str, *_: object) -> None:
        self.size += len(text)

    @property
    def over(self) -> bool:
        return self.size > MAX_PAGE_TEXT or time.monotonic() > self.ends


def _words_on(page: PageObject, ends: float) -> str:
    watch = _Watch(ends)
    words = page.extract_text(visitor_operand_before=watch.step, visitor_text=watch.words) or ""
    if watch.over:
        raise _Enough
    return words.strip()


def _read_pages(data: bytes) -> DocumentText:
    ends = time.monotonic() + PDF_SECONDS  # nobody waits for it after that, and a thread can't be stopped
    read = too_big = size = 0
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            return DocumentText("", note="This PDF is protected with a password, so its text can't be read.")
        pages = reader.pages
        parts = []
        for number, page in enumerate(pages[:MAX_PDF_PAGES], start=1):
            if size > MAX_PDF_TEXT or time.monotonic() > ends:
                break
            read = number
            try:
                words = _words_on(page, ends)
            except (LimitReachedError, _Enough):
                too_big += 1
                continue
            if words:
                words = words.replace("\x7f", "•")  # how a PDF in one of the standard fonts may write it
                parts.append(f"--- Page {number} ---\n{words}")
                size += len(words)
    except (PyPdfError, ValueError, KeyError, TypeError, RecursionError) as error:
        logger.info("A PDF couldn't be read: %s", error)
        return DocumentText("", note="This PDF couldn't be read: it may be damaged.")
    notes = []
    if len(pages) > read:
        notes.append(f"Only the first {read} of its {len(pages)} pages were read.")
    if too_big:
        notes.append(f"{too_big} of its pages {'was' if too_big == 1 else 'were'} too big to read, and left out.")
    if not parts and not too_big:
        notes.append("This PDF has no text in it (perhaps a scan), so there's nothing to read as text.")
    return DocumentText("\n\n".join(parts), note=" ".join(notes) or None)
