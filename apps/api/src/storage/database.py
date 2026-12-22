"""The built-in storage (ADR 0039): file bytes in BotDesk's own database, for a server with no disk
that lasts. One row a file, within small limits.

Unlike the other storages it works inside the caller's transaction, so a file's bytes and its row in
`files` are saved or removed together: the caller commits. The bytes are only loaded by `get`.
"""

import uuid
from dataclasses import dataclass

from sqlalchemy import ColumnElement, and_, delete, func, not_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import FileBlob
from src.storage.base import StorageError, check_key, round_trip

MB = 1024 * 1024
_OWN_STORAGE = "add your own storage in Settings \u2192 Computers."


@dataclass(frozen=True)
class Limits:
    file_mb: int
    org_mb: int
    total_mb: int  # every organization on this server together


class DatabaseStorage:
    def __init__(self, db: AsyncSession, org_id: uuid.UUID, limits: Limits) -> None:
        self._db = db
        self._org_id = org_id
        self._limits = limits

    def __repr__(self) -> str:
        return f"DatabaseStorage({self._org_id})"

    async def put(self, key: str, data: bytes, *, content_type: str) -> None:
        check_key(key)
        limits = self._limits
        if len(data) > limits.file_mb * MB:
            raise StorageError(
                f"That file is too big for the built-in storage: files can be up to {limits.file_mb} MB. "
                f"For bigger ones, {_OWN_STORAGE}"
            )
        await self._take_turns()
        others = not_(self._this(key))
        if await self._sum(FileBlob.org_id == self._org_id, others) + len(data) > limits.org_mb * MB:
            raise StorageError(
                f"This organization has used its {limits.org_mb} MB of built-in file storage. "
                f"Delete some files, or {_OWN_STORAGE}"
            )
        if await self._sum(others) + len(data) > limits.total_mb * MB:
            raise StorageError(f"This server's built-in file storage is full. Delete some files, or {_OWN_STORAGE}")
        blob = await self._db.get(FileBlob, (self._org_id, key))
        if blob is None:
            blob = FileBlob(org_id=self._org_id, storage_key=key)
            self._db.add(blob)
        blob.data, blob.size_bytes = data, len(data)
        await self._db.flush()

    async def get(self, key: str) -> bytes:
        data = await self._db.scalar(select(FileBlob.data).where(self._this(check_key(key))))
        if data is None:
            raise StorageError("That file isn't there any more.")
        return data

    async def delete(self, key: str) -> None:
        await self._db.execute(delete(FileBlob).where(self._this(check_key(key))))

    async def check(self) -> None:
        await round_trip(self)

    def _this(self, key: str) -> ColumnElement[bool]:
        return and_(FileBlob.org_id == self._org_id, FileBlob.storage_key == key)

    async def _sum(self, *where: ColumnElement[bool]) -> int:
        total = await self._db.scalar(select(func.coalesce(func.sum(FileBlob.size_bytes), 0)).where(*where))
        return int(total or 0)

    async def _take_turns(self) -> None:
        """One writer at a time until commit, on every server, so two can't both fill the last
        free space. SQLite already writes one at a time."""
        if self._db.get_bind().dialect.name == "postgresql":
            await self._db.execute(select(func.pg_advisory_xact_lock(func.hashtext("botdesk:file_blobs"))))


async def used_bytes(db: AsyncSession, org_id: uuid.UUID) -> int:
    total = await db.scalar(select(func.coalesce(func.sum(FileBlob.size_bytes), 0)).where(FileBlob.org_id == org_id))
    return int(total or 0)
