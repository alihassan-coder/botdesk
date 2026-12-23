"""The built-in storage (ADR 0039): file bytes in BotDesk's own database, for a server with no disk
that lasts. One row a file, within small limits.

Unlike the other storages it works inside the caller's transaction, so a file's bytes and its row in
`files` are saved or removed together: the caller commits. The bytes are only loaded by `get`.
"""

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, delete, func, not_, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.rate_limit import Limit, RateLimiter
from src.models import FileBlob
from src.storage.base import StorageError, check_key, round_trip

MB = 1024 * 1024
# What files held before a bot replaced them (`services/file_history.py`), in every storage. It makes room for
# files, never the other way round, so it doesn't count when a file wants a place.
HISTORY = "botdesk/_replaced/"
_HOUR = 60 * 60
# Writes are counted in quarter megabytes (at least one a file): replacing a file over and over
# leaves dead copies in Postgres that no quota sees.
_WRITE_UNIT = MB // 4
# Per process, like the API's other limits (`core/rate_limit.py`).
_writes = RateLimiter()
_OWN_STORAGE = "an owner or admin can add your own storage in Settings \u2192 Computers."
_SERVER_FULL = (
    f"This server's built-in file storage is full, so this can't be saved here. To keep saving files, {_OWN_STORAGE}"
)


@dataclass(frozen=True)
class Limits:
    file_mb: int
    org_mb: int
    total_mb: int  # every organization on this server together
    hourly_mb: int = 200  # written by one organization, replacements included
    table_mb: int = 600  # the table on disk, dead copies and all: a ceiling every process sees


class DatabaseStorage:
    def __init__(self, db: AsyncSession, org_id: uuid.UUID, limits: Limits) -> None:
        self._db = db
        self._org_id = org_id
        self._limits = limits

    def __repr__(self) -> str:
        return f"DatabaseStorage({self._org_id})"

    async def put(self, key: str, data: bytes, *, content_type: str) -> None:
        check_key(key)
        self._check_file_size(len(data))
        await take_turns(self._db)
        if await _table_bytes(self._db) > self._limits.table_mb * MB:
            raise StorageError(_SERVER_FULL)
        await self.check_room(len(data), replacing=key)
        self._count_write(len(data))
        blob = await self._db.get(FileBlob, (self._org_id, key))
        if blob is None:
            blob = FileBlob(org_id=self._org_id, storage_key=key)
            self._db.add(blob)
        blob.data, blob.size_bytes = data, len(data)
        await self._db.flush()

    async def check_room(self, size: int, *, replacing: str | None = None) -> None:
        """`StorageError` when a file this big has no place, not counting the one it replaces.
        Callers ask before reading a file into memory; `put` asks again, holding the lock."""
        self._check_file_size(size)
        limits = self._limits
        others = and_(_NOT_HISTORY, not_(self._this(replacing)) if replacing else true())
        if await self._sum(FileBlob.org_id == self._org_id, others) + size > limits.org_mb * MB:
            raise StorageError(
                f"This organization has used its {limits.org_mb} MB of built-in file storage. "
                f"Delete some files, or {_OWN_STORAGE}"
            )
        if await self._sum(others) + size > limits.total_mb * MB:
            raise StorageError(_SERVER_FULL)

    def _check_file_size(self, size: int) -> None:
        if size > self._limits.file_mb * MB:
            raise StorageError(
                f"That file is too big: files here can be up to {self._limits.file_mb} MB. Choose a smaller one."
            )

    def _count_write(self, size: int) -> None:
        hourly = self._limits.hourly_mb
        limit = Limit(hits=hourly * MB // _WRITE_UNIT, seconds=_HOUR)
        cost = max(1, math.ceil(size / _WRITE_UNIT))
        if wait := _writes.hit((f"file-writes:{self._org_id}", limit), cost=cost):
            raise StorageError(
                f"This organization has saved a lot of files in the last hour (the built-in storage takes "
                f"{hourly} MB an hour, replaced files included). Try again in {math.ceil(wait / 60)} minutes, "
                f"or {_OWN_STORAGE}"
            )

    async def get(self, key: str) -> bytes:
        data = await self._db.scalar(select(FileBlob.data).where(self._this(check_key(key))))
        if data is None:
            raise StorageError("That file isn't there any more.")
        return data

    async def get_many(self, keys: Sequence[str]) -> dict[str, bytes]:
        """The files that are there, in one question."""
        wanted = and_(FileBlob.org_id == self._org_id, FileBlob.storage_key.in_(keys))
        rows = await self._db.execute(select(FileBlob.storage_key, FileBlob.data).where(wanted))
        return {key: data for key, data in rows}

    async def delete(self, key: str) -> None:
        await self._db.execute(delete(FileBlob).where(self._this(check_key(key))))

    async def keeps_history(self) -> bool:
        """Whether the table has space to keep replaced bytes: near its ceiling it hasn't, as what is deleted
        only makes room again later."""
        return await _table_bytes(self._db) < self._limits.table_mb * MB * 3 // 4

    async def move(self, key: str, new_key: str) -> bool:
        """The same bytes under another key, without copying them. False: there are none."""
        blob = await self._db.get(FileBlob, (self._org_id, check_key(key)))
        if blob is None:
            return False
        blob.storage_key = check_key(new_key)
        await self._db.flush()
        return True

    async def check(self) -> None:
        await round_trip(self)

    def _this(self, key: str) -> ColumnElement[bool]:
        return and_(FileBlob.org_id == self._org_id, FileBlob.storage_key == key)

    async def _sum(self, *where: ColumnElement[bool]) -> int:
        return await _bytes(self._db, *where)


_NOT_HISTORY = not_(FileBlob.storage_key.startswith(HISTORY, autoescape=True))


async def take_turns(db: AsyncSession) -> None:
    """One writer at a time until commit, on every server, so two can't both fill the last free
    space. SQLite already writes one at a time. Saving a file and removing a bot both take it before
    they lock any row: a file of that bot being replaced then finishes first instead of deadlocking."""
    if db.get_bind().dialect.name == "postgresql":
        await db.execute(select(func.pg_advisory_xact_lock(func.hashtext("botdesk:file_blobs"))))


async def server_full(db: AsyncSession, limits: Limits) -> bool:
    """No room left on this server, whoever asks: under a megabyte free, or the table too big."""
    total = await _bytes(db, _NOT_HISTORY)
    return total > (limits.total_mb - 1) * MB or await _table_bytes(db) > limits.table_mb * MB


async def bytes_over(db: AsyncSession, org_id: uuid.UUID, limits: Limits) -> tuple[int, int]:
    """How much more there is than the organization may have, and than the server has room for, with what was
    replaced included."""
    own, everyone = await _bytes(db, FileBlob.org_id == org_id), await _bytes(db)
    return own - limits.org_mb * MB, everyone - limits.total_mb * MB


async def _table_bytes(db: AsyncSession) -> int:
    if db.get_bind().dialect.name != "postgresql":
        return 0
    return int(await db.scalar(select(func.pg_total_relation_size("file_blobs"))) or 0)


async def used_bytes(db: AsyncSession, org_id: uuid.UUID) -> int:
    return await _bytes(db, FileBlob.org_id == org_id)


async def _bytes(db: AsyncSession, *where: ColumnElement[bool]) -> int:
    total = await db.scalar(select(func.coalesce(func.sum(FileBlob.size_bytes), 0)).where(*where))
    return int(total or 0)
