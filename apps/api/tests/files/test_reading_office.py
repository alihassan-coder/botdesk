"""Office files a bot reads (ADR 0053): sheets as rows, documents, slides by number; and files made to hurt."""

import io
import struct
import time
import zipfile
from datetime import datetime
from typing import Any

import openpyxl
import pytest
from docx import Document
from pptx import Presentation
from pptx.util import Inches

from src.office import DOCX, PPTX, XLSX, reading, unpack
from src.office.reading import OfficeText, office_text
from src.services import document_text


def _saved(document: Any) -> bytes:
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def test_a_workbook_comes_back_as_rows_with_the_names_of_its_sheets() -> None:
    book = openpyxl.Workbook()
    sheet = book.active
    sheet.title = "Sales"
    sheet.append(["Month", "Sales", "Share", "When", "Paid"])
    sheet.append(["Jan", 1200.5, 0.25, datetime(2026, 1, 31), True])
    sheet["C2"].number_format = "0%"
    sheet.append([])
    sheet["B5"] = "=SUM(B2:B2)"
    hidden = book.create_sheet("Old")
    hidden.sheet_state = "hidden"
    found = office_text(_saved(book), XLSX)
    assert found.text.splitlines() == [
        '--- Sheet "Sales" ---',
        "1: Month | Sales | Share | When | Paid",
        "2: Jan | 1200.5 | 25% | 2026-01-31 | TRUE",
        "5:  | (=SUM(B2:B2))",
        "",
        '--- Sheet "Old" (hidden) ---',
        "(empty)",
    ]
    assert (found.contents, found.notes) == ("2 sheets, 3 rows", [])


def test_a_document_comes_back_with_its_headings_lists_and_tables() -> None:
    doc = Document()
    doc.add_heading("Plan", 1)
    doc.add_paragraph("First things first.")
    doc.add_paragraph("Paint", style="List Bullet")
    table = doc.add_table(2, 2)
    for at, words in enumerate(["What", "Cost", "Rent", "900"]):
        table.cell(at // 2, at % 2).text = words
    found = office_text(_saved(doc), DOCX)
    assert found.text.splitlines() == ["# Plan", "First things first.", "Paint", "What | Cost", "Rent | 900"]
    assert found.contents == "9 words, 1 table"


def test_slides_come_back_by_number_with_their_notes() -> None:
    deck = Presentation()
    first = deck.slides.add_slide(deck.slide_layouts[1])
    first.shapes.title.text = "Where we are"
    first.placeholders[1].text = "Sales are up"
    first.notes_slide.notes_text_frame.text = "Say thanks."
    second = deck.slides.add_slide(deck.slide_layouts[5])
    second.shapes.title.text = "Costs"
    table = second.shapes.add_table(1, 2, Inches(1), Inches(1), Inches(4), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Rent", "900"
    found = office_text(_saved(deck), PPTX)
    assert found.text.splitlines() == [
        *["--- Slide 1 ---", "Where we are", "Sales are up", "Notes: Say thanks.", ""],
        *["--- Slide 2 ---", "Costs", "Rent | 900"],
    ]
    assert found.contents == "2 slides"


async def test_files_read_uses_it() -> None:
    assert document_text.is_readable(XLSX) and document_text.is_readable(
        "application/vnd.ms-excel.sheet.macroEnabled.12"
    )
    assert not document_text.is_readable("application/zip")
    doc = Document()
    doc.add_paragraph("Hello.")
    read = await document_text.text_of(_saved(doc), DOCX)
    assert read is not None and (read.text, read.note) == ("Hello.", None)


# Made to hurt


def _zip(parts: dict[str, bytes], *, packed_as: int = zipfile.ZIP_DEFLATED) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", packed_as) as packed:
        for name, data in parts.items():
            packed.writestr(name, data)
    return out.getvalue()


_MAIN = b'<workbook><sheets><sheet name="S" id="r1"/></sheets></workbook>'
_RELS = b'<Relationships><Relationship Id="r1" Type="x/worksheet" Target="worksheets/sheet1.xml"/></Relationships>'


def _book(sheet: bytes, **more: Any) -> bytes:
    parts = {"xl/workbook.xml": _MAIN, "xl/_rels/workbook.xml.rels": _RELS, "xl/worksheets/sheet1.xml": sheet}
    return _zip({**parts, **more.pop("parts", {})}, **more)


def _quickly(data: bytes, kind: str = XLSX, *, within: float = 12.0) -> OfficeText:
    began = time.monotonic()
    found = office_text(data, kind)
    assert time.monotonic() - began < within
    assert len(found.text) <= reading.MAX_TEXT
    return found


@pytest.mark.parametrize(
    "data",
    [
        b"",
        b"not a zip at all",
        b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\0" * 600,  # protected with a password, or from before 2007
        _zip({"hello.txt": b"hi"}),
        _zip({"xl/workbook.xml": b"<workbook><sheets>"}),
        _book(b"<worksheet/>")[:-40],
        b"PK\x05\x06" + b"\0" * 8 + struct.pack("<LL", 0xFFFFFFF0, 0) + b"\0\0",  # a list of 4 GB
    ],
)
def test_what_isnt_an_office_file_says_so(data: bytes) -> None:
    for kind in (XLSX, DOCX, PPTX):
        assert _quickly(data, kind).notes == [reading.DAMAGED]


def test_a_part_that_unpacks_to_gigabytes_stops_at_the_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "MAX_UNPACKED", 3_000_000)
    bomb = b"<worksheet><sheetData><row r='1'><c t='str'><v>first</v></c></row>" + b" " * 30_000_000
    data = _book(bomb)
    assert len(data) < 100_000
    found = _quickly(data)
    assert "1: first" in found.text and found.notes == ["It's very long: only its first part was read."]


def test_entities_and_document_types_are_refused() -> None:
    laughs = b'<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;&a;&a;">]><worksheet>&b;</worksheet>'
    outside = b'<!DOCTYPE x SYSTEM "file:///etc/passwd"><worksheet/>'
    for sheet in (laughs, outside, laughs.decode().encode("utf-16")):
        assert "damaged" in _quickly(_book(sheet)).notes[0]
        assert _quickly(_zip({"word/document.xml": sheet}), DOCX).notes == [reading.DAMAGED]


def test_a_few_words_used_a_million_times_stop_at_the_longest_text() -> None:
    """Each cell only names the same long piece of text."""
    strings = b"<sst><si><t>" + b"long " * 5_000 + b"</t></si></sst>"
    row = b"<row>" + b'<c t="s"><v>0</v></c>' * 100 + b"</row>"
    found = _quickly(_book(b"<worksheet>" + row * 2_000 + b"</worksheet>", parts={"xl/sharedStrings.xml": strings}))
    assert found.notes == ["It's very long: only its first part was read."]


def test_cells_far_away_dont_make_long_rows() -> None:
    row = b'<row r="7"><c r="A7"><v>1</v></c><c r="XFD7"><v>2</v></c></row>'
    found = _quickly(_book(b"<worksheet>" + row * 50 + b"</worksheet>"))
    assert found.text.splitlines()[1] == "7: 1" and found.notes == ["Only the first 200 columns were read."]


def test_a_part_packed_in_another_way_isnt_opened() -> None:
    """One piece of those can unpack to any size."""
    assert _quickly(_book(b"<worksheet/>", packed_as=zipfile.ZIP_BZIP2)).notes == [reading.DAMAGED]


def test_a_slow_file_stops_by_the_clock(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(unpack, "READ_SECONDS", -1.0)
    assert _quickly(_book(b"<worksheet/>")).notes == ["It's very long: only its first part was read."]


def test_paragraphs_inside_each_other_a_thousand_deep() -> None:
    deep = b"<document>" + b"<p>" * 20_000 + b"<r><t>core</t></r>" + b"</p>" * 20_000 + b"</document>"
    assert _quickly(_zip({"word/document.xml": deep}), DOCX).text == "core"


def test_what_is_there_twice_for_older_programs_is_read_once() -> None:
    twice = (
        b"<document><p><r><AlternateContent><Choice><t>Once</t></Choice><Fallback><p><r><t>Once</t></r></p></Fallback>"
        b"</AlternateContent></r></p></document>"
    )
    assert office_text(_zip({"word/document.xml": twice}), DOCX).text == "Once"
