"""Bots' files (ADR 0017 §3): where each one goes, the rules for paths and sizes, and the `files`
table that lists them. The bytes go to the organization's storage (`storage_service`).

A bot's files live in `botdesk/<bot handle>/`, shared ones in `botdesk/_shared/` (handles only
hold a-z, 0-9 and "-", so `_shared` can't be a bot's). Both people (uploads) and bots (the
`files` tools) save through `save`, so the rules are the same for both. What a bot replaces is
kept for a while, so a person can undo it (`file_undo`, `file_history`).
"""

import asyncio
import hashlib
import logging
import mimetypes
import re
import uuid
from collections.abc import Sequence
from pathlib import PurePosixPath

from sqlalchemy import delete as delete_rows
from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src import office
from src.core.config import Settings
from src.core.errors import AppError, BadRequest, Conflict, NotFound
from src.models import Bot, File, FileBlob, FileVersion, Thread
from src.schemas.file import FileOut
from src.services import file_history, storage_service
from src.services.credential_vault import CredentialVault
from src.services.storage_service import DATABASE, LOCAL, ROOT, OrgStorage
from src.storage import FileStorage, StorageError
from src.storage.database import take_turns

logger = logging.getLogger(__name__)

SHARED = "_shared"
MAX_PATH = 300
MAX_DEPTH = 6
# Text a bot can read: the first this many characters.
MAX_TEXT_CHARS = 50_000
# Characters no part of a path may hold (Windows refuses them, and they confuse people anyway).
_BAD_PART = re.compile(r'[\x00-\x1f<>:"|?*\\]')

BAD_PATH = (
    "That isn't a usable file path. Use folders and a name like reports/march.csv: "
    'no leading /, no .. and none of < > : " | ? * \\.'
)
NOT_FOUND = "File not found."
ELSEWHERE = "This file is in storage the organization no longer uses, so it can't be opened."
CHANGED_MEANWHILE = "Someone else changed or deleted this file at the same moment, so nothing was changed."
SAVED_MEANWHILE = "Someone saved a file at this path at the same moment. Try again."
NOT_ATTACHABLE_DM = "Attach this bot's own files, or shared ones."
NOT_ATTACHABLE_GROUP = "In a group, attach shared files: every bot here can read those."
MAX_CONTENT_TYPE = 120
MAX_COPIES = 99
LOADED_TOGETHER = 8  # files asked of a storage outside at the same time


class NotStored(BadRequest):
    """The storage didn't say it wrote or deleted the bytes. It may have: only its answer can be lost."""


def clean_path(path: str) -> str:
    """`reports/march.csv`, or `BadRequest`. The same rules for people and bots."""
    path = path.strip()
    parts = path.split("/")
    if not path or len(path) > MAX_PATH or len(parts) > MAX_DEPTH:
        raise BadRequest(BAD_PATH)
    for part in parts:
        if part in ("", ".", "..") or part != part.strip() or part.endswith(".") or _BAD_PART.search(part):
            raise BadRequest(BAD_PATH)
    return path


def folder_of(bot: Bot | None) -> str:
    return f"{ROOT}/{bot.handle if bot else SHARED}"


def content_type_of(path: str, given: str | None = None) -> str:
    """By the name, for a kind whose type browsers and servers get wrong (`_BY_NAME`); then the type people's
    browsers said, if it's a plain `type/subtype`; else guessed from the name."""
    if known := _BY_NAME.get(PurePosixPath(path).suffix.lower()):
        return known
    given = (given or "").split(";", 1)[0].strip().lower()
    plain = len(given) <= MAX_CONTENT_TYPE and _TYPE.fullmatch(given)
    if given and given != "application/octet-stream" and plain:
        return given
    guessed, _ = mimetypes.guess_type(path)
    return guessed or "application/octet-stream"


# A computer without Office knows no type for its files, and one with Excel calls a CSV file an Excel file.
_BY_NAME = {**office.KINDS, ".csv": "text/csv"}
_TYPE = re.compile(r"[a-z0-9][a-z0-9.+_-]*/[a-z0-9][a-z0-9.+_-]*")


def view_of(file: File, storage: OrgStorage | None) -> FileOut:
    """`storage`: the organization's storage now (None when it can't be opened), for `available`."""
    folder = file.storage_key.removesuffix(f"/{file.path}")
    return FileOut(
        id=file.id,
        bot_id=file.bot_id,
        path=file.path,
        folder=folder,
        content_type=file.content_type,
        size_bytes=file.size_bytes,
        # The built-in storage is BotDesk's own database: openable whatever is chosen now.
        available=file.storage == DATABASE or (storage is not None and storage.name == file.storage),
        created_at=file.created_at,
        updated_at=file.updated_at,
    )


async def list_files(db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID | None) -> list[File]:
    """A bot's files (or the shared ones when `bot_id` is None), by path."""
    owner = File.bot_id == bot_id if bot_id else File.bot_id.is_(None)
    return list((await db.scalars(select(File).where(File.org_id == org_id, owner).order_by(File.path))).all())


async def get_file(db: AsyncSession, org_id: uuid.UUID, file_id: uuid.UUID) -> File:
    file = await db.get(File, file_id)
    if file is None or file.org_id != org_id:
        raise NotFound(NOT_FOUND)
    return file


async def attachable(db: AsyncSession, org_id: uuid.UUID, thread: Thread, ids: list[uuid.UUID]) -> list[File]:
    """The files a message in this chat may carry, in the order given. In a bot's DM: its own
    files and shared ones; in a group: shared ones only (a bot's own folder isn't the group's)."""
    if not ids:
        return []
    found = {file.id: file for file in await db.scalars(select(File).where(File.org_id == org_id, File.id.in_(ids)))}
    files = [found[file_id] for file_id in dict.fromkeys(ids) if file_id in found]
    if len(files) != len(set(ids)):
        raise NotFound(NOT_FOUND)
    allowed = {None, thread.bot_id} if thread.kind == "dm" else {None}
    if any(file.bot_id not in allowed for file in files):
        raise BadRequest(NOT_ATTACHABLE_DM if thread.kind == "dm" else NOT_ATTACHABLE_GROUP)
    return files


async def find_by_path(
    db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID | None, path: str, *, to_write: bool = False
) -> File | None:
    """`to_write`: as it is now, and nobody else writes it until this transaction ends (Postgres)."""
    owner = File.bot_id == bot_id if bot_id else File.bot_id.is_(None)
    query = select(File).where(File.org_id == org_id, owner, File.path == path)
    if to_write:
        query = query.with_for_update().execution_options(populate_existing=True)
    return await db.scalar(query)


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
    run_id: uuid.UUID | None = None,
    user_id: uuid.UUID | None = None,
    keep_both: bool = False,
    instead_of: str | None = None,
    file_id: uuid.UUID | None = None,
) -> File:
    """Write the file to storage and record it. Saving a path again replaces the file (same row,
    same place in storage), unless `keep_both`: then the new one gets a free name next to it
    ("q3 (2).pdf"), as files attached in chat must never change after they're sent. `instead_of`: only
    if the file there is still the one with this SHA-256. `file_id`: the id a new file gets (one that comes
    back after it was deleted keeps its own). The caller commits, or rolls back when this raises."""
    path = clean_path(path)
    _check_size(len(data), settings)
    bot_id = bot.id if bot else None
    if storage.name == DATABASE:
        await take_turns(db)  # before the file's row is locked, as when its bot is removed
    file = await find_by_path(db, org_id, bot_id, path, to_write=not keep_both)
    if instead_of is not None and (file is None or file.sha256 != instead_of):
        raise Conflict(CHANGED_MEANWHILE)
    if file is not None and keep_both:
        path, file = await _free_path(db, org_id, bot_id, path), None
    replacing = file is not None and file.storage == storage.name
    if storage.name == LOCAL:
        await _check_quota(db, org_id, len(data) - (file.size_bytes if file and replacing else 0), settings)

    # Replacing a file keeps its place, unless it was in storage the organization left.
    key = file.storage_key if file and replacing else await free_key(db, org_id, storage, bot, path)
    kind = content_type_of(path, content_type)
    held = {
        "storage_key": key,
        "storage": storage.name,
        "content_type": kind,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "run_id": run_id,
        "user_id": user_id,
    }
    if file is None:
        file = await _new_file(db, File(id=file_id or uuid.uuid4(), org_id=org_id, bot_id=bot_id, path=path, **held))
    try:
        await storage.files.put(key, data, content_type=kind)
    except StorageError as error:
        raise NotStored(str(error)) from None
    if file.storage == DATABASE and storage.name != DATABASE:  # moved on: free its space
        await storage_service.database_storage(db, org_id, settings).delete(file.storage_key)
    for name, value in held.items():
        setattr(file, name, value)
    await db.flush()
    await file_history.make_room(db, storage, org_id, settings)
    return file


async def _new_file(db: AsyncSession, file: File) -> File:
    """Listed before its bytes are written: of two people who save a new file at one path at the same moment, the
    second waits here for the first, and is refused before anything is written over the first one's."""
    db.add(file)
    try:
        await db.flush()
    except IntegrityError:
        raise BadRequest(SAVED_MEANWHILE) from None
    return file


async def _free_path(db: AsyncSession, org_id: uuid.UUID, bot_id: uuid.UUID | None, path: str) -> str:
    """`q3.pdf` → the first of `q3 (2).pdf`, `q3 (3).pdf`… that no file has yet."""
    folder, _, name = path.rpartition("/")
    stem, dot, extension = name.rpartition(".") if "." in name.strip(".") else (name, "", "")
    for number in range(2, MAX_COPIES + 2):
        candidate = f"{folder + '/' if folder else ''}{stem} ({number}){dot}{extension}"
        if await find_by_path(db, org_id, bot_id, candidate) is None:
            return clean_path(candidate)
    raise BadRequest(f"There are already {MAX_COPIES} files called {name} here. Delete some, or use another name.")


async def free_key(db: AsyncSession, org_id: uuid.UUID, storage: OrgStorage, bot: Bot | None, path: str) -> str:
    """`botdesk/<handle>/<path>`, unless another file already lives there: a handle can belong to
    another bot later (renamed or removed bots free theirs), and its files keep their keys. Then
    the bot's folder gets its id: `botdesk/<handle>-<first 8 of its id>/<path>`."""
    key = f"{folder_of(bot)}/{path}"
    taken = await db.scalar(
        select(File.id).where(File.org_id == org_id, File.storage == storage.name, File.storage_key == key).limit(1)
    )
    if taken is None or bot is None:
        return key
    return f"{ROOT}/{bot.handle}-{str(bot.id)[:8]}/{path}"


def _holder(db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings) -> FileStorage | None:
    """Where this file's bytes can be reached: the organization's storage now, if that's where it
    was saved, or the database, which stays reachable after a switch. None: neither."""
    if storage is not None and storage.name == file.storage:
        return storage.files
    if file.storage == DATABASE:
        return storage_service.database_storage(db, file.org_id, settings)
    return None


async def remove_orphaned_bytes(db: AsyncSession, org_id: uuid.UUID) -> None:
    """Delete the organization's built-in bytes that no file or kept version points to any more: a removed bot's
    (in the same transaction as its rows, also one uploaded while it was being removed), and any
    left by a server of an older version. The caller flushes its deletes first, and commits."""
    listed = exists().where(File.org_id == org_id, File.storage == DATABASE, File.storage_key == FileBlob.storage_key)
    kept = exists().where(
        FileVersion.org_id == org_id, FileVersion.storage == DATABASE, FileVersion.storage_key == FileBlob.storage_key
    )
    await db.execute(delete_rows(FileBlob).where(FileBlob.org_id == org_id, ~listed, ~kept))


async def remove_bytes(
    db: AsyncSession,
    files: Sequence[File | FileVersion],
    org_id: uuid.UUID,
    *,
    settings: Settings,
    vault: CredentialVault,
) -> None:
    """After their rows are gone (a bot removed): delete the files from the organization's storage
    where it still holds them (the built-in storage's went with the rows, `remove_orphaned_bytes`).
    Best effort: a failure is logged, never raised."""
    outside = [file for file in files if file.storage != DATABASE]
    if not outside:
        return
    try:
        row = await storage_service.find(db, org_id)
        storage = await storage_service.open_storage(row, org_id, settings, vault, db=db)
    except AppError:
        return
    for file in outside:
        if file.storage != storage.name:
            continue
        try:
            await storage.files.delete(file.storage_key)
        except StorageError:
            logger.warning("Couldn't delete %s from storage %s", file.storage_key, storage.name)


async def read(db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings) -> bytes:
    holder = _holder(db, storage, file, settings)
    if holder is None:
        raise BadRequest(ELSEWHERE)
    try:
        return await holder.get(file.storage_key)
    except StorageError as error:
        raise BadRequest(str(error)) from None


async def load(db: AsyncSession, file: File, *, settings: Settings, vault: CredentialVault) -> bytes:
    """The file's bytes. Closes `db`: the connection goes back before a slow read from the network,
    and before the bytes are sent or worked on."""
    storage = None
    if file.storage != DATABASE:  # only then: a broken bucket mustn't hide built-in files
        row = await storage_service.find(db, file.org_id)
        storage = await storage_service.open_storage(row, file.org_id, settings, vault, db=db)
        await db.close()
    data = await read(db, storage, file, settings)
    await db.close()
    return data


async def load_many(
    db: AsyncSession, org_id: uuid.UUID, files: Sequence[File], *, settings: Settings, vault: CredentialVault
) -> dict[uuid.UUID, bytes]:
    """The bytes of the files that can be reached, by file id. Closes `db` before it asks a storage outside."""
    keys = {file.storage_key: file.id for file in files if file.storage == DATABASE}
    built_in = await storage_service.database_storage(db, org_id, settings).get_many(list(keys)) if keys else {}
    loaded = {keys[key]: data for key, data in built_in.items()}
    outside = [file for file in files if file.storage != DATABASE]
    if not outside:
        return loaded
    row = await storage_service.find(db, org_id)
    storage = await storage_service.open_storage(row, org_id, settings, vault, db=db)
    await db.close()
    turns = asyncio.Semaphore(LOADED_TOGETHER)

    async def load_one(file: File) -> None:
        async with turns:
            try:
                loaded[file.id] = await storage.files.get(file.storage_key)
            except StorageError:
                logger.info("Couldn't read %s from storage %s", file.storage_key, storage.name)

    await asyncio.gather(*(load_one(file) for file in outside if file.storage == storage.name))
    return loaded


async def check_room(
    db: AsyncSession,
    storage: OrgStorage,
    *,
    org_id: uuid.UUID,
    bot_id: uuid.UUID | None = None,
    path: str | None = None,
    size: int = 1,
    settings: Settings,
) -> None:
    """Refuse, before its bytes are read, a file the built-in storage has no place for. `path`: the
    file it would replace. Other storages say so when they're written to."""
    if storage.name != DATABASE:
        return
    old = await find_by_path(db, org_id, bot_id, path.strip()) if path else None
    replacing = old.storage_key if old and old.storage == DATABASE else None
    try:
        await storage_service.database_storage(db, org_id, settings).check_room(size, replacing=replacing)
    except StorageError as error:
        raise BadRequest(str(error)) from None


async def delete(db: AsyncSession, storage: OrgStorage | None, file: File, settings: Settings) -> None:
    """Remove it from the list, and from storage when it can be reached. What it held before a bot replaced it
    stays for its 30 days, so a person who deletes what the bot wrote can still get their own back with Undo. The
    caller commits."""
    holder, key = _holder(db, storage, file, settings), file.storage_key
    await db.delete(file)
    await db.flush()  # the list first, its bytes after, as `save` does: two of them never wait for each other
    if holder:
        try:
            await holder.delete(key)
        except StorageError as error:
            raise NotStored(str(error)) from None


def _check_size(size: int, settings: Settings) -> None:
    if size > settings.file_max_mb * 1024 * 1024:
        raise BadRequest(f"That file is too big: files can be up to {settings.file_max_mb} MB.")


async def _check_quota(db: AsyncSession, org_id: uuid.UUID, growth: int, settings: Settings) -> None:
    used = await db.scalar(
        select(func.coalesce(func.sum(File.size_bytes), 0)).where(File.org_id == org_id, File.storage == LOCAL)
    )
    if (used or 0) + growth > settings.local_files_quota_mb * 1024 * 1024:
        raise BadRequest(
            f"This organization has used its {settings.local_files_quota_mb} MB of files on this server. "
            "Delete some, or choose your own storage in Settings → Computers."
        )
