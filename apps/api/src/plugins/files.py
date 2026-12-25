"""The Files plugin (ADR 0017 §4): a bot lists, reads, searches, saves, changes and deletes files in its own folder
(`botdesk/<its handle>/`) or the organization's shared one (`botdesk/_shared/`).

A core plugin like Team: always loaded, its id reserved, not an app people connect. New bots
have it switched on; the bot's Tools tab can switch it off. The handlers only check arguments
and call `FileAccess`, which the app provides (`services/file_tools.py`): a plugin gets no
database or storage of its own (see `ToolContext`).
"""

import hashlib
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Protocol

from botdesk_plugin_sdk import Confirmation, NotDone, PluginManifest, ToolContext, ToolResult, ToolSpec, UndoResult
from pydantic import BaseModel, Field

FILES_PLUGIN_ID = "files"
MAX_SAVE_CHARS = 500_000
# Only a bot that works in a person's own AI tool has these (ADR 0057): the app on that computer reads the file
# there, or writes it there.
FILES_SEND, FILES_FETCH = "files.send", "files.fetch"
ON_A_COMPUTER = frozenset({FILES_SEND, FILES_FETCH})

# What was there before a save, a change or a delete, as its result notes it (`before`): the id of the version
# BotDesk kept of it (ADR 0051), or one of these.
NOTHING, THE_SAME, LOST = "nothing", "the same", "lost"

_PATH = "Where the file is inside the folder, with folders if you like: reports/march.csv."
_SHARED = "True for the shared folder every bot in the organization can read; false (default) for your own."


@dataclass
class Carried:
    """The bytes of a file on its way to or from a computer, next to the call that is about them: what a tool is
    given and answers is recorded, and read by models."""

    data: bytes | None = None


_carried: ContextVar[Carried | None] = ContextVar("a_file_on_its_way", default=None)


@contextmanager
def carrying(data: bytes | None = None) -> Iterator[Carried]:
    """Run `files.send` with these bytes, or `files.fetch` to be left them in `data`."""
    carried = Carried(data)
    token = _carried.set(carried)
    try:
        yield carried
    finally:
        _carried.reset(token)


class FileAccess(Protocol):
    """What the tools do, provided by the app. Each method raises an exception whose message
    is for the bot when it can't (no such file, a bad path, storage refusing)."""

    async def list(self, ctx: ToolContext, *, shared: bool, folder: str) -> ToolResult: ...
    async def read(self, ctx: ToolContext, *, path: str, shared: bool, start: int) -> ToolResult: ...
    async def search(
        self, ctx: ToolContext, *, query: str, pattern: bool, match_case: bool, shared: bool, folder: str
    ) -> ToolResult: ...
    async def save(self, ctx: ToolContext, *, path: str, text: str, shared: bool) -> ToolResult: ...
    async def edit(self, ctx: ToolContext, *, path: str, before: str, after: str, shared: bool) -> ToolResult: ...
    async def delete(self, ctx: ToolContext, *, path: str, shared: bool) -> ToolResult: ...
    async def keep(self, ctx: ToolContext, *, path: str, data: bytes) -> ToolResult: ...
    async def fetch(self, ctx: ToolContext, *, path: str, shared: bool) -> tuple[ToolResult, bytes]: ...
    async def stored(self, ctx: ToolContext, *, path: str, shared: bool) -> bytes | None:
        """The file as storage has it now, or None when there's no such file."""
        ...

    async def undo(self, ctx: ToolContext, *, path: str, shared: bool, result: ToolResult) -> UndoResult:
        """Put back what a save, an edit or a delete that returned `result` replaced (ADR 0051)."""
        ...


class ListArgs(BaseModel):
    shared: bool = Field(default=False, description=_SHARED)
    folder: str = Field(default="", max_length=300, description="Only files in this folder, like reports. Empty: all.")


class ReadArgs(BaseModel):
    path: str = Field(min_length=1, max_length=300, description=_PATH)
    shared: bool = Field(default=False, description=_SHARED)
    start: int = Field(
        default=0,
        ge=0,
        description="For long text files: the character to start from (from next_start).",
    )


class SearchArgs(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="The words to look for, as they'd stand on one line.")
    pattern: bool = Field(
        default=False, description="True when `query` is a regular expression. It's matched line by line."
    )
    match_case: bool = Field(default=False, description="True to tell capital letters from small ones.")
    shared: bool = Field(default=False, description=_SHARED)
    folder: str = Field(default="", max_length=300, description="Only files in this folder, like reports. Empty: all.")


class SaveArgs(BaseModel):
    path: str = Field(min_length=1, max_length=300, description=_PATH)
    text: str = Field(max_length=MAX_SAVE_CHARS, description="The file's whole content, as text.")
    shared: bool = Field(default=False, description=_SHARED)


class EditArgs(BaseModel):
    """`before` and `after` are what an approval card shows, one under the other."""

    path: str = Field(min_length=1, max_length=300, description=_PATH)
    before: str = Field(
        min_length=1,
        max_length=MAX_SAVE_CHARS,
        description=(
            "The part to change, copied exactly from the file with its spaces and line breaks. It must be in the file "
            "only once: include a line around it if needed."
        ),
    )
    after: str = Field(max_length=MAX_SAVE_CHARS, description="What to put in its place. Empty: take that part out.")
    shared: bool = Field(default=False, description=_SHARED)


class DeleteArgs(BaseModel):
    path: str = Field(min_length=1, max_length=300, description=_PATH)
    shared: bool = Field(default=False, description=_SHARED)


class SendArgs(BaseModel):
    path: str = Field(min_length=1, max_length=300, description="What the file is called in the bot's folder.")
    sha256: str = Field(description="Which bytes: the same file sent again after a change is another call.")


class FetchArgs(BaseModel):
    path: str = Field(min_length=1, max_length=300, description=_PATH)
    shared: bool = Field(default=False, description=_SHARED)


def written(result: ToolResult) -> list[ToolResult]:
    """What a call says about each file it wrote: its result, or one for each of `files` when it made several."""
    several = result.get("files")
    return [each for each in several if isinstance(each, dict)] if isinstance(several, list) else [result]


def changed(result: ToolResult) -> list[tuple[str, ...]]:
    """The files a call really changed, less those its result has nothing about that an undo could go by."""
    places: list[tuple[str, ...]] = []
    for each in written(result):
        before, path = each.get("before"), each.get("path") or each.get("deleted")
        if isinstance(before, str) and before not in (THE_SAME, LOST) and path:
            places.append(("shared" if each.get("shared") else "own", str(path)))
    return places


def made(result: ToolResult) -> list[str]:
    """The paths of the files that weren't there before the call: undoing it takes them away."""
    return [str(each["path"]) for each in written(result) if each.get("before") == NOTHING and each.get("path")]


class _Unavailable:
    """Where the app gave no `FileAccess` (a registry built only to read manifests)."""

    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("Files aren't available here.")

    list = read = search = save = edit = delete = keep = _refuse

    async def fetch(self, *_: Any, **__: Any) -> tuple[ToolResult, bytes]:
        raise RuntimeError("Files aren't available here.")

    async def stored(self, *_: Any, **__: Any) -> bytes | None:
        raise RuntimeError("Files aren't available here.")

    async def undo(self, *_: Any, **__: Any) -> UndoResult:
        raise RuntimeError("Files aren't available here.")


def manifest(access: FileAccess | None = None) -> PluginManifest:
    files: FileAccess = access or _Unavailable()

    async def list_files(args: ListArgs, ctx: ToolContext) -> ToolResult:
        return await files.list(ctx, shared=args.shared, folder=args.folder)

    async def read_file(args: ReadArgs, ctx: ToolContext) -> ToolResult:
        return await files.read(ctx, path=args.path, shared=args.shared, start=args.start)

    async def search_files(args: SearchArgs, ctx: ToolContext) -> ToolResult:
        return await files.search(
            ctx,
            query=args.query,
            pattern=args.pattern,
            match_case=args.match_case,
            shared=args.shared,
            folder=args.folder,
        )

    async def edit_file(args: EditArgs, ctx: ToolContext) -> ToolResult:
        return await files.edit(ctx, path=args.path, before=args.before, after=args.after, shared=args.shared)

    async def save_file(args: SaveArgs, ctx: ToolContext) -> ToolResult:
        return await files.save(ctx, path=args.path, text=args.text, shared=args.shared)

    async def delete_file(args: DeleteArgs, ctx: ToolContext) -> ToolResult:
        return await files.delete(ctx, path=args.path, shared=args.shared)

    async def confirm_saved(args: SaveArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        stored = await files.stored(ctx, path=args.path, shared=args.shared)
        if stored is None:
            return Confirmation(False, "There's no such file.")
        if stored != args.text.encode("utf-8"):
            return Confirmation(False, "The file is there, but it doesn't hold what was saved.")
        return Confirmation(True, "BotDesk read it back and it holds what was saved.")

    async def confirm_edited(args: EditArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        stored = await files.stored(ctx, path=args.path, shared=args.shared)
        if stored is None:
            return Confirmation(False, "There's no such file.")
        text, before, after = (
            part.replace("\r\n", "\n") for part in (stored.decode("utf-8", errors="replace"), args.before, args.after)
        )
        if after not in text or (before in text and before not in after):
            return Confirmation(False, "The file is there, but it doesn't hold the change.")
        return Confirmation(True, "BotDesk read it back and the change is there.")

    async def confirm_deleted(args: DeleteArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        if await files.stored(ctx, path=args.path, shared=args.shared) is not None:
            return Confirmation(False, "The file is still there.")
        return Confirmation(True, "The file isn't there any more.")

    async def send_file(args: SendArgs, ctx: ToolContext) -> ToolResult:
        carried = _carried.get()
        if carried is None or carried.data is None:
            raise NotDone("The BotDesk app on the computer sends the file.")
        return await files.keep(ctx, path=args.path, data=carried.data)

    async def fetch_file(args: FetchArgs, ctx: ToolContext) -> ToolResult:
        carried = _carried.get()
        if carried is None:
            raise NotDone("The BotDesk app on the computer gets the file.")
        entry, carried.data = await files.fetch(ctx, path=args.path, shared=args.shared)
        return entry

    async def confirm_sent(args: SendArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        stored = await files.stored(ctx, path=args.path, shared=False)
        if stored is None:
            return Confirmation(False, "There's no such file.")
        if hashlib.sha256(stored).hexdigest() != args.sha256:
            return Confirmation(False, "The file is there, but it doesn't hold what was sent.")
        return Confirmation(True, "BotDesk read it back and it holds what was sent.")

    async def undo_sent(args: SendArgs, result: ToolResult, ctx: ToolContext) -> UndoResult:
        return await files.undo(ctx, path=args.path, shared=False, result=result)

    async def undo(args: SaveArgs | EditArgs | DeleteArgs, result: ToolResult, ctx: ToolContext) -> UndoResult:
        return await files.undo(ctx, path=args.path, shared=args.shared, result=result)

    return PluginManifest(
        id=FILES_PLUGIN_ID,
        name="Files",
        version="1.0.0",
        description="Keep files in the bot's own folder, and read the organization's shared ones.",
        tools=(
            ToolSpec(
                name="list",
                title="List files",
                description=(
                    "List the files in your folder, or in the shared folder every bot in the organization can read: "
                    "their paths, types and sizes."
                ),
                args_model=ListArgs,
                risk="read",
                handler=list_files,
                idempotent=True,
            ),
            ToolSpec(
                name="read",
                title="Read a file",
                description=(
                    "Read a file from your folder or the shared folder. Text files (txt, md, csv, json, html…), "
                    "PDFs, Word documents, Excel workbooks (each sheet's rows) and PowerPoint slides come back as "
                    "text, a long one part by part: while an answer has next_start, there is more, so read on from "
                    "there before you say what the file does or doesn't have. A picture (png, jpg, webp, gif) is "
                    "shown to you, if your model sees pictures; for videos and other files you get their type and "
                    "size."
                ),
                args_model=ReadArgs,
                risk="read",
                handler=read_file,
                idempotent=True,
                untrusted_output=True,  # people and web pages put files there
            ),
            ToolSpec(
                name="search",
                title="Search files",
                description=(
                    "Find words, or a pattern, in all text files of your folder (or the shared folder) at once. You "
                    "get the file, the line's number and text, and `start`: read the file from there with files.read. "
                    "PDFs aren't searched. In a line of over 10,000 characters, a match longer than about 1,000 can be "
                    "missed."
                ),
                args_model=SearchArgs,
                risk="read",
                handler=search_files,
                idempotent=True,
                untrusted_output=True,  # the lines it finds are what people and web pages put there
            ),
            ToolSpec(
                name="edit",
                title="Change part of a file",
                description=(
                    "Change one part of a text file and leave the rest as it is: give the text that stands there now "
                    "and what to put in its place. Better than saving the whole file again: shorter, and nothing else "
                    "can get lost."
                ),
                args_model=EditArgs,
                risk="write-internal",
                handler=edit_file,
                summarize=lambda args: f"Change part of {args.path}",
                confirm=confirm_edited,
                undo=undo,
                changed=changed,
                done=lambda args: f"{args.path} changed",
            ),
            ToolSpec(
                name="save",
                title="Save a file",
                description=(
                    "Save text as a file in your folder (or the shared folder): notes, reports, CSV, Markdown, JSON. "
                    "Saving the same path again replaces the file."
                ),
                args_model=SaveArgs,
                risk="write-internal",
                handler=save_file,
                idempotent=True,
                summarize=lambda args: f"Save {args.path}",
                confirm=confirm_saved,
                undo=undo,
                changed=changed,
                done=lambda args: f"{args.path} saved",
            ),
            ToolSpec(
                name="delete",
                title="Delete a file",
                description="Delete a file from your folder or the shared folder.",
                args_model=DeleteArgs,
                risk="destructive",
                handler=delete_file,
                idempotent=True,
                summarize=lambda args: f"Delete {args.path}",
                confirm=confirm_deleted,
                undo=undo,
                changed=changed,
                done=lambda args: f"{args.path} deleted",
            ),
            ToolSpec(
                name="send",
                title="Send a file from the computer",
                description=(
                    "Give the people in the chat a file from this computer: a document, a picture, a spreadsheet, a "
                    "zip. They can't open this computer's folders, so send every file they asked you for, before your "
                    "last message. It shows under your reply and stays in your folder in BotDesk; the same name "
                    "again replaces it there."
                ),
                args_model=SendArgs,
                risk="write-internal",
                handler=send_file,
                idempotent=True,
                summarize=lambda args: f"Send {args.path}",
                confirm=confirm_sent,
                undo=undo_sent,
                changed=changed,
                done=lambda args: f"{args.path} sent",
            ),
            ToolSpec(
                name="fetch",
                title="Get a file onto the computer",
                description=(
                    "Copy a file from BotDesk onto this computer, to open it as it is: a PDF, a picture, an Excel "
                    "file or a zip someone attached to the chat. The answer says where the copy is. files__list shows "
                    "what's there."
                ),
                args_model=FetchArgs,
                risk="read",
                handler=fetch_file,
                idempotent=True,
                untrusted_output=True,  # people and web pages put files there
            ),
        ),
        auth=None,
    )
