"""The "Make files" plugin (ADR 0053): a bot makes real files, with no setup of its own.

`workshop.write` turns what the bot wrote into a Word document, a PDF, an Excel workbook or PowerPoint slides on
BotDesk's own server: no code, no other company, the same on every model. The file goes into the bot's folder as
`files.save` would put it there: versions kept, read back, with Undo; and it's shown in the chat with the bot's reply.

`workshop.run` works something out with code, in the sandbox of the bot's own AI company (`services/code_work.py`): for
what takes more than laying out words. When that company has none and the organization has a key of another that does,
the bot gets `workshop.run_at_openai` (or `_anthropic`) instead: the same, but the files go to a company the bot
doesn't work with, so it counts as sending something out. A tool's risk is fixed, so that takes a tool of its own;
`code_work.offered` says which of them a run gets.

What they take is forgiving on purpose (rows as CSV, as objects or as JSON text; a table in `text`): a small model
gets one of those wrong often, and what it meant is clear. What isn't clear, or has no place in the file, is refused
with how to put it right: nothing a bot gives is left out without a word.

A core plugin like Files; the handlers call `WorkshopAccess`, provided by the app (`services/workshop_tools.py`).
"""

import csv
import io
import json
from collections.abc import Iterable, Sequence
from typing import Annotated, Any, Protocol

from botdesk_plugin_sdk import Confirmation, PluginManifest, ToolContext, ToolResult, ToolSpec, UndoResult
from pydantic import BaseModel, BeforeValidator, Field, model_validator

from src.office import writable
from src.office.charts import ChartKind
from src.plugins.files import MAX_SAVE_CHARS, changed

WORKSHOP_PLUGIN_ID = "workshop"
WORKSHOP_WRITE = "workshop.write"
WORKSHOP_RUN = "workshop.run"
COMPANIES = {"anthropic": "Anthropic", "openai": "OpenAI"}  # that run code in a sandbox (`model_providers/sandboxes`)
WRITE_TIMEOUT_SECONDS = 90.0  # a big workbook, on a busy server
RUN_TIMEOUT_SECONDS = 600.0  # another model works, runs code and looks at what came of it: minutes, not seconds

Value = str | int | float | bool | None


def run_at(company: str) -> str:
    """The tool that runs code at a company that isn't the bot's own."""
    return f"{WORKSHOP_RUN}_at_{company}"


WORKSHOP_RUNS = (WORKSHOP_RUN, *(run_at(company) for company in COMPANIES))


class WorkshopAccess(Protocol):
    async def write(self, ctx: ToolContext, args: "WriteArgs") -> ToolResult: ...
    async def run(self, ctx: ToolContext, args: "RunArgs", company: str = "") -> ToolResult: ...
    async def confirm(self, ctx: ToolContext, result: ToolResult) -> Confirmation:
        """Whether what `result` says was made is in storage, and opens."""
        ...

    async def undo(self, ctx: ToolContext, result: ToolResult) -> UndoResult: ...


def _from_text(value: Any) -> Any:
    """Models write a list as JSON text now and then."""
    if isinstance(value, str) and value.strip()[:1] in ("[", "{"):
        try:
            return _writable(json.loads(value))
        except (ValueError, RecursionError):
            return value
    return value


def _writable(value: Any) -> Any:
    if isinstance(value, str):
        return writable(value)
    if isinstance(value, list):
        return [_writable(each) for each in value]
    if isinstance(value, dict):
        return {str(name): _writable(each) for name, each in value.items()}
    return value


# How something looks isn't lost words: BotDesk's own layout stands in for it.
_LOOKS = frozenset(
    """
    align alignment animation background bg bold center color colour depth fill font format height id indent
    index italic key kind layout level order position size slide_number slide_type style template theme
    transition type underline width
    """.split()  # noqa: SIM905 - easier to read
)


def _said(value: dict[str, Any]) -> dict[str, Any]:
    """What it says, without how it looks."""
    return {
        name: each
        for name, each in value.items()
        if name.lower() not in _LOOKS and not isinstance(each, bool) and each not in (None, "", [], {})
    }


def _refuse_others(value: dict[str, Any], known: Iterable[str], what: str, instead: str) -> None:
    known = set(known)
    if others := [name for name in _said(value) if name not in known]:
        raise ValueError(f"{what} has no `{others[0][:60]}`: {instead}")


def _one_of(value: dict[str, Any], names: Sequence[str], what: str) -> Any:
    """What stands under any of these names, which mean the same."""
    given = [name for name in names if value.get(name) not in (None, "", [], {})]
    if len(given) > 1 and value[given[0]] != value[given[1]]:
        raise ValueError(f"{what} can't have both `{given[0]}` and `{given[1]}`: put it all in `{names[0]}`.")
    return value[given[0]] if given else None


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
        names, tables, headings = ("name", "title"), ("rows", "data"), ("headings", "headers", "columns")
        _refuse_others(
            value,
            (*names, *tables, *headings, "chart", "chart_columns"),
            "a sheet",
            "everything on it stands in `rows`.",
        )
        given = _from_text(_one_of(value, headings, "a sheet"))
        rows = _rows(_one_of(value, tables, "a sheet") or [])
        if given is not None:
            if not isinstance(given, list) or not all(isinstance(each, str) for each in given):
                raise ValueError("the headings are words, and stand in the first of the `rows`.")
            rows = [given, *rows] if isinstance(rows, list) and rows[:1] != [given] else rows
        return {
            "name": _one_of(value, names, "a sheet") or "",
            "rows": rows,
            "chart": value.get("chart") or "none",
            "chart_columns": value.get("chart_columns"),
        }


def _points(value: Any) -> list[str]:
    """Points as lines of text, a step in with two spaces, from lists in lists or one text."""
    value = _from_text(value)
    if isinstance(value, str):
        return [line for line in value.split("\n") if line.strip()]
    if isinstance(value, dict):
        return _point(value)
    if not isinstance(value, list):
        return [] if value is None or isinstance(value, bool) else [str(value)]
    found: list[str] = []
    for each in value:
        if isinstance(each, list):
            found += _step_in(_points(each))
        else:
            found += [each] if isinstance(each, str) else _points(each)
    return found


def _point(given: dict[str, Any]) -> list[str]:
    """`{"title": …, "text": …, "bullets": […]}`: one point, and everything else it says a step in below it."""
    said = _said(given)
    heads = [
        name for name in ("title", "heading", "text", "point", *said) if isinstance(said.get(name), (str, int, float))
    ]
    head = _points(said.pop(heads[0])) if heads else []
    below = [line for each in said.values() for line in _points(each)]
    lines = [*head[:1], *_step_in(head[1:]), *(_step_in(below) if head else below)]
    level = next((given[name] for name in ("level", "indent", "depth") if type(given.get(name)) is int), 0)
    return _step_in(lines, min(max(level, 0), 4))


def _step_in(lines: Iterable[str], steps: int = 1) -> list[str]:
    return ["  " * steps + line for line in lines]


_POINTS = ("bullets", "points", "content", "text", "body")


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
        titles, tables = ("title", "heading", "headline"), ("rows", "table")
        pictures, notes = ("picture", "image"), ("notes", "speaker_notes")
        _refuse_others(
            value,
            (*titles, "subtitle", *_POINTS, *tables, "chart", "chart_columns", *pictures, *notes),
            "a slide",
            "it has a `title`, `bullets`, `rows`, a `chart` of them, a `picture` and `notes`.",
        )
        table = _from_text(_one_of(value, tables, "a slide") or [])
        if isinstance(table, dict):
            table = SheetArgs.model_validate(table).rows
        return {
            "title": _one_of(value, titles, "a slide") or "",
            "bullets": [
                line
                for name in ("subtitle", *(name for name in value if name in _POINTS))
                for line in _points(value.get(name))
            ],
            "rows": table,
            "chart": value.get("chart") or "none",
            "chart_columns": value.get("chart_columns"),
            "picture": _one_of(value, pictures, "a slide") or "",
            "notes": _one_of(value, notes, "a slide") or "",
        }


def _sheets(value: Any) -> Any:
    """One sheet instead of a list, sheets by their names, or just the rows of one."""
    value = _from_text(value)
    by_name = isinstance(value, dict) and value and not {"rows", "data"} & set(value)
    if by_name and all(isinstance(each, list) for each in value.values()):
        return [{"name": name, "rows": rows} for name, rows in value.items()]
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

    @model_validator(mode="before")
    @classmethod
    def _as_meant(cls, value: Any) -> Any:
        if not isinstance(value, dict):
            return value
        value = _writable(value)
        if others := [name for name in _said(value) if name not in cls.model_fields]:
            raise ValueError(
                f"there's no `{others[0][:60]}` here: all of a document goes in `text`, a workbook's in `sheets` and "
                "a presentation's in `slides`."
            )
        return value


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


_USES = (
    "For sums and statistics over big files, charts as pictures, changing, combining or converting files, or a file "
    "that needs more than workshop.write can. It takes a few minutes and costs more, so make plain documents, tables "
    "and slides with workshop.write. It has no internet. Files it makes are kept in your folder and stand with your "
    "reply."
)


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

    def at_another_company(company: str, name: str) -> ToolSpec:
        async def run_there(args: RunArgs, ctx: ToolContext) -> ToolResult:
            return await workshop.run(ctx, args, company)

        def asks(args: RunArgs) -> str:
            sent = ", ".join(args.files) or "this task"
            return f"Send {sent} to {name} and work it out there with code: {args.task[:120]}"

        return ToolSpec(
            name=run_at(company).removeprefix(f"{WORKSHOP_PLUGIN_ID}."),
            title=f"Work it out with code at {name}",
            description=(
                f"Have something worked out by running code in a sandbox at {name}. That isn't the AI company you work "
                f"with, so the task and the files go to another company, and a person may be asked first. {_USES}"
            ),
            args_model=RunArgs,
            risk="external-send",
            handler=run_there,
            untrusted_output=True,
            summarize=asks,
            confirm=confirm,
            undo=undo,
            changed=changed,
            done=lambda args: f"{', '.join(args.make) or 'It'} worked out with code at {name}",
        )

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
                    "Have something worked out by running code, in a sandbox at the AI company you work with, where "
                    f"the files you give go. {_USES}"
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
            *(at_another_company(company, name) for company, name in COMPANIES.items()),
        ),
        auth=None,
    )
