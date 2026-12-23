"""What bots replaced (ADR 0051): the bytes a file held before a bot saved over it, changed it or deleted it,
kept for 30 days so a person can undo that.

History is a courtesy, never a reason to refuse: it counts towards the organization's storage, but whether a
new file fits is decided without it, and then the oldest versions make room (`make_room`). What can't be kept
(the storage doesn't answer, or the server's table is nearly full) is replaced as if there were no history.

The bytes stay in the storage the file was in, whichever that is: built in, they only get another key, in the
caller's transaction; elsewhere they are copied, which no transaction takes back (`Aside`, `settle`).
`file_service`, `file_undo` and `file_tools` call this; nothing else does.
"""

import hashlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.config import Settings
from src.core.database import utcnow
from src.models import File, FileVersion
from src.services import storage_service
from src.services.storage_service import DATABASE, LOCAL, OrgStorage
from src.storage import FileGone, StorageError
from src.storage.database import HISTORY, MB, bytes_over, take_turns

logger = logging.getLogger(__name__)

KEPT_FOR = timedelta(days=30)
KEPT_PER_FILE = 30  # a run that changes one file a dozen times can still be undone whole
DROPPED_TOGETHER = 500
_CALLS = uuid.UUID("7d0f6a52-5f0c-4c6b-9a41-2f1be7d3c8e4")  # the ids a call gives are made in this namespace


@dataclass
class Aside:
    """What one call of a bot, or one undo, put aside in storage outside BotDesk. Its ids come from the call, so
    a call that runs again after a crash recognises what its first try did."""

    call: str  # its idempotency key
    storage: OrgStorage | None = None
    copy: dict[str, Any] | None = None  # the version, from the moment its bytes may be there
    only: bool = False  # the file's own bytes may be other ones by now, so this may be the last copy

    @property
    def version_id(self) -> uuid.UUID:
        return uuid.uuid5(_CALLS, f"{self.call}:before")

    @property
    def file_id(self) -> uuid.UUID:
        """For a file this call makes."""
        return uuid.uuid5(_CALLS, f"{self.call}:file")


async def keep(
    db: AsyncSession,
    storage: OrgStorage | None,
    file: File,
    settings: Settings,
    aside: Aside,
    *,
    spare: bool = False,
) -> FileVersion | None:
    """Put the file's bytes aside, just before a bot replaces or deletes it (its row is locked). None when they
    can't be. In the caller's transaction; when that fails after this, `settle` it. `spare`: an undo replaces it.
    That pushes no other version out: the next one to go is what the next undo needs."""
    try:
        version = await _set_aside(db, storage, file, settings, aside, spare=spare)
    except StorageError as error:
        logger.warning("Couldn't keep what file %s held before it was replaced: %s", file.id, error)
        await _forget(aside)
        return None
    if version is None:
        return None
    await db.flush()
    if not spare:
        too_many = await db.scalars(
            select(FileVersion)
            .where(*_of_path(file.org_id, file.bot_id, file.path))
            .order_by(FileVersion.spare, FileVersion.created_at.desc(), FileVersion.id.desc())
            .offset(KEPT_PER_FILE)
        )
        await drop(db, storage, list(too_many), settings)
    return version


async def _set_aside(
    db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings, aside: Aside, *, spare: bool
) -> FileVersion | None:
    taken = await db.get(FileVersion, aside.version_id) is not None
    copy = _as_version(file, uuid.uuid4() if taken else aside.version_id, spare=spare)
    if file.storage == DATABASE:
        built_in = storage_service.database_storage(db, file.org_id, settings)
        if not (await built_in.keeps_history() and await built_in.move(file.storage_key, copy["storage_key"])):
            return None
    elif storage is None or storage.name != file.storage:
        return None  # in storage the organization left: nobody can read it
    elif (data := await _own_bytes(storage, file)) is not None:
        aside.storage, aside.copy = storage, copy
        await storage.files.put(copy["storage_key"], data, content_type=file.content_type)
    elif (listed := await _listed(db, file)) is not None:
        listed.spare, listed.created_at = listed.spare and spare, utcnow()
        return listed
    elif await _holds(storage, copy["storage_key"], file.sha256):  # the first try of this call got that far
        aside.storage, aside.copy, aside.only = storage, copy, True
    else:
        return None
    version = FileVersion(**copy)
    db.add(version)
    return version


def _as_version(file: File, version_id: uuid.UUID, *, spare: bool) -> dict[str, Any]:
    return {
        "id": version_id,
        "org_id": file.org_id,
        "bot_id": file.bot_id,
        "path": file.path,
        "file_id": file.id,
        "storage_key": f"{HISTORY}{version_id}/{file.path.rsplit('/', 1)[-1]}",
        "storage": file.storage,
        "content_type": file.content_type,
        "size_bytes": file.size_bytes,
        "sha256": file.sha256,
        "run_id": file.run_id,
        "user_id": file.user_id,
        "spare": spare,
    }


async def _own_bytes(storage: OrgStorage, file: File) -> bytes | None:
    """What the file holds. None when that isn't what the list says: an earlier try wrote over it, or deleted it,
    and failed after that. Kept as the file's, a bot's words would come back as a person's."""
    try:
        data = await storage.files.get(file.storage_key)
    except FileGone:
        return None
    return data if is_these(data, file.sha256) else None


def is_these(data: bytes, sha256: str) -> bool:
    return hashlib.sha256(data).hexdigest() == sha256


async def _listed(db: AsyncSession, file: File | FileVersion) -> FileVersion | None:
    """A kept version that holds what the list says this file holds."""
    found: FileVersion | None = await db.scalar(
        select(FileVersion)
        .where(
            *_of_path(file.org_id, file.bot_id, file.path),
            FileVersion.sha256 == file.sha256,
            FileVersion.storage == file.storage,
        )
        .order_by(FileVersion.created_at.desc(), FileVersion.id.desc())
        .limit(1)
    )
    return found


async def _holds(storage: OrgStorage, key: str, sha256: str) -> bool:
    try:
        return is_these(await storage.files.get(key), sha256)
    except FileGone:
        return False


async def settle(db: AsyncSession, aside: Aside) -> None:
    """The call failed or was cut off, and its transaction is gone. Its copy goes too, unless that may be all
    that's left of the file: then it's listed, for the next try to find. The caller commits."""
    if aside.copy is None:
        return
    version = FileVersion(**{**aside.copy, "spare": True})
    if aside.only and await db.get(FileVersion, version.id) is not None:
        return  # it was saved after all, and only the answer was lost
    if aside.only and await _listed(db, version) is None:
        db.add(version)
    else:
        await _forget(aside)


async def _forget(aside: Aside) -> None:
    if aside.storage is not None and aside.copy is not None:
        await _delete_bytes(aside.storage, aside.copy["storage_key"])
    aside.copy = None


async def drop(
    db: AsyncSession, storage: OrgStorage | None, versions: Sequence[FileVersion], settings: Settings
) -> None:
    """Remove these versions and their bytes, wherever they can be reached. The caller commits."""
    if not versions:
        return
    where = {version.id: (version.org_id, version.storage, version.storage_key) for version in versions}
    await db.execute(
        delete(FileVersion).where(FileVersion.id.in_(where)).execution_options(synchronize_session="fetch")
    )
    for org_id, name, key in where.values():
        if name == DATABASE:
            await storage_service.database_storage(db, org_id, settings).delete(key)
        elif storage is not None and storage.name == name:
            await _delete_bytes(storage, key)


async def drop_all(
    db: AsyncSession,
    storage: OrgStorage | None,
    *,
    org_id: uuid.UUID,
    bot_id: uuid.UUID | None,
    path: str,
    settings: Settings,
) -> None:
    """A person deleted the file: what it held before goes with it."""
    versions = await db.scalars(select(FileVersion).where(*_of_path(org_id, bot_id, path)).order_by(FileVersion.id))
    await drop(db, storage, list(versions), settings)


async def of_bot(db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID) -> list[FileVersion]:
    """All of a bot's, for when it's removed: their rows go with it, their bytes are the caller's to remove."""
    return list(await db.scalars(select(FileVersion).where(FileVersion.org_id == org_id, FileVersion.bot_id == bot_id)))


async def make_room(db: AsyncSession, storage: OrgStorage, org_id: uuid.UUID, settings: Settings) -> None:
    """After a file was saved: old versions go until everything fits again, the spare ones and then the oldest,
    first this organization's.
    A server that is full altogether then takes anyone's oldest. (Built in: the caller has its turn.)"""
    if storage.name == LOCAL:
        limit = settings.local_files_quota_mb * MB
        used = await _sum(db, File, File.org_id == org_id, File.storage == LOCAL)
        kept = await _sum(db, FileVersion, FileVersion.org_id == org_id, FileVersion.storage == LOCAL)
        await _free(db, storage, used + kept - limit, settings, FileVersion.org_id == org_id)
    elif storage.name == DATABASE:
        limits = storage_service.database_limits(settings)
        own, everyone = await bytes_over(db, org_id, limits)
        if own > 0:
            await _free(db, storage, own, settings, FileVersion.org_id == org_id)
            _, everyone = await bytes_over(db, org_id, limits)
        await _free(db, storage, everyone, settings)


async def _free(
    db: AsyncSession, storage: OrgStorage, size: int, settings: Settings, *where: ColumnElement[bool]
) -> None:
    while size > 0:
        oldest = list(
            await db.scalars(
                select(FileVersion)
                .where(FileVersion.storage == storage.name, *where)
                .order_by(FileVersion.spare.desc(), FileVersion.created_at, FileVersion.id)
                .limit(KEPT_PER_FILE)
            )
        )
        if not oldest:
            return
        going = []
        for version in oldest:
            if size <= 0:
                break
            going.append(version)
            size -= version.size_bytes
        await drop(db, storage, going, settings)


async def orgs_with_old(db: AsyncSession, now: datetime) -> list[uuid.UUID]:
    old = select(FileVersion.org_id).where(FileVersion.created_at < now - KEPT_FOR).distinct()
    return list(await db.scalars(old))


async def drop_old(
    db: AsyncSession, storage: OrgStorage | None, org_id: uuid.UUID, now: datetime, settings: Settings
) -> int:
    """Remove one organization's versions that are over 30 days old, some at a time. How many it removed."""
    if storage is not None and storage.name == DATABASE:
        await take_turns(db)
    old = await db.scalars(
        select(FileVersion)
        .where(FileVersion.org_id == org_id, FileVersion.created_at < now - KEPT_FOR)
        .order_by(FileVersion.created_at)
        .limit(DROPPED_TOGETHER)
    )
    versions = list(old)
    await drop(db, storage, versions, settings)
    return len(versions)


def _of_path(org_id: uuid.UUID, bot_id: uuid.UUID | None, path: str) -> tuple[ColumnElement[bool], ...]:
    owner = FileVersion.bot_id == bot_id if bot_id else FileVersion.bot_id.is_(None)
    return FileVersion.org_id == org_id, owner, FileVersion.path == path


async def _sum(db: AsyncSession, table: type[File] | type[FileVersion], *where: ColumnElement[bool]) -> int:
    return int(await db.scalar(select(func.coalesce(func.sum(table.size_bytes), 0)).where(*where)) or 0)


async def _delete_bytes(storage: OrgStorage, key: str) -> None:
    try:
        await storage.files.delete(key)
    except StorageError:
        logger.warning("Couldn't delete %s from storage %s", key, storage.name)
