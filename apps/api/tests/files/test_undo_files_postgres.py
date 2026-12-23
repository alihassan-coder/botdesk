"""What bots replaced (ADR 0051) in the built-in storage on real Postgres: bots and a person at the same file at
once lose nothing, wait for each other in one order, and leave no bytes nobody lists."""

import asyncio
import contextlib
import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from datetime import timedelta

import pytest
from botdesk_plugin_sdk import ToolContext, ToolResult
from sqlalchemy import func, select, update

from src.core.config import Settings
from src.core.database import utcnow
from src.models import Bot, File, FileBlob, FileVersion
from src.services import file_history, file_service, storage_service
from src.services.credential_vault import CredentialVault
from src.services.file_tools import FileTools, ToolFailed
from src.services.storage_service import DATABASE, OrgStorage
from tests.conftest import Postgres, pg_settings
from tests.files.test_undo_files import _in
from tests.files.test_undo_interrupted import Bucket
from tests.runs.test_runs_postgres import _send
from tests.tools.test_approvals_postgres import _chat


@dataclass
class Shelf:
    pg: Postgres
    settings: Settings
    tools: FileTools
    ctx: ToolContext

    def call(self) -> ToolContext:
        """Each call is one of its own."""
        call_id = uuid.uuid4().hex
        return replace(self.ctx, tool_call_id=call_id, idempotency_key=call_id)

    async def save(self, text: str, path: str = "plan.md") -> ToolResult:
        return await self.tools.save(self.call(), path=path, text=text, shared=False)

    async def undo(self, result: ToolResult, path: str = "plan.md") -> bool:
        return (await self.tools.undo(self.call(), path=path, shared=False, result=result)).undone

    async def delete(self, path: str = "plan.md") -> ToolResult:
        return await self.tools.delete(self.call(), path=path, shared=False)

    async def read(self, path: str = "plan.md") -> str:
        return str((await self.tools.read(self.ctx, path=path, shared=False, start=0))["text"])

    async def delete_as_a_person(self, path: str = "plan.md") -> None:
        async with self.pg.runs.sessionmaker() as db:
            file = await file_service.find_by_path(db, self.ctx.org_id, self.ctx.bot_id, path)
            if file is None:
                return
            built_in = storage_service.database_storage(db, self.ctx.org_id, self.settings)
            await file_service.delete(db, OrgStorage(built_in, DATABASE), file, self.settings)
            await db.commit()

    async def save_as_a_person(self, storage: OrgStorage, text: str, path: str = "plan.md") -> None:
        async with self.pg.runs.sessionmaker() as db:
            await file_service.save(
                db,
                storage,
                org_id=self.ctx.org_id,
                bot=await db.get(Bot, self.ctx.bot_id),
                path=path,
                data=text.encode(),
                content_type="text/markdown",
                settings=self.settings,
            )
            await db.commit()

    async def counts(self) -> tuple[int, int, int]:
        """Files, old versions, and the rows of bytes: always as many as both together."""
        async with self.pg.runs.sessionmaker() as db:
            files, versions, blobs = [
                int(await db.scalar(select(func.count()).select_from(table)) or 0)
                for table in (File, FileVersion, FileBlob)
            ]
        return files, versions, blobs


@pytest.fixture
async def shelf(pg: Postgres) -> AsyncIterator[Shelf]:
    settings = pg_settings(local_files=False)
    org, thread = await _chat(pg.client)
    run_id = await _send(pg.client, thread, "Hi")
    await pg.runs.wait_until_idle()
    run = (await pg.client.get(f"{org}/runs/{run_id}")).json()
    ctx = ToolContext(
        org_id=uuid.UUID(org.rsplit("/", 1)[1]),
        bot_id=uuid.UUID(run["botId"]),
        run_id=uuid.UUID(run_id),
        tool_call_id="call-1",
        idempotency_key="call-1",
        logger=logging.getLogger("test"),
    )
    yield Shelf(pg, settings, FileTools(pg.runs.sessionmaker, settings, CredentialVault.from_settings(settings)), ctx)


async def test_kept_undone_and_gone_after_thirty_days(shelf: Shelf, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_history, "KEPT_PER_FILE", 4)  # the real one takes minutes on a database far away
    results = [await shelf.save(f"day {day}") for day in range(6)]
    assert await shelf.counts() == (1, 4, 5)
    assert await shelf.undo(results[-1]) and await shelf.read() == "day 4"
    deleted = await shelf.delete()
    assert await shelf.undo(deleted) and await shelf.read() == "day 4"
    async with shelf.pg.runs.sessionmaker() as db:
        await db.execute(update(FileVersion).values(created_at=utcnow() - timedelta(days=31)))
        await db.commit()
    assert await shelf.tools.drop_old_versions(utcnow()) == 4
    assert await shelf.counts() == (1, 0, 1)


async def test_an_upload_at_the_moment_an_undo_writes(shelf: Shelf, monkeypatch: pytest.MonkeyPatch) -> None:
    """In a bucket no transaction holds the bytes. Whoever is told "saved" finds their own words there."""
    bucket = Bucket()
    storage = OrgStorage(bucket.storage(), "s3:r2.example.com/files/team")
    monkeypatch.setattr(storage_service, "open_storage", _in(storage.files, storage.name))
    await shelf.save_as_a_person(storage, "Ali's plan")
    deleted = await shelf.delete()
    uploads: list[asyncio.Task[None]] = []

    async def sara_uploads() -> None:
        uploads.append(asyncio.create_task(shelf.save_as_a_person(storage, "Sara's plan")))
        await asyncio.wait(uploads, timeout=5)  # either she's done, or she waits for the undo

    bucket.meanwhile = ("PUT", "/plan.md", sara_uploads)
    with contextlib.suppress(ToolFailed):
        await shelf.undo(deleted)
    (refused,) = await asyncio.gather(*uploads, return_exceptions=True)
    assert await shelf.read() == ("Ali's plan" if refused else "Sara's plan")


async def test_everybody_at_the_same_file_at_once(shelf: Shelf) -> None:
    async def work(n: int) -> None:
        for turn in range(6):
            try:
                result = await shelf.save(f"{n} wrote this in turn {turn}")
                if turn % 3 == 1:
                    await shelf.undo(result)
                elif turn % 3 == 2:
                    await shelf.delete()
            except ToolFailed:  # another one was first
                pass

    async def tidy() -> None:
        for _ in range(6):
            await shelf.delete_as_a_person()
            await asyncio.sleep(0.02)

    await asyncio.wait_for(asyncio.gather(work(1), work(2), work(3), tidy()), 60)
    files, versions, blobs = await shelf.counts()
    assert files + versions == blobs and versions <= file_history.KEPT_PER_FILE
