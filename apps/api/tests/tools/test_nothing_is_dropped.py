"""Make files (ADR 0053): whatever a bot gives for a file is in it, or the call is refused with where to put it."""

import io
import time
from typing import Any

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation
from pydantic import ValidationError

from src.office import CantMake, markdown
from src.plugins.workshop import WriteArgs
from src.services.workshop_tools import WorkshopTools
from tests.support.kept_files import KeptFiles


def _slide(**given: Any) -> Any:
    return WriteArgs.model_validate({"path": "a.pptx", "slides": [given]}).slides[0]


@pytest.mark.parametrize(
    ("point", "lines"),
    [
        ({"title": "Open late", "text": "Until nine on Fridays"}, ["Open late", "  Until nine on Fridays"]),
        ({"text": "Until nine", "title": "Open late"}, ["Open late", "  Until nine"]),
        ({"text": "Sales", "value": 1200}, ["Sales", "  1200"]),
        ({"text": "Sales", "bullets": ["Online", ["At night"]]}, ["Sales", "  Online", "    At night"]),
        ({"text": "Online", "level": 1}, ["  Online"]),
        ({"text": "Sales", "bold": True}, ["Sales"]),
        ({"text": "Sales", "detail": {"text": "Online"}}, ["Sales", "  Online"]),
    ],
)
def test_every_word_of_a_point_is_kept(point: Any, lines: list[str]) -> None:
    assert _slide(title="T", bullets=[point]).bullets == lines


def test_a_slide_keeps_what_it_calls_by_another_name() -> None:
    slide = _slide(heading="Plan", subtitle="For May", bullets=["One"], body="Two\nThree", speaker_notes="Smile.")
    assert (slide.title, slide.bullets, slide.notes) == ("Plan", ["For May", "One", "Two", "Three"], "Smile.")
    assert _slide(title="T", image="a.png", layout="title_slide").picture == "a.png"


@pytest.mark.parametrize(
    ("given", "says"),
    [
        ({"slides": [{"title": "T", "footer": "Secret"}]}, "a slide has no `footer`"),
        ({"slides": [{"title": "T", "rows": [["A"], [1]], "table": [["B"], [2]]}]}, "both `rows` and `table`"),
        ({"sheets": [{"rows": [["A"], [1]], "totals": [3]}]}, "a sheet has no `totals`"),
        ({"sheets": [{"columns": [{"key": "a"}], "rows": [[1]]}]}, "headings"),
        ({"text": "x", "title": "The plan"}, "there's no `title` here"),
    ],
)
def test_what_has_no_place_is_refused_with_the_names_that_do(given: dict[str, Any], says: str) -> None:
    with pytest.raises(ValidationError, match=says):
        WriteArgs.model_validate({"path": "a.pptx", **given})


def test_sheets_too_go_by_other_names() -> None:
    args = WriteArgs.model_validate({"path": "a.xlsx", "sheets": [{"title": "May", "data": [["A"], [1]]}]})
    assert (args.sheets[0].name, args.sheets[0].rows) == ("May", [["A"], [1]])
    args = WriteArgs.model_validate({"path": "a.xlsx", "sheets": {"May": [["A"], [1]], "June": [["B"], [2]]}})
    assert [(sheet.name, sheet.rows) for sheet in args.sheets] == [("May", [["A"], [1]]), ("June", [["B"], [2]])]


async def _made(**args: Any) -> tuple[bytes, str]:
    files = KeptFiles()
    result = await WorkshopTools(files, None).write(files.ctx, WriteArgs.model_validate(args))  # type: ignore[arg-type]
    return files.data, str(result.get("note") or "")


TABLE = "| Item | Cost |\n|---|---|\n| Rent | 900 |"


@pytest.mark.parametrize(
    ("args", "says"),
    [
        ({"path": "a.xlsx", "sheets": [{"rows": [["A"], [1]]}], "text": "Read me."}, "only `sheets`"),
        ({"path": "a.xlsx", "text": f"The costs so far:\n\n{TABLE}"}, "“The costs so far:” isn't in one"),
        ({"path": "a.xlsx", "text": f"{TABLE}\n\n## And then"}, "“And then” isn't in one"),
        ({"path": "a.docx", "text": "x", "slides": [{"title": "T"}]}, r"`slides` only go in a \.pptx"),
        ({"path": "a.pptx", "text": "# More", "slides": [{"title": "T"}]}, "not both"),
        (
            {
                "path": "a.pptx",
                "slides": [
                    {"title": "T", "rows": [["A", "City"], ["x", "y"]], "chart": "bar", "chart_columns": ["City"]}
                ],
            },
            "“City” holds no numbers",
        ),
    ],
)
async def test_what_a_kind_of_file_cant_hold_is_refused(args: dict[str, Any], says: str) -> None:
    with pytest.raises(CantMake, match=says):
        await _made(**args)


async def test_two_tables_and_two_pictures_under_one_heading_get_a_slide_each() -> None:
    data, _ = await _made(path="a.pptx", text=f"# Costs\n\n{TABLE}\n\n{TABLE.replace('Rent', 'Power')}\n\nAll paid.")
    first, second = Presentation(io.BytesIO(data)).slides
    tables = [shape.table for page in (first, second) for shape in page.shapes if shape.has_table]
    assert [table.cell(1, 0).text for table in tables] == ["Rent", "Power"]
    assert (first.shapes.title.text, second.shapes.title.text) == ("Costs", "Costs (continued)")
    assert second.placeholders[1].text == "All paid."


async def test_a_chart_says_which_columns_it_leaves_out() -> None:
    rows = [["Month", "Sales", "Units"], ["Jan", "$900", 40], ["Feb", "$950", 42]]
    _, note = await _made(path="a.pptx", slides=[{"title": "T", "rows": rows, "chart": "column"}])
    assert "The chart on slide 1 leaves out Units" in note


async def test_control_characters_break_no_file() -> None:
    """A form feed comes along with text from a PDF; no Office file may hold one."""
    text = "# One\x0cpage\n\nA\x0bB\x07C &#12; \ud800end\n\n```\nx\x0cy\n```\n\n| A\x0c |\n|---|\n| b\x01 |"
    data, _ = await _made(path="a.docx", text=text)
    assert Document(io.BytesIO(data)).tables[0].cell(1, 0).text == "b"
    assert (await _made(path="a.pdf", text=text))[0]
    assert (await _made(path="a.pptx", text=text))[0]
    slide = {"title": "T\x0c", "bullets": '["a\\u000cb"]', "notes": "n\x0c", "rows": [["A\x0c"], ["b\x0c"]]}
    data, _ = await _made(path="a.pptx", slides=[slide])
    assert Presentation(io.BytesIO(data)).slides[0].placeholders[1].text_frame.paragraphs[0].text == "a b"
    data, _ = await _made(path="a.xlsx", sheets=[{"name": "S\x0c", "rows": [["A\x0c"], ["b\x0c"]]}])
    assert load_workbook(io.BytesIO(data)).active["A2"].value.strip() == "b"


async def test_what_only_looks_like_a_tag_stays() -> None:
    text = "Dear <name>,\n\n<Company>\n\n<div>Well <b>done</b></div>\n\n<!-- a remark -->"
    data, _ = await _made(path="a.docx", text=text)
    words = [para.text.strip() for para in Document(io.BytesIO(data)).paragraphs]
    assert words == ["Dear <name>,", "<Company>", "Well done"]


def test_tags_that_never_end_dont_hold_the_server_up() -> None:
    began = time.monotonic()
    for text in ("<div>" + "<!--" * 50_000, "<div><" + "a" * 200_000, "<div>" + "<a" * 100_000):
        assert markdown.blocks_of(text)
    assert time.monotonic() - began < 5
