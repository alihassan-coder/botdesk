"""Saving and deleting files for a bot so that a person can undo it (ADR 0051), and undoing it.

The rules for files stay `file_service`'s; this keeps what was there first (`file_history`) and notes it in the
call's result. An undo goes only by that note, and only while the file is still as the bot left it: what a
person saved since is never overwritten, and what a bot did to it since is undone first. Nor is anything it can't
account for, or can't keep: it changes nothing then. A second try after a crash finds the file back, and says so.

The caller opens the session, commits, and settles what was put `Aside` when it fails (`file_tools`). In storage
outside BotDesk this commits once by itself, before it writes over a file (`_list_first`)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.errors import AppError, Conflict
from src.models import Bot, File, FileVersion, Run, ToolExecution
from src.models.run import ACTIVE_STATUSES, PAUSED_STATUSES
from src.plugins.files import FILES_SEND, LOST, NOTHING, THE_SAME, changed
from src.plugins.workshop import WORKSHOP_RUNS, WORKSHOP_WRITE
from src.services import file_history, file_service, storage_service
from src.services.file_history import Aside, NotKept, sha256_of
from src.services.storage_service import DATABASE, OrgStorage
from src.services.undo_marks import SETTLED, UNDO_LATER_FIRST
from src.storage import FileGone
from src.storage.database import take_turns

NOTHING_CHANGED = "The file already held this, so there's nothing to put back."
CHANGED = "This file was changed since, so it stays."
NEWER = "There's a new file with this name since, so that one stays."
NOT_KEPT = "BotDesk doesn't have the version before this any more, so it can't come back."
BACK = "The file is back the way it was."
GONE_AGAIN = "The file is gone again."
CANT_KEEP = "BotDesk couldn't keep a copy of this file, so it left it there. Try again later, or delete it in Files."
CANT_KEEP_THIS = "BotDesk couldn't keep a copy of what's in this file now, so it changed nothing. Try again later."
UNKNOWN = (
    "There's something in this file that BotDesk didn't save there, so it stays. Open it in your storage to check."
)

CHANGES = (
    "files.save",
    "files.edit",
    "files.delete",
    FILES_SEND,
    WORKSHOP_WRITE,
    *WORKSHOP_RUNS,
)  # the tools whose undo this is


@dataclass(frozen=True)
class Saved:
    file: File
    before: str | None  # None: nobody can undo files here (`Settings.undo_files`)

    def note(self) -> dict[str, Any]:
        """For the call's result: all an undo goes by, with the file's path."""
        if self.before is None:
            return {}
        shared = {"shared": True} if self.file.bot_id is None else {}
        return {"sha256": self.file.sha256, "before": self.before, **shared}


@dataclass(frozen=True)
class Back:
    """What an undo puts back, and what it saw when it decided to."""

    version: FileVersion
    over: str | None  # the SHA-256 of the file that was there; None: there was none
    left: str | None  # and of what the bot left there


class _Since(Conflict):
    """Someone saved a file here after the undo decided. Nothing was touched."""


async def save(
    db: AsyncSession,
    storage: OrgStorage,
    *,
    org_id: uuid.UUID,
    bot: Bot | None,
    path: str,
    data: bytes,
    content_type: str | None,
    settings: Settings,
    run_id: uuid.UUID | None,
    aside: Aside,
    user_id: uuid.UUID | None = None,
    instead_of: str | None = None,
    back: Back | None = None,
) -> Saved:
    """`file_service.save`, with what was there kept. `back`: it's an undo that saves."""
    if not (settings.undo_files or back):
        file = await file_service.save(
            db,
            storage,
            org_id=org_id,
            bot=bot,
            path=path,
            data=data,
            content_type=content_type,
            settings=settings,
            run_id=run_id,
            user_id=user_id,
            instead_of=instead_of,
        )
        return Saved(file, None)
    if storage.name == DATABASE:
        await take_turns(db)  # before any row is locked, as in `file_service.save`
    path, sha256 = file_service.clean_path(path), sha256_of(data)
    there = await file_service.find_by_path(db, org_id, bot.id if bot else None, path, to_write=True)
    if back and (there.sha256 if there else None) != back.over:
        raise _Since(NEWER if back.over is None else CHANGED)
    if instead_of is not None and (there is None or there.sha256 != instead_of):
        raise Conflict(file_service.CHANGED_MEANWHILE)  # before anything is kept
    same = there is not None and there.sha256 == sha256
    version = None
    if there is not None and not same:
        version = await _keep(db, storage, there, settings, aside, writes=sha256, undoing=back is not None)
    if back and there is None:
        await _refuse_what_isnt_listed(db, storage, org_id, bot, path, back)
    if back:
        back.version.spare = True  # nobody needs it any more, so it makes room before what the next undo needs
    new_id = back.version.file_id if back else aside.file_id
    taken = await db.get(File, new_id) is not None
    with _writing(aside):
        file = await file_service.save(
            db,
            storage,
            org_id=org_id,
            bot=bot,
            path=path,
            data=data,
            content_type=content_type,
            settings=settings,
            run_id=run_id,
            user_id=user_id,
            instead_of=instead_of,
            file_id=None if taken else new_id,
        )
    if version is not None and not back:
        await file_history.drop_too_many(db, storage, version, settings)
    if there is None:
        return Saved(file, NOTHING)
    return Saved(file, await _noted_before(db, file, aside) if same else await _still_kept(db, version))


async def _keep(
    db: AsyncSession,
    storage: OrgStorage | None,
    there: File,
    settings: Settings,
    aside: Aside,
    *,
    writes: str | None,
    undoing: bool,
) -> FileVersion | None:
    """What this file holds, put aside. When it can't be, a bot goes on all the same (None), and an undo stops
    unless there's nothing to lose."""
    kept = await file_history.keep(db, storage, there, settings, aside, writes=writes)
    if isinstance(kept, NotKept):
        if undoing and kept is not NotKept.GONE:
            raise Conflict(UNKNOWN if kept is NotKept.UNKNOWN else CANT_KEEP if writes is None else CANT_KEEP_THIS)
        return None
    if kept.storage != DATABASE:
        await _list_first(db, there, kept)
    if not undoing:
        kept.spare = False
    return kept


async def _list_first(db: AsyncSession, there: File, version: FileVersion) -> None:
    """Commit the version before the file is written over: when the server goes down right after that, the last copy
    of what a person wrote is one the list knows of. That lets go of the file for a moment, so look again."""
    was = there.sha256
    await db.commit()
    now = await file_service.find_by_path(db, there.org_id, there.bot_id, there.path, to_write=True)
    kept = select(FileVersion.id).where(FileVersion.id == version.id).with_for_update()  # nobody drops it meanwhile
    if now is None or now.sha256 != was or await db.scalar(kept) is None:
        raise Conflict(file_service.CHANGED_MEANWHILE)


async def _refuse_what_isnt_listed(
    db: AsyncSession, storage: OrgStorage, org_id: uuid.UUID, bot: Bot | None, path: str, back: Back
) -> None:
    """No file is listed here. In storage outside BotDesk there can be one all the same: put there by hand, or by an
    upload whose answer got lost. (Built in, the bytes and the list are saved together.)"""
    if storage.name == DATABASE:
        return
    data = await file_history.read(storage, await file_service.free_key(db, org_id, storage, bot, path))
    if data is not None and sha256_of(data) not in (back.version.sha256, back.left):
        raise Conflict(UNKNOWN)


@contextmanager
def _writing(aside: Aside) -> Iterator[None]:
    """Around a write to the file's own key. Refused before it: nothing was touched. After any other end nobody
    can tell, so the copy put aside may be the last one."""
    aside.only = True
    try:
        yield
    except file_service.NotStored:
        raise
    except AppError:
        aside.only = False
        raise


async def _noted_before(db: AsyncSession, file: File, aside: Aside) -> str:
    """The file held this already: what this very call replaced when it ran before, if that's why (the worker
    stopped before it was written down)."""
    if file.id == aside.file_id:
        return NOTHING
    version = await kept_by(db, aside)
    return str(version.id) if version else THE_SAME


async def kept_by(db: AsyncSession, aside: Aside) -> FileVersion | None:
    """What this very call replaced, if it ran before and that was saved."""
    version = await db.get(FileVersion, aside.version_id)
    return version if version is not None and not version.spare else None


async def delete(
    db: AsyncSession,
    storage: OrgStorage | None,
    file: File,
    settings: Settings,
    aside: Aside,
    *,
    undoing: bool = False,
) -> str | None:
    """`file_service.delete`, with what it held kept: the version's id, or `LOST`; None when nobody can undo files
    here. An undo deletes nothing it can't keep: what the bot made would be gone for good."""
    if not (settings.undo_files or undoing):
        await file_service.delete(db, storage, file, settings)
        return None
    if file.storage == DATABASE:
        await take_turns(db)  # as `save` does: making room elsewhere may want the same old versions
    there = await file_service.find_by_path(db, file.org_id, file.bot_id, file.path, to_write=True)
    if there is None:
        return LOST  # someone deleted it at the same moment
    version = await _keep(db, storage, there, settings, aside, writes=None, undoing=undoing)
    with _writing(aside):
        await file_service.delete(db, storage, there, settings)
    if version is not None and not undoing:
        await file_history.drop_too_many(db, storage, version, settings)
    return await _still_kept(db, version)


async def _still_kept(db: AsyncSession, version: FileVersion | None) -> str:
    """Its id, unless it couldn't be kept or went at once to make room."""
    if version is None:
        return LOST
    found = await db.scalar(select(FileVersion.id).where(FileVersion.id == version.id))
    return str(found) if found else LOST


async def undo(
    db: AsyncSession,
    storage: OrgStorage,
    *,
    bot: Bot,
    shared: bool,
    path: str,
    result: dict[str, Any],
    settings: Settings,
    run_id: uuid.UUID,
    tool_call_id: str,
    aside: Aside,
) -> tuple[bool, str]:
    """Put back what a save, an edit or a delete (this call of this run) changed: whether it's back, and one
    sentence for people. Raises `Conflict` while a later one has to be undone first."""
    before, left = result.get("before"), result.get("sha256")  # `left`: none after a delete
    if before == THE_SAME:
        return False, NOTHING_CHANGED
    if not isinstance(before, str):  # from before this was noted
        return False, NOT_KEPT
    owner = None if shared else bot
    path = file_service.clean_path(path)
    if storage.name == DATABASE:
        await take_turns(db)
    there = await file_service.find_by_path(db, bot.org_id, owner.id if owner else None, path, to_write=True)
    now = there.sha256 if there else None
    # In this order: a change that ends between the two questions has its record by the second.
    if (now != left and await _being_changed(db, bot, path, shared=shared)) or await _changed_again(
        db, bot, result, run_id, tool_call_id
    ):
        raise Conflict(UNDO_LATER_FIRST)
    if before == NOTHING:
        if there is None:
            return True, GONE_AGAIN
        if now != left:
            return False, CHANGED
        await delete(db, storage, there, settings, aside, undoing=True)
        return True, GONE_AGAIN
    version = await _version(db, before, bot.org_id, owner, path)
    if version is not None and now == version.sha256:
        return True, BACK  # an earlier try got this far
    if now is not None and now != left:  # none there: what the bot left was deleted since, and nothing is in the way
        return False, NEWER if left is None else CHANGED
    if version is None:
        return False, NOT_KEPT
    try:
        data = await _bytes(db, storage, version, settings)
    except FileGone:
        return False, NOT_KEPT
    if data is None:
        return False, file_service.ELSEWHERE
    if sha256_of(data) != version.sha256:
        return False, NOT_KEPT
    try:
        await save(
            db,
            storage,
            org_id=bot.org_id,
            bot=owner,
            path=path,
            data=data,
            content_type=version.content_type,
            settings=settings,
            run_id=version.run_id,
            aside=aside,
            user_id=version.user_id,
            back=Back(version, over=now, left=left),
        )
    except _Since as since:
        return False, since.message
    return True, BACK


async def _changed_again(
    db: AsyncSession, bot: Bot, result: dict[str, Any], run_id: uuid.UUID, tool_call_id: str
) -> bool:
    """Whether another run (this bot's, or in the shared folder any bot's) changed the file after this call and
    can still be undone. That goes first: what it replaced could never come back otherwise. (`undo_service` sees
    to the later calls of the same run, for every app.)"""
    if not (places := changed(result)):
        return False
    kind, path = place = places[0]
    ended = func.coalesce(ToolExecution.finished_at, ToolExecution.created_at)
    this_ended = select(ended).where(ToolExecution.run_id == run_id, ToolExecution.tool_call_id == tool_call_id)
    noted = ToolExecution.result
    later = (
        select(noted)
        .join(Run, Run.id == ToolExecution.run_id)
        .where(
            ToolExecution.org_id == bot.org_id,
            ToolExecution.run_id != run_id,
            ToolExecution.tool_name.in_(CHANGES),
            ToolExecution.status == "succeeded",
            or_(ToolExecution.undo_state.is_(None), ToolExecution.undo_state.not_in(SETTLED)),
            ended > this_ended.scalar_subquery(),
            or_(
                noted["path"].as_string() == path,
                noted["deleted"].as_string() == path,
                ToolExecution.tool_name.in_(WORKSHOP_RUNS),  # it lists several: `changed` below says which
            ),
        )
    )
    if kind != "shared":
        later = later.where(Run.bot_id == bot.id)
    return any(place in changed(other or {}) for other in await db.scalars(later))


async def _being_changed(db: AsyncSession, bot: Bot, path: str, *, shared: bool) -> bool:
    """Whether a run is changing this file right now. What it saves is there a moment before its record says so, or
    for longer while the server is down: that's no reason to give up on the undo for good."""
    calls = (
        select(ToolExecution.args)
        .join(Run, Run.id == ToolExecution.run_id)
        .where(
            ToolExecution.org_id == bot.org_id,
            ToolExecution.tool_name.in_(CHANGES),
            ToolExecution.status == "started",
            Run.status.in_((*ACTIVE_STATUSES, *PAUSED_STATUSES)),
        )
    )
    if not shared:
        calls = calls.where(Run.bot_id == bot.id)
    return any(
        bool(args.get("shared")) == shared and path in {str(each).strip() for each in (args.get("path"), *_makes(args))}
        for args in await db.scalars(calls)
    )


def _makes(args: dict[str, Any]) -> list[Any]:
    """The files a `workshop.run` was asked for."""
    make = args.get("make")
    return make if isinstance(make, list) else [make]


async def _version(db: AsyncSession, noted: str, org_id: uuid.UUID, owner: Bot | None, path: str) -> FileVersion | None:
    """The kept version a result names, if it's of this very file: a result can't point anywhere else."""
    try:
        version = await db.get(FileVersion, uuid.UUID(noted))
    except ValueError:  # `LOST`
        return None
    here = (org_id, owner.id if owner else None, path)
    return version if version is not None and (version.org_id, version.bot_id, version.path) == here else None


async def _bytes(db: AsyncSession, storage: OrgStorage, version: FileVersion, settings: Settings) -> bytes | None:
    """None: it's in storage the organization no longer uses. Raises `StorageError` when it can't be read now."""
    if version.storage == DATABASE:
        return await storage_service.database_storage(db, version.org_id, settings).get(version.storage_key)
    return await storage.files.get(version.storage_key) if version.storage == storage.name else None
