"""Saving and deleting files for a bot so that a person can undo it (ADR 0051), and undoing it.

The rules for files stay `file_service`'s; this keeps what was there first (`file_history`) and notes it in the
call's result. An undo goes only by that note, and only while the file is still as the bot left it: what a
person or another run saved since is never overwritten. It keeps what it replaces too, so an undo itself loses
nothing. A second try after a crash finds the file back, and says so.

The caller opens the session and commits."""

import hashlib
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.errors import AppError
from src.models import Bot, File, FileVersion
from src.services import file_history, file_service, storage_service
from src.services.storage_service import DATABASE, OrgStorage
from src.storage.database import take_turns

NOTHING_CHANGED = "The file already held this, so there's nothing to put back."
CHANGED = "This file was changed since, so it stays."
DELETED = "This file was deleted since, so it stays that way."
NEWER = "There's a new file with this name since, so that one stays."
NOT_KEPT = "BotDesk doesn't have the version before this any more, so it can't come back."
BACK = "The file is back the way it was."
GONE_AGAIN = "The file is gone again."

# What was there before a bot's save or delete, as its result notes it: the id of the version kept, or one of these.
NOTHING, THE_SAME, LOST = "nothing", "the same", "lost"


@dataclass(frozen=True)
class Saved:
    file: File
    before: str

    def note(self) -> dict[str, str]:
        """For the call's result: all an undo goes by."""
        return {"sha256": self.file.sha256, "before": self.before}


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
    user_id: uuid.UUID | None = None,
    instead_of: str | None = None,
    file_id: uuid.UUID | None = None,
) -> Saved:
    """`file_service.save`, with what was there kept. `file_id`: the id a new file gets."""
    if storage.name == DATABASE:
        await take_turns(db)  # before any row is locked, as in `file_service.save`
    there = await file_service.find_by_path(
        db, org_id, bot.id if bot else None, file_service.clean_path(path), to_write=True
    )
    same = there is not None and there.sha256 == hashlib.sha256(data).hexdigest()
    version = await file_history.keep(db, storage, there, settings) if there is not None and not same else None
    try:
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
            file_id=file_id,
        )
    except AppError:
        await file_history.forget(storage, version)
        raise
    if there is None:
        return Saved(file, NOTHING)
    return Saved(file, THE_SAME if same else await _still_kept(db, version))


async def delete(db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings) -> str:
    """`file_service.delete`, with what it held kept: the version's id, or `LOST`."""
    if file.storage == DATABASE:
        await take_turns(db)  # as `save` does: making room elsewhere may want the same old versions
    there = await file_service.find_by_path(db, file.org_id, file.bot_id, file.path, to_write=True)
    if there is None:
        return LOST  # someone deleted it at the same moment
    version = await file_history.keep(db, storage, there, settings)
    try:
        await file_service.delete(db, storage, there, settings, with_history=False)
    except AppError:
        await file_history.forget(storage, version)
        raise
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
) -> tuple[bool, str]:
    """Put back what a save, an edit or a delete changed: whether it's back, and one sentence for people."""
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
    if before == NOTHING:
        if there is None:
            return True, GONE_AGAIN
        if now != left:
            return False, CHANGED
        await delete(db, storage, there, settings)
        return True, GONE_AGAIN
    version = await _version(db, before, bot.org_id, owner, path)
    if version is not None and now == version.sha256:
        return True, BACK  # an earlier try got this far
    if now != left:
        return False, DELETED if now is None else NEWER if left is None else CHANGED
    if version is None:
        return False, NOT_KEPT
    data = await _bytes(db, storage, version, settings)
    if data is None:
        return False, file_service.ELSEWHERE
    taken = await db.get(File, version.file_id)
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
        user_id=version.user_id,
        file_id=version.file_id if taken is None else None,
    )
    return True, BACK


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
