"""PDFs from people and the web: a tiny file can unpack to gigabytes, and reading one must stay small."""

import zlib

import pytest

from src.services import document_text
from src.services.document_text import text_of
from tests.support.pdf import a_pdf, packed_pdf, redrawn_pdf

PDF = "application/pdf"


@pytest.mark.parametrize(("limit", "most"), [("MAX_STEPS", 1_000), ("MAX_UNPACKED", 1_000)])
async def test_a_page_that_unpacks_to_too_much_is_left_out_and_said(
    monkeypatch: pytest.MonkeyPatch, limit: str, most: int
) -> None:
    page = zlib.compress(b"BT /F1 12 Tf 20 100 Td (Thirty days notice) Tj\n" + b"T*\n" * 2_000 + b"ET")
    whole = await text_of(packed_pdf(page), PDF)
    monkeypatch.setattr(document_text, limit, most)

    read = await text_of(packed_pdf(page), PDF)

    assert whole is not None and "Thirty days notice" in whole.text
    assert read is not None
    assert (read.text, read.note) == ("", "1 of its pages was too big to read, and left out.")


async def test_a_pdf_with_too_much_text_is_read_up_to_a_point(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_text, "MAX_PDF_TEXT", 10)
    page = zlib.compress(b"BT /F1 12 Tf 20 100 Td (Thirty days notice) Tj ET")

    read = await text_of(packed_pdf(page, pages=3), PDF)

    assert read is not None
    assert read.text == "--- Page 1 ---\nThirty days notice"
    assert read.note == "Only the first 1 of its 3 pages were read."


async def test_a_page_that_draws_the_same_words_over_and_over_is_stopped_halfway(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    part = b"BT /F1 12 Tf 20 100 Td (Thirty days notice) Tj ET"
    twice = await text_of(redrawn_pdf(part, times=2), PDF)
    monkeypatch.setattr(document_text, "MAX_PAGE_TEXT", 1_000)
    watches: list[document_text._Watch] = []

    class Seen(document_text._Watch):
        def __init__(self, ends: float) -> None:
            super().__init__(ends)
            watches.append(self)

    monkeypatch.setattr(document_text, "_Watch", Seen)

    read = await text_of(redrawn_pdf(part, times=3_000), PDF)

    assert twice is not None and twice.text.count("Thirty days notice") == 2
    assert read is not None
    assert (read.text, read.note) == ("", "1 of its pages was too big to read, and left out.")
    assert watches[0].size < 1_100  # not all 54,000 characters


async def test_an_ordinary_pdf_is_read_whole() -> None:
    read = await text_of(a_pdf("Thirty days notice"), PDF)
    assert read is not None
    assert ("Thirty days notice" in read.text, read.note) == (True, None)
