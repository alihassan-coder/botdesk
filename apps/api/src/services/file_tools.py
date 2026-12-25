"""The Files plugin's `FileAccess` (ADR 0017 §4): what the `files.` tools do for a bot.

Each call opens its own database session and the organization's storage, and goes through
`file_service`, so bots follow the same rules as people's uploads (paths, sizes, quota). What a
save, an edit or a delete replaces is kept, and its result notes it, for `undo` (ADR 0051).
"""

import asyncio
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import PurePosixPath

from botdesk_plugin_sdk import NotDone, Retry, ToolContext, ToolResult, UndoResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src import office
from src.core.config import Settings
from src.core.errors import AppError
from src.models import Bot, File
from src.services import document_text, file_history, file_service, file_undo, storage_service
from src.services.credential_vault import CredentialVault
from src.services.document_text import is_text
from src.services.file_history import Aside
from src.services.file_undo import Saved
from src.services.picture_service import PICTURE, is_picture
from src.services.storage_service import DATABASE, OrgStorage
from src.services.text_files import Search, replace_once
from src.services.text_parts import part_of
from src.services.tool_failures import retry_after
from src.storage import StorageError

logger = logging.getLogger(__name__)

MAX_LISTED = 200
# One search: how much it reads at most, the newest files first.
MAX_SEARCHED = 300
MAX_SEARCHED_FILE = 2 * 1024 * 1024
MAX_SEARCHED_BYTES = 10 * 1024 * 1024
LOAD_SECONDS = 20.0
SETTLE_SECONDS = 10.0


class ToolFailed(NotDone):
    """A message for the bot ("There's no file called x."): it stopped before changing anything."""


class FileTools:
    def __init__(
        self, sessionmaker: async_sessionmaker[AsyncSession], settings: Settings, vault: CredentialVault
    ) -> None:
        self._sessionmaker = sessionmaker
        self._settings = settings
        self._vault = vault

    async def list(self, ctx: ToolContext, *, shared: bool, folder: str) -> ToolResult:
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            matching = await _in_folder(db, ctx.org_id, bot, folder, shared)
        return {
            "folder": file_service.folder_of(None if shared else bot),
            "files": [_entry(file) for file in matching[:MAX_LISTED]],
            "count": len(matching),
            **({"note": f"Only the first {MAX_LISTED} are listed."} if len(matching) > MAX_LISTED else {}),
        }

    async def read(self, ctx: ToolContext, *, path: str, shared: bool, start: int) -> ToolResult:
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            file = await self._find(db, ctx.org_id, bot, path, shared)
            entry = _entry(file)
            if is_picture(file.content_type):
                seen = "A picture: a model that sees pictures is shown it next."
                return {**entry, PICTURE: str(file.id), "note": seen}
            kind = file_service.content_type_of(file.path, file.content_type)
            if not document_text.is_readable(kind):
                closed = "This isn't a text file, a PDF or an Office file, so its content can't be shown as text."
                return {**entry, "note": closed}
            data = await _call(file_service.load(db, file, settings=self._settings, vault=self._vault))
        document = await document_text.text_of(data, kind)
        text = document.text if document else ""
        part, next_start = part_of(text, start)
        note = document.note if document else None
        if start and not part:
            note = f"The file ends before that: its text is {len(text):,} characters long."
        return {
            **entry,
            "text": part,
            **({"length": len(text), "next_start": next_start} if next_start else {}),
            **({"note": note} if note else {}),
        }

    async def search(
        self, ctx: ToolContext, *, query: str, pattern: bool, match_case: bool, shared: bool, folder: str
    ) -> ToolResult:
        search = Search(query, pattern=pattern, match_case=match_case)
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            files = [f for f in await _in_folder(db, ctx.org_id, bot, folder, shared) if is_text(f.content_type)]
            chosen = _within_reach(files)
            work = file_service.load_many(db, ctx.org_id, chosen, settings=self._settings, vault=self._vault)
            try:
                loaded = await _call(asyncio.wait_for(work, LOAD_SECONDS))
            except TimeoutError:
                raise ToolFailed(
                    "The files took too long to open. Search one folder at a time.",
                    retry=Retry.other_arguments("folder"),
                ) from None
        texts = {file.path: loaded[file.id].decode("utf-8", errors="replace") for file in chosen if file.id in loaded}
        found = await asyncio.to_thread(search.through, texts)
        return {
            "matches": [asdict(match) for match in found.matches],
            "lines_found": found.found,
            "files_searched": found.searched,
            **_notes(found, left_out=len(files) - found.searched),
        }

    async def edit(self, ctx: ToolContext, *, path: str, before: str, after: str, shared: bool) -> ToolResult:
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            file = await self._find(db, ctx.org_id, bot, path, shared)
            if not is_text(file.content_type):
                raise ToolFailed(
                    f"{file.path} isn't a text file, so a part of it can't be changed.", retry=Retry.never()
                )
            path, kind, was = file.path, file.content_type, file.sha256
            data = await _call(file_service.load(db, file, settings=self._settings, vault=self._vault))
        changed, line = await asyncio.to_thread(_changed, data, before, after, path)
        saved = await self._write(ctx, path, changed.encode("utf-8"), shared=shared, kind=kind, instead_of=was)
        return {"changed": path, "line": line, **_entry(saved.file), **saved.note()}

    async def save(self, ctx: ToolContext, *, path: str, text: str, shared: bool) -> ToolResult:
        kind = file_service.content_type_of(path)  # what a bot writes is text, whatever its name says
        if kind in office.KINDS.values():
            raise ToolFailed(
                f"files.save writes plain text, and no program could open that as {PurePosixPath(path).name}. Make the "
                "real file with workshop.write, or save the text with a name ending in .md, .txt or .csv.",
                retry=Retry.other_arguments("path"),
            )
        kind = kind if is_text(kind) else "text/plain"
        saved = await self._write(ctx, path, text.encode("utf-8"), shared=shared, kind=kind)
        return {"saved": saved.file.storage_key, **_entry(saved.file), **saved.note()}

    async def save_made(
        self, ctx: ToolContext, *, path: str, data: bytes, kind: str, shared: bool, part: str = ""
    ) -> ToolResult:
        """A file BotDesk made for the bot (ADR 0053). `part`: which one, when a call makes several."""
        saved = await self._write(ctx, path, data, shared=shared, kind=kind, part=part)
        noted: ToolResult = {"shared": True} if shared else {}
        about: ToolResult = {"saved": saved.file.storage_key, **_entry(saved.file), "sha256": saved.file.sha256}
        return {**about, **noted, **saved.note()}

    async def keep(self, ctx: ToolContext, *, path: str, data: bytes) -> ToolResult:
        """Save bytes a bot brought from a computer (`files.send`), as any other file of its own."""
        saved = await self._write(ctx, path, data, shared=False, kind=file_service.content_type_of(path))
        return {"saved": saved.file.storage_key, **_entry(saved.file), **saved.note()}

    async def fetch(self, ctx: ToolContext, *, path: str, shared: bool) -> tuple[ToolResult, bytes]:
        """A file as it is, whatever it holds (`files.fetch`)."""
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            file = await self._find(db, ctx.org_id, bot, path, shared)
            entry = _entry(file)
            data = await _call(file_service.load(db, file, settings=self._settings, vault=self._vault))
        return entry, data

    async def _write(
        self,
        ctx: ToolContext,
        path: str,
        data: bytes,
        *,
        shared: bool,
        kind: str,
        instead_of: str | None = None,
        part: str = "",
    ) -> Saved:
        async with self._replacing(ctx, part) as (db, aside):
            bot = await self._bot(db, ctx)
            storage = await self._storage(db, ctx.org_id)
            saved = await _call(
                file_undo.save(
                    db,
                    storage,
                    org_id=ctx.org_id,
                    bot=None if shared else bot,
                    path=path,
                    data=data,
                    content_type=kind,
                    settings=self._settings,
                    run_id=ctx.run_id,
                    aside=aside,
                    instead_of=instead_of,
                )
            )
            await file_history.commit(db)
            return saved

    async def delete(self, ctx: ToolContext, *, path: str, shared: bool) -> ToolResult:
        noted: ToolResult = {"shared": True} if shared else {}
        async with self._replacing(ctx) as (db, aside):
            bot = await self._bot(db, ctx)
            if (done := await file_undo.kept_by(db, aside)) is not None:  # before the worker stopped
                return {"deleted": done.path, "before": str(done.id), **noted}
            file = await self._find(db, ctx.org_id, bot, path, shared)
            storage = None if file.storage == DATABASE else await self._storage(db, ctx.org_id)
            before = await _call(file_undo.delete(db, storage, file, self._settings, aside))
            await file_history.commit(db)
        return {"deleted": file.path, **({"before": before, **noted} if before is not None else {})}

    async def undo(
        self, ctx: ToolContext, *, path: str, shared: bool, result: ToolResult, part: str = ""
    ) -> UndoResult:
        async with self._replacing(ctx, part) as (db, aside):
            bot = await self._bot(db, ctx)
            storage = await self._storage(db, ctx.org_id)
            work = file_undo.undo(
                db,
                storage,
                bot=bot,
                shared=shared,
                path=path,
                result=result,
                settings=self._settings,
                run_id=ctx.run_id,
                tool_call_id=ctx.tool_call_id,
                aside=aside,
            )
            try:
                undone, detail = await _call(work)
            except StorageError as error:
                raise ToolFailed(str(error)) from None
            await file_history.commit(db)
        return UndoResult(undone, detail)

    @asynccontextmanager
    async def _replacing(self, ctx: ToolContext, part: str = "") -> AsyncIterator[tuple[AsyncSession, Aside]]:
        """A session, and what the call puts aside in it. However it ends, a time-out or a stop included, no
        copy is left behind that nobody knows of, and the last copy of a file is never thrown away."""
        aside = Aside(f"{ctx.idempotency_key}:{part}" if part else ctx.idempotency_key)
        try:
            async with self._sessionmaker() as db:
                yield db, aside
        except BaseException:
            if aside.copy is not None:
                await asyncio.shield(self._settle(aside))
            raise

    async def _settle(self, aside: Aside) -> None:
        try:
            async with asyncio.timeout(SETTLE_SECONDS), self._sessionmaker() as db:
                await file_history.settle(db, aside, self._settings)
                await file_history.commit(db)
        except Exception:
            key = aside.copy["storage_key"] if aside.copy else None
            logger.exception("The copy %s may still be in the storage without being needed", key)

    async def drop_old_versions(self, now: datetime) -> int:
        """Once a day: what bots replaced over 30 days ago goes, each organization's on its own. How many."""
        async with self._sessionmaker() as db:
            due = await file_history.orgs_with_old(db, now)
        dropped = 0
        for org_id in due:
            try:
                dropped += await self._drop_old_of(org_id, now)
            except Exception:
                logger.exception("Organization %s: old versions of files weren't removed; the others carry on.", org_id)
        return dropped

    async def _drop_old_of(self, org_id: uuid.UUID, now: datetime) -> int:
        dropped = 0
        while True:  # short transactions
            async with self._sessionmaker() as db:
                storage = await self._storage(db, org_id)
                some = await file_history.drop_old(db, storage, org_id, now, self._settings)
                await file_history.commit(db)
            dropped += some
            if not some:
                return dropped

    async def stored(self, ctx: ToolContext, *, path: str, shared: bool) -> bytes | None:
        async with self._sessionmaker() as db:
            bot = await self._bot(db, ctx)
            clean = file_service.clean_path(path)
            file = await file_service.find_by_path(db, ctx.org_id, None if shared else bot.id, clean)
            if file is None:
                return None
            return await _call(file_service.load(db, file, settings=self._settings, vault=self._vault))

    async def _bot(self, db: AsyncSession, ctx: ToolContext) -> Bot:
        bot = await db.get(Bot, ctx.bot_id)
        if bot is None or bot.org_id != ctx.org_id:
            raise ToolFailed("This bot isn't there any more.", retry=Retry.never())
        return bot

    async def _find(self, db: AsyncSession, org_id: uuid.UUID, bot: Bot, path: str, shared: bool) -> File:
        try:
            clean = file_service.clean_path(path)
        except AppError as error:
            raise ToolFailed(error.message, retry=Retry.other_arguments("path")) from None
        file = await file_service.find_by_path(db, org_id, None if shared else bot.id, clean)
        if file is None:
            where = "the shared folder" if shared else "your folder"
            raise ToolFailed(
                f"There's no file called {clean} in {where}. List the files to see what's there.",
                retry=Retry.other_arguments("path", "shared"),
            )
        return file

    async def _storage(self, db: AsyncSession, org_id: uuid.UUID) -> OrgStorage:
        row = await storage_service.find(db, org_id)
        return await _call(storage_service.open_storage(row, org_id, self._settings, self._vault, db=db))


def _changed(data: bytes, before: str, after: str, path: str) -> tuple[str, int]:
    """The file's text with that part changed, and the line. It reads the whole file, so call it in a thread."""
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        raise ToolFailed(
            f"{path} isn't saved as UTF-8 text, so changing a part could damage the rest. Save a new file instead.",
            retry=Retry.never(),
        ) from None
    return replace_once(text, before, after, path=path)


async def _call[T](work: Awaitable[T]) -> T:
    """The services' errors, as messages for the bot."""
    try:
        return await work
    except AppError as error:
        raise ToolFailed(error.message, retry=retry_after(error)) from None


async def _in_folder(db: AsyncSession, org_id: uuid.UUID, bot: Bot, folder: str, shared: bool) -> list[File]:
    files = await file_service.list_files(db, org_id, None if shared else bot.id)
    name = folder.strip().strip("/")
    return [file for file in files if file.path.startswith(f"{name}/")] if name else files


def _within_reach(files: list[File]) -> list[File]:
    """Those one search reads: the newest, small enough, and not too much together."""
    chosen: list[File] = []
    size = 0
    for file in sorted(files, key=lambda file: file.updated_at, reverse=True):
        if file.size_bytes > MAX_SEARCHED_FILE or size + file.size_bytes > MAX_SEARCHED_BYTES:
            continue
        size += file.size_bytes
        chosen.append(file)
        if len(chosen) == MAX_SEARCHED:
            break
    return chosen


def _notes(found: Search, *, left_out: int) -> dict[str, str]:
    """What the bot has to know to read the result right: nothing found isn't always nothing there."""
    notes = []
    if found.found > len(found.matches):
        notes.append(f"{found.found - len(found.matches)} more lines fit: look for something more exact.")
    if found.out_of_time:
        notes.append("It took too long and stopped early: use a simpler pattern, or search one folder.")
    if left_out:
        notes.append(f"{left_out} files weren't searched (too big, too many, or they couldn't be opened).")
    return {"note": " ".join(notes)} if notes else {}


def _entry(file: File) -> dict[str, str | int]:
    updated = file.updated_at.isoformat()
    return {"path": file.path, "type": file.content_type, "size": file.size_bytes, "updated": updated}
