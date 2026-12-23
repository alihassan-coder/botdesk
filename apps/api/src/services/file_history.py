"""What bots replaced (ADR 0051): the bytes a file held before a bot saved over it, changed it or deleted it,
kept for 30 days so a person can undo that.

History is a courtesy, never a reason to refuse: it counts towards the organization's storage, but whether a
new file fits is decided without it, and then the oldest versions make room (`make_room`). What can't be kept
(the storage doesn't answer, or the server's table is nearly full) is replaced as if there were no history.

The bytes stay in the storage the file was in, whichever that is: built in, they only get another key, in the
caller's transaction; elsewhere they are copied, which no transaction takes back (`Aside`, `settle`). So there a
copy is listed before the file is written over, and bytes are deleted after the list says so (`commit`).
"""

import hashlib
import logging
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum, auto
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
_GOING = "bytes of versions that go when this session commits"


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


class NotKept(Enum):
    """Why there's no version of what a file holds."""

    UNKNOWN = auto()  # something else is in it than the list says: put there by hand, or by an upload that failed
    REFUSED = auto()  # there's no room, or the storage couldn't be asked
    GONE = auto()  # there's nothing left of it, here or in the list


async def keep(
    db: AsyncSession,
    storage: OrgStorage | None,
    file: File,
    settings: Settings,
    aside: Aside,
    *,
    writes: str | None,
) -> FileVersion | NotKept:
    """Put the file's bytes aside, just before a bot replaces or deletes it (its row is locked). `writes`: the
    SHA-256 of what comes instead, None when it's deleted. The version is `spare` until the caller says that an
    action goes by it. When the caller fails after this, `settle` it."""
    try:
        kept = await _set_aside(db, storage, file, settings, aside, writes)
    except StorageError as error:
        logger.warning("Couldn't keep what file %s held before it was replaced: %s", file.id, error)
        await _forget(aside)
        return NotKept.REFUSED
    await db.flush()
    return kept


async def _set_aside(
    db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings, aside: Aside, writes: str | None
) -> FileVersion | NotKept:
    first_try = await db.get(FileVersion, aside.version_id)
    copy = _as_version(file, uuid.uuid4() if first_try else aside.version_id)
    if file.storage == DATABASE:
        built_in = storage_service.database_storage(db, file.org_id, settings)
        if not await built_in.keeps_history():
            return NotKept.REFUSED
        if not await built_in.move(file.storage_key, copy["storage_key"]):
            return NotKept.GONE
    elif storage is None or storage.name != file.storage:
        return NotKept.REFUSED  # in storage the organization left: nobody can read it
    else:
        data = await read(storage, file.storage_key)
        holds = None if data is None else sha256_of(data)
        if holds not in (None, file.sha256, writes):
            return NotKept.UNKNOWN  # kept as the file's, somebody else's words would come back as this person's
        listed = first_try if first_try and _same(first_try, file) else None
        if listed is None and holds != file.sha256:  # an earlier try wrote over it, or deleted it, and then failed
            listed = await _listed(db, file)
        if listed is not None:
            listed.created_at = utcnow()
            return listed
        if data is None or holds != file.sha256:
            return NotKept.GONE
        aside.storage, aside.copy = storage, copy
        await storage.files.put(copy["storage_key"], data, content_type=file.content_type)
    version = FileVersion(**copy)
    db.add(version)
    return version


def _as_version(file: File, version_id: uuid.UUID) -> dict[str, Any]:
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
        "spare": True,
    }


async def read(storage: OrgStorage, key: str) -> bytes | None:
    """What the storage holds there; None when it says there's nothing."""
    try:
        return await storage.files.get(key)
    except FileGone:
        return None


def sha256_of(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _same(version: FileVersion, file: File) -> bool:
    """Whether it holds what the list says this file holds."""
    mine = (version.org_id, version.bot_id, version.path, version.storage, version.sha256)
    return mine == (file.org_id, file.bot_id, file.path, file.storage, file.sha256)


async def _listed(db: AsyncSession, file: File | FileVersion) -> FileVersion | None:
    """A kept version (another one, if this is one) that holds what the list says this file holds."""
    found: FileVersion | None = await db.scalar(
        select(FileVersion)
        .where(
            *_of_path(file.org_id, file.bot_id, file.path),
            FileVersion.sha256 == file.sha256,
            FileVersion.storage == file.storage,
            FileVersion.id != file.id,
        )
        .order_by(FileVersion.created_at.desc(), FileVersion.id.desc())
        .limit(1)
    )
    return found


async def settle(db: AsyncSession, aside: Aside, settings: Settings) -> None:
    """The call failed or was cut off, and its last transaction is gone. Its copy goes too, unless that may be all
    that's left of the file: then it stays listed, for the next try to find. The caller commits (`commit`)."""
    if aside.copy is None:
        return
    version = await db.get(FileVersion, aside.copy["id"])
    if version is None:  # it didn't come to listing it
        await _forget(aside)
    elif version.spare and not (aside.only and await _listed(db, version) is None):
        await drop(db, aside.storage, [version], settings)


async def _forget(aside: Aside) -> None:
    if aside.storage is not None and aside.copy is not None:
        await _delete_bytes(aside.storage, aside.copy["storage_key"])
    aside.copy = None


async def commit(db: AsyncSession) -> None:
    """Commit, and only then delete the bytes of the versions that went (`drop`): when something still fails, the
    list goes back to how it was, and a storage outside BotDesk can't."""
    await db.commit()
    for storage, key in db.info.pop(_GOING, []):
        await _delete_bytes(storage, key)


async def drop_too_many(db: AsyncSession, storage: OrgStorage, version: FileVersion, settings: Settings) -> None:
    """After a bot saved over a file: of that file's versions, `KEPT_PER_FILE` stay. An undo pushes none out: the
    next one to go is what the next undo needs."""
    await db.flush()
    too_many = await db.scalars(
        select(FileVersion)
        .where(*_of_path(version.org_id, version.bot_id, version.path))
        .order_by(FileVersion.spare, FileVersion.created_at.desc(), FileVersion.id.desc())
        .offset(KEPT_PER_FILE)
    )
    await drop(db, storage, list(too_many), settings)


async def drop(
    db: AsyncSession, storage: OrgStorage | None, versions: Sequence[FileVersion], settings: Settings
) -> None:
    """Remove these versions and their bytes, wherever they can be reached. The caller commits with `commit`, which
    deletes the bytes outside BotDesk."""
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
            db.info.setdefault(_GOING, []).append((storage, key))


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
                .with_for_update(skip_locked=True)  # one that another call is working with right now stays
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
