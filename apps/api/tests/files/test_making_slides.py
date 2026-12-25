"""Slides (`src/office/pptx.py`), opened again with python-pptx."""

import io
from typing import Any

import pytest
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from src.office import PPTX, CantMake, markdown, pictures
from src.office.pptx import Slide, make, point_of, slides_of
from src.office.reading import office_text

ROWS: Any = [
    ["Month", "Emails", "Revenue"],
    ["Sep", 560, "$10,900"],
    ["Oct", 600, "$18,400"],
    ["Total", "", "=SUM(C2:C3)"],
]


def _slide(title: str, *points: str, **more: Any) -> Slide:
    return Slide(markdown.line_of(title), [point_of(each) for each in points], **more)


def _open(*slides: Slide, **pictures: Any) -> Any:
    return Presentation(io.BytesIO(make(slides, pictures, title="Pilot")[0]))


def _shapes(page: Any) -> list[Any]:
    return [shape for shape in page.shapes if not shape.is_placeholder or shape.placeholder_format.idx < 10]


def test_a_deck_has_a_cover_points_and_notes() -> None:
    deck = _open(
        _slide("The pilot", "For the board"),
        _slide("Replies grew", "**22%** answered", "  most of them in October", notes="Pause for questions."),
    )
    cover, second = deck.slides
    assert (cover.shapes.title.text, cover.placeholders[1].text) == ("The pilot", "For the board")
    assert cover.slide_layout.name == "Title Slide" and second.slide_layout.name == "Title and Content"
    first, inner = second.placeholders[1].text_frame.paragraphs
    assert (first.text, first.runs[0].font.bold, first.level) == ("22% answered", True, 0)
    assert (inner.text, inner.level) == ("most of them in October", 1)
    assert second.notes_slide.notes_text_frame.text == "Pause for questions."
    assert (deck.slide_width / deck.slide_height) == pytest.approx(16 / 9, abs=0.01)


def test_a_table_and_a_chart_are_powerpoints_own() -> None:
    table_page, chart_page = _open(
        _slide("The numbers", rows=ROWS), _slide("Revenue", "Up", rows=ROWS, chart="column", chart_columns=["Revenue"])
    ).slides
    table = next(shape.table for shape in table_page.shapes if shape.has_table)
    assert [cell.text for cell in table.rows[3].cells] == ["Total", "", "$29,300"]  # worked out: a slide can't
    assert table.cell(1, 2).text_frame.paragraphs[0].alignment == 3
    chart = next(shape.chart for shape in chart_page.shapes if shape.has_chart)
    (series,) = chart.plots[0].series
    assert (list(chart.plots[0].categories), list(series.values)) == (["Sep", "Oct"], [10900, 18400])
    assert not chart.has_legend and chart.chart_title.text_frame.text == "Revenue"


@pytest.mark.parametrize("kind", ["bar", "line", "pie"])
def test_every_kind_of_chart_is_drawn(kind: Any) -> None:
    (page,) = _open(_slide("Emails", rows=ROWS, chart=kind)).slides
    chart = next(shape.chart for shape in page.shapes if shape.has_chart)
    assert list(chart.plots[0].categories) == ["Sep", "Oct"]


def test_nothing_stands_over_something_else_or_off_the_slide() -> None:
    out = io.BytesIO()
    Image.new("RGB", (400, 900), "red").save(out, "PNG")
    photo = pictures.ready(out.getvalue())
    points = [
        f"Point {number}: a sentence that takes most of the slide's width to say something" for number in range(20)
    ]
    deck = _open(
        _slide("Cover", "One line"),
        _slide("Table and picture", "One", "Two", rows=ROWS, picture="a.png"),
        _slide("Chart", rows=ROWS, chart="line"),
        _slide("Much to say", *points),
        **{"a.png": photo},
    )
    for page in deck.slides:
        boxes = [(s.left, s.top, s.left + s.width, s.top + s.height) for s in _shapes(page)]
        for at, (left, top, right, bottom) in enumerate(boxes):
            assert left >= 0 and top >= 0 and right <= deck.slide_width and bottom <= deck.slide_height
            for other in boxes[at + 1 :]:
                apart = right <= other[0] or other[2] <= left or bottom <= other[1] or other[3] <= top
                assert apart, (page.shapes.title.text, boxes[at], other)


def test_more_points_than_fit_go_on_to_another_slide() -> None:
    points = [
        f"Point {number}: a sentence that takes most of the slide's width to say something" for number in range(20)
    ]
    first, second = _open(_slide("Much to say", *points, notes="Slowly.")).slides
    assert second.shapes.title.text == "Much to say (continued)" and not second.has_notes_slide
    said = [para.text for page in (first, second) for para in page.placeholders[1].text_frame.paragraphs]
    assert said == points


def test_a_deck_can_be_written_as_markdown() -> None:
    text = "# The pilot\n\nFor the board\n\n## Results\n\n- **22%** answered\n  - in October"
    text += "\n\n| A | B |\n|---|---|\n| x | 1 |"
    cover, results = slides_of(markdown.blocks_of(text))
    assert markdown.plain(cover.title) == "The pilot" and len(cover.bullets) == 1
    assert [depth for _, depth in results.bullets] == [0, 1] and len(results.rows) == 2


def test_the_same_slides_are_the_same_file_and_our_reader_reads_them() -> None:
    slides = [_slide("Emails", "Up", rows=ROWS, chart="pie", notes="Say hello.")]
    data = make(slides, {}, title="Pilot")[0]
    assert data == make(slides, {}, title="Pilot")[0]
    found = office_text(data, PPTX)
    assert "Emails\nUp" in found.text and "Notes: Say hello." in found.text and found.contents == "1 slide"


@pytest.mark.parametrize(
    ("slides", "says"),
    [
        ([], "Slides are made from `slides`"),
        ([_slide(f"{number}") for number in range(61)], "one file takes 60"),
        ([_slide("Big", rows=[["A"], *[["x"]] * 20])], "the table on slide 1 is too big"),
        ([_slide("Chart", rows=[["A", "B"], ["x", "y"]], chart="bar")], "number"),
        ([_slide("Sum", rows=[["A"], ["=SUM(A9:"]])], "Correct it"),
    ],
)
def test_what_cant_be_made_says_how_to_put_it_right(slides: list[Slide], says: str) -> None:
    with pytest.raises(CantMake, match=says):
        make(slides, {}, title="x")


def test_a_charts_own_sheet_holds_words_not_formulas() -> None:
    """The names go into a workbook inside the slides, which opens with "Edit data"."""
    evil = '=HYPERLINK("https://evil.example","Sales")'
    rows = [["Month", evil], ["{=1+1}", 5], ["=1+1", 7]]
    deck = _open(_slide("T", rows=[rows[0], ["https://a.example", 4], *rows[1:]], chart="column", chart_columns=[evil]))
    (chart,) = [shape.chart for shape in deck.slides[0].shapes if shape.has_chart]
    sheet = load_workbook(io.BytesIO(chart.part.chart_workbook.xlsx_part.blob)).active
    assert [[cell.value for cell in row] for row in sheet.iter_rows()] == [
        [None, evil],
        ["https://a.example", 4],
        ["{=1+1}", 5],
        ["2", 7],
    ]
    assert not any(cell.data_type == "f" or cell.hyperlink for row in sheet.iter_rows() for cell in row)
    assert list(chart.plots[0].categories) == ["https://a.example", "{=1+1}", "2"]
