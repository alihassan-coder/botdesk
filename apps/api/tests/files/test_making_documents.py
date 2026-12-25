"""Word documents BotDesk makes from Markdown (ADR 0053), opened again with python-docx."""

import io

from docx import Document
from docx.document import Document as Doc
from docx.oxml.ns import qn
from PIL import Image

from src.office import docx, pictures
from src.office.markdown import blocks_of

REPORT = """# Quarterly report

We grew **12%**, with *steady* costs. See [the numbers](https://example.com/n?a=1&b=2) and `report.csv`.

## What changed

1. New prices
   - Starter at $9
2. A second warehouse

Then:

1. Paint
2. Shelves

| Month | Revenue | Note |
|---|---|---|
| Oct | $4,000 | Launch<br>week |
| Nov | $4,400 | **Best** ever |

> Nobody was hired for this.
"""


def _make(text: str, **ready: pictures.Ready) -> Doc:
    return Document(io.BytesIO(docx.make(blocks_of(text), ready, title="Report")))


def _numbers(doc: Doc) -> list[tuple[str, str, str]]:
    found = []
    for para in doc.paragraphs:
        if (number := para._p.find(f".//{qn('w:numPr')}")) is not None:
            level, list_id = number.find(qn("w:ilvl")), number.find(qn("w:numId"))
            found.append((para.text, level.get(qn("w:val")), list_id.get(qn("w:val"))))
    return found


def test_headings_words_and_links_are_words_own() -> None:
    doc = _make(REPORT)
    assert [(p.style.name, p.text) for p in doc.paragraphs if p.style and p.style.name.startswith("Heading")] == [
        ("Heading 1", "Quarterly report"),
        ("Heading 2", "What changed"),
    ]
    first = doc.paragraphs[1]
    assert first.text == "We grew 12%, with steady costs. See the numbers and report.csv."
    assert [run.text for run in first.runs if run.bold] == ["12%"]
    assert [run.text for run in first.runs if run.italic] == ["steady"]
    assert [link.address for link in first.hyperlinks] == ["https://example.com/n?a=1&b=2"]


def test_a_second_list_counts_from_one_again() -> None:
    (prices, starter, warehouse, paint, shelves) = _numbers(_make(REPORT))
    assert (prices[1], starter[1]) == ("0", "1")
    assert prices[2] == warehouse[2] and paint[2] == shelves[2]
    assert len({prices[2], starter[2], paint[2]}) == 3


def test_a_table_keeps_its_cells_and_repeats_its_headings() -> None:
    (table,) = _make(REPORT).tables
    assert [[cell.text for cell in row.cells] for row in table.rows] == [
        ["Month", "Revenue", "Note"],
        ["Oct", "$4,000", "Launch\nweek"],
        ["Nov", "$4,400", "Best ever"],
    ]
    assert table.rows[0]._tr.find(f".//{qn('w:tblHeader')}") is not None
    assert table.rows[1].cells[1].paragraphs[0].alignment == 2  # numbers stand to the right


def test_a_picture_goes_in_with_its_words() -> None:
    out = io.BytesIO()
    Image.new("RGB", (3_000, 1_500), "red").save(out, "PNG")
    ready = pictures.ready(out.getvalue())
    assert (ready.width, ready.height) == (2_000, 1_000)
    doc = _make("Look:\n\n![Sales by month](chart.png)", **{"chart.png": ready})
    (shape,) = doc.inline_shapes
    page = doc.sections[0]
    assert page.page_width and page.left_margin and shape.width <= page.page_width - 2 * page.left_margin
    assert shape._inline.docPr.get("descr") == "Sales by month" and doc.paragraphs[-1].text == "Sales by month"


def test_urdu_reads_from_the_right() -> None:
    urdu = _make("یہ ایک جملہ ہے\n\nAnd English.").paragraphs
    assert urdu[0]._p.find(f".//{qn('w:bidi')}") is not None
    assert urdu[1]._p.find(f".//{qn('w:bidi')}") is None


def test_the_same_words_make_the_same_bytes_and_long_ones_get_page_numbers() -> None:
    assert docx.make(blocks_of(REPORT), {}, title="a") == docx.make(blocks_of(REPORT), {}, title="a")
    assert "PAGE" not in _make(REPORT).sections[0].footer._element.xml
    assert "PAGE" in _make("word " * 600).sections[0].footer._element.xml
