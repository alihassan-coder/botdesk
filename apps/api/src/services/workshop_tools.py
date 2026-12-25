"""The "Make files" plugin's `WorkshopAccess` (ADR 0053): what the bot wrote, made into a file in its folder.

The making is `src/office`'s (pure, in a thread); the keeping is `FileTools`', the same way as what `files.save`
saves. What was made is read back and opened before people are told it's there."""

import asyncio
from collections.abc import Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from urllib.parse import unquote

from botdesk_plugin_sdk import Confirmation, ToolContext, ToolResult, UndoResult

from src.core.errors import AppError
from src.office import KINDS, PDF, PPTX, XLSX, CantMake, docx, markdown, pdf, pictures, pptx, xlsx
from src.office.figures import figures_of
from src.office.markdown import Block, Code, Heading, Item, Paragraph, Picture, Quote, Rule, Table, Words, plain
from src.office.pictures import Ready
from src.plugins.files import written
from src.plugins.workshop import RunArgs, SheetArgs, SlideArgs, WriteArgs
from src.services import document_text, file_service
from src.services.code_work import CodeWork
from src.services.file_history import sha256_of
from src.services.file_tools import FileTools, ToolFailed

MOST_PICTURES = 30
_MOST_NOTES = 5
_OLD_ENDINGS = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}


class WorkshopTools:
    def __init__(self, files: FileTools, code: CodeWork) -> None:
        self._files = files
        self._code = code

    async def run(self, ctx: ToolContext, args: RunArgs, company: str = "") -> ToolResult:
        return await self._code.run(ctx, args, company)

    async def write(self, ctx: ToolContext, args: WriteArgs) -> ToolResult:
        path, kind = _what_to_make(args)
        _refuse_what_has_no_place(args, kind)
        if kind == XLSX:
            made = await asyncio.to_thread(lambda: xlsx.make(_sheets(args)))
            data, notes = made.data, made.notes
            more: ToolResult = {"results": made.answers} if made.answers else {}
        elif kind == PPTX:
            data, notes = await self._slides(ctx, args, title=PurePosixPath(path).stem)
            more = {}
        else:
            data, notes = await self._document(ctx, args, kind, title=PurePosixPath(path).stem)
            more = {}
        saved = await self._files.save_made(ctx, path=path, data=data, kind=kind, shared=args.shared)
        if len(notes) > _MOST_NOTES:
            notes = [*notes[:_MOST_NOTES], f"And {len(notes) - _MOST_NOTES} more like these."]
        return {**saved, **more, **({"note": " ".join(notes)} if notes else {})}

    async def _document(self, ctx: ToolContext, args: WriteArgs, kind: str, *, title: str) -> tuple[bytes, list[str]]:
        blocks = await asyncio.to_thread(_blocks, args)
        if not blocks:
            raise CantMake("There's nothing to put in the document. Give all of it as Markdown in `text`.", "text")
        sources = [block.source for block in blocks if isinstance(block, Picture)]
        ready, notes = await self._pictures(ctx, sources, "text", shared=args.shared)
        if any(sheet.chart != "none" for sheet in args.sheets):
            notes.append("The chart isn't in it: charts are drawn in .xlsx and .pptx files.")
        title = next((plain(block.words) for block in blocks if isinstance(block, Heading)), title)
        if kind == PDF:
            data, more = await asyncio.to_thread(pdf.make, blocks, ready, title=title)
            return data, [*notes, *more]
        return await asyncio.to_thread(docx.make, blocks, ready, title=title), notes

    async def _slides(self, ctx: ToolContext, args: WriteArgs, *, title: str) -> tuple[bytes, list[str]]:
        slides = await asyncio.to_thread(_all_slides, args)
        ready, notes = await self._pictures(
            ctx, [each.picture for each in slides if each.picture], "slides", shared=args.shared
        )
        title = next((plain(each.title) for each in slides if each.title), title)
        data, more = await asyncio.to_thread(pptx.make, slides, ready, title=title)
        return data, [*notes, *more]

    async def _pictures(
        self, ctx: ToolContext, sources: Sequence[str], argument: str, *, shared: bool
    ) -> tuple[dict[str, Ready], list[str]]:
        """The pictures it names, from the bot's folder or the shared one."""
        sources = list(dict.fromkeys(sources))
        if len(sources) > MOST_PICTURES:
            raise CantMake(f"That's {len(sources)} pictures, and one file takes {MOST_PICTURES}.", argument)
        ready, notes = {}, []
        for source in sources:
            if "://" in source or source.startswith("data:"):
                notes.append(f"The picture {source[:80]} isn't in it: only pictures from your Files can be.")
                continue
            data = await self._picture(ctx, unquote(source).removeprefix("./").lstrip("/"), argument, shared=shared)
            try:
                ready[source] = await asyncio.to_thread(pictures.ready, data)
            except (OSError, ValueError, SyntaxError):
                raise CantMake(f"{source} can't go in: it isn't a PNG, JPG, WebP or GIF picture.", argument) from None
        return ready, notes

    async def _picture(self, ctx: ToolContext, path: str, argument: str, *, shared: bool) -> bytes:
        for place in (shared, not shared):
            try:
                if (data := await self._files.stored(ctx, path=path, shared=place)) is not None:
                    return data
            except ToolFailed:
                raise
            except Exception:  # not a path at all
                break
        raise CantMake(
            f"There's no picture called {path} in your Files. List them to see what's there, or leave it out.", argument
        )

    async def confirm(self, ctx: ToolContext, result: ToolResult) -> Confirmation:
        files = written(result)
        holds = []
        for each in files:
            found = await self._found(ctx, each)
            if not found.confirmed:
                name = f"{each['path']}: " if len(files) > 1 else ""
                return replace(found, detail=f"{name}{found.detail}")
            holds.append(found.detail)
        if len(files) > 1:
            return Confirmation(True, f"BotDesk read all {len(files)} files back, and they open.")
        return Confirmation(True, holds[0] if holds else "It gave its answer; there were no files to keep.")

    async def _found(self, ctx: ToolContext, file: ToolResult) -> Confirmation:
        stored = await self._files.stored(ctx, path=str(file["path"]), shared=bool(file.get("shared")))
        if stored is None:
            return Confirmation(False, "There's no such file.")
        if sha256_of(stored) != file["sha256"]:
            return Confirmation(False, "The file is there, but it doesn't hold what was made.")
        if not document_text.opens_here(str(file["type"])):
            return Confirmation(True, "BotDesk read it back, and it's what was made.")
        holds = await document_text.contents_of(stored, str(file["type"]))
        if holds is None:
            return Confirmation(False, "The file is there, but it doesn't open.")
        return Confirmation(True, f"BotDesk read it back and it opens: {holds}.")

    async def undo(self, ctx: ToolContext, result: ToolResult) -> UndoResult:
        """Of every file the call wrote. One that can't go back doesn't keep the others from it."""
        files = written(result)
        several = isinstance(result.get("files"), list)
        done = []
        for each in files:
            path, shared = str(each["path"]), bool(each.get("shared"))
            part = path if several else ""  # as `save_made` was told
            back = await self._files.undo(ctx, path=path, shared=shared, result=each, part=part)
            done.append((path, back))
        if len(done) == 1:
            return done[0][1]
        stays = [f"{path}: {back.detail}" for path, back in done if not back.undone]
        if stays:
            return UndoResult(False, " ".join(stays))
        return UndoResult(True, f"All {len(done)} files are back the way they were." if done else "It made no files.")


def _what_to_make(args: WriteArgs) -> tuple[str, str]:
    """The file's path, and its type by its ending."""
    path = args.path.strip()
    ending = PurePosixPath(path).suffix.lower()
    if ending in _OLD_ENDINGS:
        path, ending = path[: -len(ending)] + _OLD_ENDINGS[ending], _OLD_ENDINGS[ending]
    elif not ending:
        ending = ".pptx" if args.slides else ".xlsx" if args.sheets and not args.text else ".docx"
        path += ending
    try:
        path = file_service.clean_path(path)
    except AppError as error:
        raise CantMake(error.message, "path") from None
    if (kind := KINDS.get(ending)) is None:
        raise CantMake(
            f"A {ending} file can't be made here: the path has to end in .docx, .pdf, .xlsx or .pptx. Plain text "
            "files (.md, .csv, .txt) are saved with files.save.",
            "path",
        )
    return path, kind


def _refuse_what_has_no_place(args: WriteArgs, kind: str) -> None:
    """Rather than a file without it."""
    if args.slides and kind != PPTX:
        where = "`sheets`" if kind == XLSX else "`text`, as Markdown"
        raise CantMake(f"`slides` only go in a .pptx file. For this one, give everything in {where}.", "slides", "path")
    if args.text.strip() and args.sheets and kind == XLSX:
        raise CantMake(
            "A workbook takes only `sheets`: put what's in `text` in cells of a sheet, or make a .docx with both.",
            "text",
        )
    if args.text.strip() and args.slides:
        raise CantMake("Give the slides in `slides` or in `text`, not both.", "text", "slides")


def _blocks(args: WriteArgs) -> list[Block]:
    blocks = markdown.blocks_of(args.text)
    for sheet in args.sheets:  # a table is a table
        if sheet.name:
            blocks.append(Heading(2, (Words(sheet.name),)))
        blocks.append(_as_seen(sheet))
    return blocks


def _all_slides(args: WriteArgs) -> list[pptx.Slide]:
    slides = [_slide(each) for each in args.slides] or pptx.slides_of(markdown.blocks_of(args.text))
    tables = [pptx.Slide((Words(each.name),), (), each.rows, each.chart, each.chart_columns) for each in args.sheets]
    return [*slides, *tables]


def _as_seen(sheet: SheetArgs) -> Table:
    """The rows as a workbook would show them: a document can't work a formula out."""
    where = f"“{sheet.name}”" if sheet.name else "the table"
    figures = figures_of(sheet.rows, where, max_rows=2_000, max_columns=20, argument="sheets")
    body = ([figures.seen(line, at).text for at in range(figures.width)] for line in range(len(figures.body)))
    return Table(tuple(tuple((Words(text),) if text else () for text in row) for row in (figures.titles, *body)), ())


def _slide(given: SlideArgs) -> pptx.Slide:
    return pptx.Slide(
        markdown.line_of(given.title),
        [pptx.point_of(point) for point in given.bullets],
        given.rows,
        given.chart,
        given.chart_columns,
        given.picture,
        given.notes,
    )


def _sheets(args: WriteArgs) -> list[xlsx.Sheet]:
    sheets = args.sheets or _tables_in(args.text)
    if not sheets:
        raise CantMake(
            'A workbook is made from `sheets`, like [{"name": "Sales", "rows": [["Month", "Sales"], ["Jan", 1200]]}].',
            "sheets",
        )
    return [xlsx.Sheet(each.name, each.rows, each.chart, each.chart_columns) for each in sheets]


def _tables_in(text: str) -> list[SheetArgs]:
    """A workbook asked for with a Markdown table, or with CSV."""
    blocks = markdown.blocks_of(text)
    if not any(isinstance(block, Table) for block in blocks):
        is_csv = "," in text.partition("\n")[0] and "\n" in text.strip()
        return [SheetArgs.model_validate({"rows": text})] if is_csv else []
    found: list[SheetArgs] = []
    heading = ""
    for block in blocks:
        if isinstance(block, Table):
            found.append(SheetArgs(name=heading[:100], rows=[[plain(cell) for cell in row] for row in block.rows]))
            heading = ""
        elif isinstance(block, Heading) and not heading:
            heading = plain(block.words)
        elif not isinstance(block, Rule):
            raise _not_in_a_table(heading or _start_of(block))
    if heading:
        raise _not_in_a_table(heading)
    return found


def _start_of(block: Block) -> str:
    match block:
        case Code(text):
            return text
        case Picture(source, caption):
            return caption or source
        case Heading() | Paragraph() | Item() | Quote():
            return plain(block.words)
    return ""


def _not_in_a_table(words: str) -> CantMake:
    return CantMake(
        f"A workbook made from `text` holds only its tables, and “{words[:60]}” isn't in one. Give `sheets` instead, "
        "with every word that should be in it as a cell, or make a .docx.",
        "sheets",
        "path",
    )
