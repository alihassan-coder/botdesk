"""PDFs (`src/office/pdf.py`), read again with pypdf."""

import io
from typing import Any

import pytest
from PIL import Image
from pypdf import PdfReader

from src.office import CantMake, markdown, pictures
from src.office.pdf import make


def _make(text: str, **pictures: Any) -> tuple[PdfReader, list[str]]:
    data, notes = make(markdown.blocks_of(text), pictures, title="Report")
    return PdfReader(io.BytesIO(data)), notes


def _text(pdf: PdfReader) -> str:
    return "\n".join(page.extract_text() for page in pdf.pages).replace("\x7f", "•")


def test_a_report_keeps_its_words_headings_links_and_tables() -> None:
    pdf, notes = _make(
        "# Sales\n\nUp **12%**, see [the list](https://example.com/list).\n\n## Months\n\n1. January\n2. February\n"
        "   - online\n\n| Month | Sales |\n|---|---|\n| Jan | $1,200 |\n\n> Well done.\n\n---\n\n```\na  = 1\n```"
    )
    text = _text(pdf)
    for words in (
        "Sales",
        "Up 12%, see the list.",
        "1.",
        "January",
        "•",
        "$1,200",
        "Well done.",
        "a  = 1",
    ):
        assert words in text, words
    outline: Any = pdf.outline
    assert outline[0].title == "Sales" and outline[1][0].title == "Months"
    links: Any = pdf.pages[0]["/Annots"]
    assert links[0].get_object()["/A"]["/URI"] == "https://example.com/list"
    assert pdf.metadata is not None and pdf.metadata.title == "Report" and not notes


def test_a_long_table_goes_on_with_its_headings_and_pages_have_numbers() -> None:
    rows = "\n".join(f"| row {number} | {number} |" for number in range(120))
    pdf, _ = _make(f"| Name | Count |\n|---|---|\n{rows}")
    pages = [page.extract_text() for page in pdf.pages]
    assert len(pages) == 4 and all("Name" in page for page in pages)  # and no empty one at the end
    assert [page.split()[0] for page in pages] == ["Name", "2", "3", "4"]


def test_polish_turkish_and_russian_come_out_with_a_font_of_our_own() -> None:
    pdf, notes = _make("# Zażółć gęślą jaźń\n\nİstanbul, kahve. **Привет, мир** ✓ 🚀")
    text = _text(pdf)
    assert "Zażółć gęślą jaźń" in text and "İstanbul, kahve" in text and "Привет, мир" in text and "[x]" in text
    assert notes == ["Left out, because no PDF font here has them: 🚀"]


@pytest.mark.parametrize(
    ("text", "script"),
    [
        ("سلام دنیا", "Arabic"),
        ("یہ ایک رپورٹ ہے", "Arabic"),
        ("季度报告", "Chinese"),
        ("नमस्ते", "Hindi"),
        ("שלום", "Hebrew"),
    ],
)
def test_letters_no_font_here_has_are_refused_with_what_to_do(text: str, script: str) -> None:
    with pytest.raises(CantMake, match=rf"{script} letters can't be drawn in a PDF.*\.docx"):
        _make(f"# Report\n\n{text}")


def test_words_cant_give_the_page_orders() -> None:
    """What the bot writes is text, never the markup the PDF maker reads."""
    pdf, _ = _make('Use `<font size="90">` & <img src="file:///etc/passwd"/> in 5 < 6 &amp; [x](javascript:alert(1))')
    text = _text(pdf)
    assert '<font size="90">' in text and "5 < 6" in text and "/etc/passwd" not in text
    assert "/Annots" not in pdf.pages[0]


def test_a_picture_goes_in_and_the_same_text_is_the_same_file() -> None:
    out = io.BytesIO()
    Image.new("RGB", (900, 1_800), "blue").save(out, "PNG")
    ready = {"a.png": pictures.ready(out.getvalue())}
    blocks = markdown.blocks_of("# Chart\n\n![By month](a.png)")
    data, _ = make(blocks, ready, title="x")
    assert data == make(blocks, ready, title="x")[0]
    pdf = PdfReader(io.BytesIO(data))
    assert sum(len(page.images) for page in pdf.pages) == 1 and "By month" in _text(pdf)


def test_wide_and_deep_tables_still_fit() -> None:
    headings = "|" + "|".join(f"Column {number}" for number in range(14)) + "|"
    wide, _ = _make(
        headings + "\n" + "|---" * 14 + "|\n" + "|" + "|".join(["Averylongwordwithoutanyspaces"] * 14) + "|"
    )
    assert len(wide.pages) >= 1
    with pytest.raises(CantMake, match="too much text for a page"):
        _make("| A |\n|---|\n| " + "word " * 2_000 + "|")


@pytest.mark.parametrize(("columns", "letters"), [(8, 1_400), (12, 700), (2, 1_400), (18, 100)])
def test_a_wide_table_with_long_cells_goes_on_over_the_page(columns: int, letters: int) -> None:
    long = " ".join(["word"] * (letters // 5))
    head, line = "|" + "H|" * columns, "|" + "---|" * columns
    pdf, _ = _make(f"{head}\n{line}\n|{'|'.join([long] * columns)}|\n|{'|'.join(['end'] * columns)}|\n\nAfter it.")
    text = _text(pdf)
    assert text.count("word") == columns * (letters // 5) and "After it." in text


def test_a_table_wider_than_any_page_is_refused_in_words() -> None:
    row = "|" + "a|" * 40
    with pytest.raises(CantMake, match=r"40 columns doesn't fit.*\.xlsx"):
        _make(f"{row}\n|{'---|' * 40}\n{row}")
