"""The "Make files" plugin (ADR 0053): a bot makes real files, with no setup of its own.

`workshop.write` turns what the bot wrote into a Word document or an Excel workbook on BotDesk's own server: no
code, no other company, the same on every model. The file goes into the bot's folder as `files.save` would put it
there: versions kept, read back, with Undo; and it's shown in the chat with the bot's reply.

What it takes is forgiving on purpose (rows as CSV, as objects or as JSON text; a table in `text`): a small model
gets one of those wrong often, and what it meant is clear. What isn't clear is refused with how to put it right.

A core plugin like Files; the handlers call `WorkshopAccess`, provided by the app (`services/workshop_tools.py`).
"""

import csv
import io
import json
from typing import Annotated, Any, Protocol

from botdesk_plugin_sdk import Confirmation, PluginManifest, ToolContext, ToolResult, ToolSpec, UndoResult
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from src.office.charts import ChartKind
from src.plugins.files import MAX_SAVE_CHARS, changed

WORKSHOP_PLUGIN_ID = "workshop"
WORKSHOP_WRITE = "workshop.write"
WRITE_TIMEOUT_SECONDS = 90.0  # a big workbook, on a busy server

Value = str | int | float | bool | None


class WorkshopAccess(Protocol):
    async def write(self, ctx: ToolContext, args: "WriteArgs") -> ToolResult: ...
    async def confirm(self, ctx: ToolContext, result: ToolResult) -> Confirmation:
        """Whether what `result` says was made is in storage, and opens."""
        ...

    async def undo(self, ctx: ToolContext, result: ToolResult) -> UndoResult: ...


def _from_text(value: Any) -> Any:
    """Models write a list as JSON text now and then."""
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            return json.loads(value)
        except ValueError:
            return value
    return value


def _rows(value: Any) -> Any:
    """Rows as lists of cells, from the other ways a model writes a table."""
    value = _from_text(value)
    if isinstance(value, str):
        return [_cells(line) for line in csv.reader(io.StringIO(value.strip()))]
    if not isinstance(value, list):
        return value
    if value and all(isinstance(row, dict) for row in value):
        headings = list(dict.fromkeys(str(key) for row in value for key in row))
        return [headings, *([_cell(row.get(heading)) for heading in headings] for row in value)]
    return [
        _cells(next(csv.reader([row]), []))
        if isinstance(row, str)
        else [_cell(cell) for cell in row]
        if isinstance(row, list)
        else row
        for row in value
    ]


def _cells(line: list[str]) -> list[str]:
    return [cell.strip() for cell in line]


def _cell(value: Any) -> Any:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else value


def _list(value: Any) -> Any:
    value = _from_text(value)
    if value is None or value == "":
        return []
    return value if isinstance(value, list) else [value]


Rows = Annotated[list[list[Value]], BeforeValidator(_rows)]


class SheetArgs(BaseModel):
    name: str = Field(default="", max_length=100, description="The name on the sheet's tab: Sales.")
    rows: Rows = Field(
        description=(
            'The rows, the headings first: [["Month", "Sales"], ["Jan", 1200], ["Feb", 1350], '
            '["Total", "=SUM(B2:B3)"]]. A cell is text, a number, true or false, a date like 2026-12-25, an amount '
            'like "$1,200.50", a share like "12%", or a formula starting with =. Write totals as formulas.'
        ),
    )
    chart: ChartKind = Field(
        default="none",
        description="A chart of these rows next to them: column, bar, line (over time) or pie (parts of one whole).",
    )
    chart_columns: Annotated[list[str], BeforeValidator(_list)] = Field(
        default_factory=list, max_length=6, description="Headings of the columns to draw. Empty: BotDesk chooses."
    )

    @model_validator(mode="before")
    @classmethod
    def _as_meant(cls, value: Any) -> Any:
        """Headings given next to the rows, instead of as the first one."""
        if isinstance(value, list):
            return {"rows": value}
        if not isinstance(value, dict):
            return value
        given = next((value[name] for name in ("headings", "headers", "columns") if value.get(name)), None)
        rows = _rows(value.get("rows", value.get("data")))
        if isinstance(rows, list) and isinstance(given, list) and all(isinstance(each, str) for each in given):
            rows = rows if rows[:1] == [given] else [given, *rows]
        return {**value, "rows": rows, "chart": value.get("chart") or "none"}


def _sheets(value: Any) -> Any:
    """One sheet instead of a list, or just its rows."""
    value = _list(value)
    is_rows = isinstance(value, list) and value and all(isinstance(each, list) for each in value)
    return [{"rows": value}] if is_rows and not isinstance(value[0][0] if value[0] else None, list) else value


class WriteArgs(BaseModel):
    path: str = Field(
        min_length=1,
        max_length=300,
        description=(
            "The file's name in your folder, with folders if you like. Its ending decides what's made: "
            "reports/march.docx or budget.xlsx."
        ),
    )
    text: str = Field(
        default="",
        max_length=MAX_SAVE_CHARS,
        description=(
            "For a document: all of it in Markdown, starting with a # title. Headings, lists, tables, **bold**, "
            "*italic*, links, quotes; a picture from your Files on a line of its own: ![What it shows](chart.png)."
        ),
    )
    sheets: Annotated[list[SheetArgs], BeforeValidator(_sheets)] = Field(
        default_factory=list, max_length=20, description="For a workbook (.xlsx): its sheets, in order."
    )
    shared: bool = Field(
        default=False,
        description="True for the shared folder every bot in the organization can read; false (default) for your own.",
    )


class _Unavailable:
    async def _refuse(self, *_: Any, **__: Any) -> Any:
        raise RuntimeError("Files can't be made here.")

    write = confirm = undo = _refuse


def manifest(access: WorkshopAccess | None = None) -> PluginManifest:
    workshop: WorkshopAccess = access or _Unavailable()

    async def write(args: WriteArgs, ctx: ToolContext) -> ToolResult:
        return await workshop.write(ctx, args)

    async def confirm(_args: BaseModel, result: ToolResult, ctx: ToolContext) -> Confirmation:
        return await workshop.confirm(ctx, result)

    async def undo(_args: BaseModel, result: ToolResult, ctx: ToolContext) -> UndoResult:
        return await workshop.undo(ctx, result)

    return PluginManifest(
        id=WORKSHOP_PLUGIN_ID,
        name="Make files",
        version="1.0.0",
        description="Make Word documents and Excel workbooks, ready to open and send on.",
        tools=(
            ToolSpec(
                name="write",
                title="Make a file",
                description=(
                    "Make a real file people can open, change and send on: a Word document (.docx) from Markdown, or "
                    "an Excel workbook (.xlsx) from rows, with formulas and charts. When someone asks for a document, "
                    "a report, a letter, a table or a spreadsheet, deliver this file, not text for them to copy. It "
                    "comes out neatly laid out, is kept in your folder and stands with your reply in the chat, so "
                    "don't repeat what's in it: say what it is and what matters in it. Making the same path again "
                    "replaces the file."
                ),
                args_model=WriteArgs,
                risk="write-internal",
                handler=write,
                idempotent=True,
                summarize=lambda args: f"Make {args.path}",
                confirm=confirm,
                undo=undo,
                changed=changed,
                done=lambda args: f"{args.path} made",
            ),
        ),
        auth=None,
    )
