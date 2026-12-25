"""Make files (ADR 0053): `workshop.write` as a run calls it. What a model writes in its own ways, where the file
goes, what BotDesk checks, how it's undone, and the card people get with the reply."""

import io
import uuid
from collections.abc import AsyncIterator
from typing import Any

import pytest
from botdesk_plugin_sdk import NotDone
from docx import Document
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

from src.office import DOCX, XLSX
from src.plugins.workshop import WriteArgs
from src.services.file_tools import ToolFailed
from tests.checking.test_check_step import Office, office
from tests.support.bot_at_work import BotAtWork, a_bot_at_work

__all__ = ["office"]

ROWS: list[list[Any]] = [["Month", "Sales"], ["Jan", 1200], ["Feb", 1350], ["Total", "=SUM(B2:B3)"]]


@pytest.fixture
async def writer() -> AsyncIterator[BotAtWork]:
    async with a_bot_at_work("Writer") as work:
        yield work


async def _file(work: BotAtWork, path: str) -> bytes:
    """As a person downloads it."""
    files = (await work.client.get(f"{work.org}/files", params={"botId": work.bot["id"]})).json()
    (found,) = [file for file in files if file["path"] == path]
    answer = await work.client.get(f"{work.org}/files/{found['id']}/content")
    assert answer.headers["content-type"] == found["contentType"]
    return answer.content


async def _checked(work: BotAtWork, result: dict[str, Any], **args: Any) -> tuple[bool, str]:
    tool = work.app.state.runs.registry.get("workshop.write")
    found = await tool.spec.confirm(tool.spec.args_model(**args), result, work.ctx)
    return found.confirmed, found.detail


async def test_a_workbook_is_made_kept_and_checked(writer: BotAtWork) -> None:
    args: dict[str, Any] = {"path": "reports/sales.xlsx", "sheets": [{"name": "Sales", "rows": ROWS}]}
    made = await writer.call("workshop.write", **args)
    assert (made["path"], made["type"], made["results"]) == ("reports/sales.xlsx", XLSX, {"Sales!B4": "2,550"})
    book = load_workbook(io.BytesIO(await _file(writer, "reports/sales.xlsx")))
    assert book["Sales"]["B4"].value == "=SUM(B2:B3)"
    assert await _checked(writer, made, **args) == (True, "BotDesk read it back and it opens: 1 sheet, 4 rows.")

    await writer.call("files.delete", path="reports/sales.xlsx")
    assert (await _checked(writer, made, **args))[0] is False


async def test_a_document_takes_pictures_from_the_bots_files(writer: BotAtWork) -> None:
    out = io.BytesIO()
    Image.new("RGB", (40, 30), "green").save(out, "PNG")
    upload = {"file": ("my chart.png", out.getvalue(), "image/png")}
    await writer.client.post(f"{writer.org}/files", data={"botId": writer.bot["id"]}, files=upload)
    text = "# Plan\n\n![A chart](my%20chart.png)\n\n![Far away](https://example.com/x.png)\n\nThat's all."
    made = await writer.call("workshop.write", path="plan.docx", text=text)
    assert made["type"] == DOCX and "only pictures from your Files" in made["note"]
    doc = Document(io.BytesIO(await _file(writer, "plan.docx")))
    assert doc.paragraphs[0].text == "Plan" and len(doc.inline_shapes) == 1

    with pytest.raises(NotDone, match=r"no picture called gone\.png"):
        await writer.call("workshop.write", path="plan.docx", text="![x](gone.png)")
    await writer.call("files.save", path="notes.md", text="# Not a picture")
    with pytest.raises(NotDone, match=r"notes\.md can't go in"):
        await writer.call("workshop.write", path="plan.docx", text="![x](notes.md)")


@pytest.mark.parametrize(
    "sheets",
    [
        [{"name": "Sales", "rows": ROWS}],
        {"name": "Sales", "rows": ROWS},
        '[{"name": "Sales", "rows": [["Month", "Sales"], ["Jan", 1200], ["Feb", 1350], ["Total", "=SUM(B2:B3)"]]}]',
        [{"name": "Sales", "headers": ["Month", "Sales"], "rows": ROWS[1:]}],
        [{"name": "Sales", "rows": [{"Month": month, "Sales": sales} for month, sales in ROWS[1:]]}],
        [{"name": "Sales", "rows": "Month,Sales\nJan,1200\nFeb,1350\nTotal,=SUM(B2:B3)"}],
        [{"name": "Sales", "rows": ["Month,Sales", "Jan,1200", "Feb,1350", "Total,=SUM(B2:B3)"]}],
        ROWS,
    ],
)
async def test_a_table_is_understood_however_a_model_writes_it(writer: BotAtWork, sheets: Any) -> None:
    made = await writer.call("workshop.write", path="sales.xlsx", sheets=sheets)
    assert list(made["results"].values()) == ["2,550"]


async def test_a_markdown_table_can_become_a_workbook_and_rows_a_document(writer: BotAtWork) -> None:
    text = "# Costs\n\n| What | Amount |\n|---|---|\n| Rent | $900 |\n| Power | $100.50 |"
    await writer.call("workshop.write", path="costs.xls", text=text)
    sheet = load_workbook(io.BytesIO(await _file(writer, "costs.xlsx")))["Costs"]
    assert [cell.value for cell in sheet["B"]] == ["Amount", 900, 100.5]
    await writer.call("workshop.write", path="costs.docx", sheets=[{"name": "Costs", "rows": ROWS}])
    doc = Document(io.BytesIO(await _file(writer, "costs.docx")))
    assert doc.tables[0].cell(1, 0).text == "Jan"
    assert doc.tables[0].cell(3, 1).text == "2,550"  # a document can't work a formula out


@pytest.mark.parametrize(
    ("args", "says"),
    [
        ({"path": "report.html", "text": "x"}, r"has to end in \.docx"),
        ({"path": "report.docx"}, "nothing to put in"),
        ({"path": "report.xlsx", "text": "Just words."}, "made from `sheets`"),
        ({"path": "../up.docx", "text": "x"}, "path"),
    ],
)
async def test_a_call_that_cant_work_says_what_to_change(writer: BotAtWork, args: dict[str, Any], says: str) -> None:
    with pytest.raises(NotDone, match=rf"(?i){says}") as refused:
        await writer.call("workshop.write", **args)
    assert refused.value.retry is not None


async def test_text_is_never_saved_under_an_office_name(writer: BotAtWork) -> None:
    with pytest.raises(ToolFailed, match=r"no program could open that as plan\.docx.*workshop\.write"):
        await writer.call("files.save", path="plan.docx", text="# Plan")
    assert (await writer.call("files.list"))["files"] == []


async def test_undo_puts_the_earlier_file_back_and_takes_a_new_one_away(writer: BotAtWork) -> None:
    first = await writer.call("workshop.write", call_id="one", path="plan.docx", text="# First")
    second = await writer.call("workshop.write", call_id="two", path="plan.docx", text="# Second")
    tool = writer.app.state.runs.registry.get("workshop.write")
    assert tool.spec.changed(second) == [("own", "plan.docx")]
    args = WriteArgs(path="plan.docx", text="x")

    undone = await tool.spec.undo(args, second, writer.as_call("undo-two"))
    assert undone.undone and Document(io.BytesIO(await _file(writer, "plan.docx"))).paragraphs[0].text == "First"
    undone = await tool.spec.undo(args, first, writer.as_call("undo-one"))
    assert undone.undone and (await writer.call("files.list"))["files"] == []


async def test_the_same_call_again_after_a_crash_finds_its_own_file(writer: BotAtWork) -> None:
    args: dict[str, Any] = {"path": "plan.docx", "text": "# Plan"}
    first = await writer.call("workshop.write", call_id="one", **args)
    again = await writer.call("workshop.write", call_id="one", **args)
    assert (again["sha256"], again["before"]) == (first["sha256"], "nothing")


def _cards(message: dict[str, Any]) -> list[tuple[str, str]]:
    return [(part["path"], part["contentType"]) for part in message["parts"] if part["type"] == "file"]


async def _reply(office: Office) -> dict[str, Any]:
    messages = (await office.client.get(f"{office.chat}/messages")).json()
    return next(message for message in reversed(messages) if message["author"]["type"] == "bot")


async def test_what_a_bot_made_stands_with_its_reply_until_its_undone(office: Office) -> None:
    form = {"botId": office.bot_id, "path": "list.md"}
    await office.client.post(f"{office.org}/files", data=form, files={"file": ("list.md", b"- milk")})
    office.worker.script = [
        ("files__save", {"path": "list.md", "text": "- milk\n- bread"}),  # its own list, there before: no card
        ("files__save", {"path": "notes.md", "text": "New."}),
        ("workshop__write", {"path": "sales.xlsx", "sheets": [{"name": "Sales", "rows": ROWS}]}),
        "Here's the workbook.",
    ]
    await office.run("Make me a sheet")
    reply = await _reply(office)
    assert _cards(reply) == [("notes.md", "text/markdown"), ("sales.xlsx", XLSX)]
    kinds = [part["type"] for part in reply["parts"]]
    assert kinds.index("text") < kinds.index("file") < kinds.index("receipt")

    (row,) = [row for row in reply["parts"][-1]["rows"] if "sales.xlsx" in str(row)]
    assert row["undo"]["removes"] == ["sales.xlsx"]
    assert (await office.client.post(f"{office.org}/actions/undo", json=row["undo"])).status_code == 200
    assert _cards(await _reply(office)) == [("notes.md", "text/markdown")]

    listed = (await office.client.get(f"{office.org}/files", params={"botId": office.bot_id})).json()
    (notes,) = [file for file in listed if file["path"] == "notes.md"]
    assert (await office.client.delete(f"{office.org}/files/{notes['id']}")).status_code == 204
    assert _cards(await _reply(office)) == []  # deleted in Files: its card would open nothing

    # The bot isn't shown its own card as text: it would write such a line itself next time.
    await office.run("Thanks")
    assert "attached file" not in "\n".join(str(message.content) for message in office.worker.prompts[-1])


async def test_switched_off_it_isnt_offered(office: Office) -> None:
    await office.run("Hi")
    assert "workshop__write" in office.worker.offered[-1]
    off = {"plugins": [{"pluginId": "workshop", "enabled": False, "connectionId": None}]}
    assert (await office.client.put(f"{office.org}/bots/{office.bot_id}/tools", json=off)).status_code == 200
    await office.run("Hi again")
    assert "workshop__write" not in office.worker.offered[-1] and uuid.UUID(office.bot_id)


async def test_slides_and_a_pdf_are_made_the_same_way(writer: BotAtWork) -> None:
    await writer.call("workshop.write", path="costs.xlsx", sheets=[{"name": "Costs", "rows": ROWS}])
    deck = await writer.call(
        "workshop.write",
        path="pitch.ppt",
        slides=[
            {"title": "The pitch", "bullets": ["For the board"]},
            {"title": "Sales", "points": [{"text": "Up", "bullets": ["in January"]}], "table": ROWS, "chart": "column"},
            "Next\n- Hire two people",
        ],
    )
    assert deck["path"] == "pitch.pptx" and not deck.get("note")
    first, second, third = Presentation(io.BytesIO(await _file(writer, "pitch.pptx"))).slides
    assert first.shapes.title.text == "The pitch" and third.placeholders[1].text == "Hire two people"
    assert [para.level for para in second.placeholders[1].text_frame.paragraphs] == [0, 1]
    assert any(shape.has_chart for shape in second.shapes)

    paper = await writer.call("workshop.write", path="offer.pdf", text="# Offer\n\n**$1,200** for the year.")
    assert paper["type"] == "application/pdf" and (await writer.call("files.read", path="offer.pdf"))["text"].strip()
    with pytest.raises(NotDone, match=r"Arabic letters can't be drawn in a PDF"):
        await writer.call("workshop.write", path="offer.pdf", text="# پیشکش")
