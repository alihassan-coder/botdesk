"""The "Make files" plugin (ADR 0053): a bot makes real files, with no setup of its own.

`workshop.write` turns what the bot wrote into a Word document, a PDF, an Excel workbook or PowerPoint slides on
BotDesk's own server: no code, no other company, the same on every model. The file goes into the bot's folder as
`files.save` would put it there: versions kept, read back, with Undo; and it's shown in the chat with the bot's reply.

`workshop.run` works something out with code, in the sandbox of the AI company whose key the organization added
(`services/code_work.py`): for what takes more than laying out words. It's only offered when there's such a key.

What they take is forgiving on purpose (rows as CSV, as objects or as JSON text; a table in `text`): a small model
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
WORKSHOP_RUN = "workshop.run"
WRITE_TIMEOUT_SECONDS = 90.0  # a big workbook, on a busy server
RUN_TIMEOUT_SECONDS = 600.0  # another model works, runs code and looks at what came of it: minutes, not seconds

Value = str | int | float | bool | None


class WorkshopAccess(Protocol):
    async def write(self, ctx: ToolContext, args: "WriteArgs") -> ToolResult: ...
    async def run(self, ctx: ToolContext, args: "RunArgs") -> ToolResult: ...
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


def _points(value: Any) -> Any:
    """Points as lines of text, a step in with two spaces, from lists in lists or one text."""
    value = _from_text(value)
    if isinstance(value, str):
        return [line for line in value.split("\n") if line.strip()]
    if not isinstance(value, list):
        return [] if value is None else value
    found: list[str] = []
    for each in value:
        if isinstance(each, list):
            found += [f"  {line}" for line in _points(each)]
        elif isinstance(each, dict):  # {"text": …, "bullets": […]}
            texts = [text for text in each.values() if isinstance(text, str)]
            found += texts[:1]
            found += [f"  {line}" for more in each.values() if isinstance(more, list) for line in _points(more)]
        else:
            found.append(str(each))
    return found


class SlideArgs(BaseModel):
    title: str = Field(default="", max_length=300, description="What the slide says, in one line.")
    bullets: Annotated[list[str], BeforeValidator(_points)] = Field(
        default_factory=list,
        max_length=60,
        description='A few short points: ["Sales grew **12%**", "  most of it online"]. Two spaces first: a step in.',
    )
    rows: Rows = Field(
        default_factory=list, description="A table, or the numbers for a chart: rows as in `sheets`, headings first."
    )
    chart: ChartKind = Field(
        default="none", description="Draw the rows as a chart instead of a table: column, bar, line or pie."
    )
    chart_columns: Annotated[list[str], BeforeValidator(_list)] = Field(
        default_factory=list, max_length=6, description="Headings of the columns to draw. Empty: BotDesk chooses."
    )
    picture: str = Field(default="", max_length=300, description="A picture from your Files to show: chart.png.")
    notes: str = Field(default="", max_length=8_000, description="What to say with it: only the speaker sees this.")

    @model_validator(mode="before")
    @classmethod
    def _as_meant(cls, value: Any) -> Any:
        if isinstance(value, str):
            title, _, below = value.partition("\n")
            return {"title": title, "bullets": below}
        if not isinstance(value, dict):
            return value
        points: Any = next(
            (value[name] for name in ("bullets", "points", "content", "text", "body") if value.get(name)), []
        )
        table = value.get("rows") or value.get("table") or []
        if isinstance(table, dict):
            table = [table.get("headers") or table.get("headings") or [], *(table.get("rows") or [])]
        return {
            **{name: each for name, each in value.items() if each is not None},
            "bullets": points,
            "rows": table,
            "chart": value.get("chart") or "none",
        }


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
            "reports/march.docx, invoice.pdf, budget.xlsx or pitch.pptx."
        ),
    )
    text: str = Field(
        default="",
        max_length=MAX_SAVE_CHARS,
        description=(
            "For a document or a PDF: all of it in Markdown, starting with a # title. Headings, lists, tables, "
            "**bold**, *italic*, links, quotes; a picture from your Files on a line of its own: "
            "![What it shows](chart.png)."
        ),
    )
    sheets: Annotated[list[SheetArgs], BeforeValidator(_sheets)] = Field(
        default_factory=list, max_length=20, description="For a workbook (.xlsx): its sheets, in order."
    )
    slides: Annotated[list[SlideArgs], BeforeValidator(_list)] = Field(
        default_factory=list,
        max_length=60,
        description=(
            "For slides (.pptx), in order. The first is the cover: a title and one line under it. After that one "
            "message a slide: the title says it, a few points or a chart show it."
        ),
    )
    shared: bool = Field(
        default=False,
        description="True for the shared folder every bot in the organization can read; false (default) for your own.",
    )


class RunArgs(BaseModel):
    task: str = Field(
        min_length=1,
        max_length=12_000,
        description=(
            "What to do, complete in itself: whoever does it sees only this and the files, not the chat. Say what's "
            "in the files, what you want to know or have made, and how it should look."
        ),
    )
    files: Annotated[list[str], BeforeValidator(_list)] = Field(
        default_factory=list, max_length=10, description="Files from your Files to work on: sales/march.xlsx."
    )
    make: Annotated[list[str], BeforeValidator(_list)] = Field(
        default_factory=list,
        max_length=10,
        description="Names of the files you want back, with their endings: march.xlsx, chart.png. Empty: an answer.",
    )
    shared: bool = Field(default=False, description="True: keep what it makes in the shared folder.")


class _Unavailable:
    async def _refuse(self, *_: Any, **__: Any) -> Any:
        raise RuntimeError("Files can't be made here.")

    write = run = confirm = undo = _refuse


def manifest(access: WorkshopAccess | None = None) -> PluginManifest:
    workshop: WorkshopAccess = access or _Unavailable()

    async def write(args: WriteArgs, ctx: ToolContext) -> ToolResult:
        return await workshop.write(ctx, args)

    async def run(args: RunArgs, ctx: ToolContext) -> ToolResult:
        return await workshop.run(ctx, args)

    async def confirm(_args: BaseModel, result: ToolResult, ctx: ToolContext) -> Confirmation:
        return await workshop.confirm(ctx, result)

    async def undo(_args: BaseModel, result: ToolResult, ctx: ToolContext) -> UndoResult:
        return await workshop.undo(ctx, result)

    return PluginManifest(
        id=WORKSHOP_PLUGIN_ID,
        name="Make files",
        version="1.0.0",
        description="Make Word documents, PDFs, Excel workbooks and PowerPoint slides, ready to open and send on.",
        tools=(
            ToolSpec(
                name="write",
                title="Make a file",
                description=(
                    "Make a real file people can open, change and send on: a Word document (.docx) or a PDF (.pdf) "
                    "from Markdown, an Excel workbook (.xlsx) from rows, with formulas and charts, or PowerPoint "
                    "slides (.pptx). When someone asks for a document, a report, a letter, an invoice, a "
                    "spreadsheet or a presentation, deliver this file, not text for them to copy. It "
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
            ToolSpec(
                name="run",
                title="Work it out with code",
                description=(
                    "Have something worked out by running code, in a sandbox at the AI company of this bot: sums and "
                    "statistics over big files, charts as pictures, changing, combining or converting files, or a "
                    "file that needs more than workshop.write can. It takes a few minutes and costs more, so make "
                    "plain documents, tables and slides with workshop.write. It has no internet, and the files you "
                    "give go to that company. Files it makes are kept in your folder and stand with your reply."
                ),
                args_model=RunArgs,
                risk="write-internal",
                handler=run,
                untrusted_output=True,
                summarize=lambda args: f"Work out with code: {args.task[:120]}",
                confirm=confirm,
                undo=undo,
                changed=changed,
                done=lambda args: f"{', '.join(args.make)} made with code" if args.make else "Worked out with code",
            ),
        ),
        auth=None,
    )
