"""The built-in storage on real Postgres (ADR 0039): the storage itself, two servers writing at
once, and a chat with attachments on a server with no disk and nothing set up."""

import asyncio
import hashlib
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from src.main import create_app
from src.models import Bot, File
from src.services import file_service
from src.services.storage_service import OrgStorage
from src.storage import DatabaseStorage, Limits, StorageError
from src.storage.database import used_bytes
from tests.conftest import Postgres, _empty_database, pg_settings, postgres_url, sign_up
from tests.support.pdf import a_pdf

LIMITS = Limits(file_mb=1, org_mb=1, total_mb=2)


@pytest.fixture
async def database(pg: Postgres) -> AsyncIterator[tuple[AsyncEngine, uuid.UUID]]:
    """An engine of its own, as another server has, and an organization."""
    me = await sign_up(pg.client)
    engine = create_async_engine(pg_settings().sqlalchemy_url)
    yield engine, uuid.UUID(me["organizations"][0]["id"])
    await engine.dispose()


async def test_the_storage_keeps_replaces_and_deletes(database: tuple[AsyncEngine, uuid.UUID]) -> None:
    engine, org_id = database
    data = bytes(range(256)) * 100
    async with AsyncSession(engine) as db:
        storage = DatabaseStorage(db, org_id, LIMITS)
        await storage.check()
        await storage.put("botdesk/a.bin", b"first", content_type="application/octet-stream")
        await storage.put("botdesk/a.bin", data, content_type="application/octet-stream")
        await db.commit()
    async with AsyncSession(engine) as db:
        storage = DatabaseStorage(db, org_id, LIMITS)
        assert await storage.get("botdesk/a.bin") == data
        assert await used_bytes(db, org_id) == len(data)
        with pytest.raises(StorageError, match="isn't there"):
            await DatabaseStorage(db, uuid.uuid4(), LIMITS).get("botdesk/a.bin")
        await storage.delete("botdesk/a.bin")
        await storage.delete("botdesk/a.bin")  # already gone: fine
        await db.commit()
        assert await used_bytes(db, org_id) == 0


async def test_two_servers_cant_both_take_the_last_space(database: tuple[AsyncEngine, uuid.UUID]) -> None:
    engine, org_id = database
    data = b"x" * (700 * 1024)

    async def save(key: str) -> None:
        async with AsyncSession(engine) as db:
            await DatabaseStorage(db, org_id, LIMITS).put(key, data, content_type="text/plain")
            await asyncio.sleep(0.2)  # the other one is writing meanwhile
            await db.commit()

    done = await asyncio.gather(save("botdesk/one"), save("botdesk/two"), return_exceptions=True)

    assert sorted(type(result).__name__ for result in done) == ["NoneType", "StorageError"]
    async with AsyncSession(engine) as db:
        assert await used_bytes(db, org_id) == len(data)


@pytest.fixture
async def diskless() -> AsyncIterator[httpx.AsyncClient]:
    """The app as on Vercel: no disk, nothing set up, bots replying. Not beside `pg`'s app, whose
    worker (with a disk) would take some of its runs."""
    await _empty_database(postgres_url())
    app = create_app(pg_settings(local_files=False))
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client,
    ):
        yield client


async def _run(client: httpx.AsyncClient, org: str, thread: str, body: dict[str, Any]) -> None:
    sent = await client.post(f"{thread}/messages", json=body)
    assert sent.status_code == 201, sent.text
    run_id = sent.json()["runIds"][0]
    for _ in range(200):
        status = (await client.get(f"{org}/runs/{run_id}")).json()["status"]
        if status in ("succeeded", "failed"):
            assert status == "succeeded"
            return
        await asyncio.sleep(0.05)
    raise AssertionError("the run never finished")


async def test_attach_a_photo_and_a_pdf_the_bot_reads_it_and_saves_a_report(diskless: httpx.AsyncClient) -> None:
    client = diskless
    me = await sign_up(client, email="sara@acme.dev")
    org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
    bot = (await client.post(f"{org}/bots", json={"name": "Scout"})).json()
    thread = f"{org}/threads/{(await client.post(f'{org}/threads/dm', json={'botId': bot['id']})).json()['id']}"

    attached = []
    for name, data, kind in (
        ("photo.png", b"\x89PNG\r\n\x1a\n", "image/png"),
        ("q3.pdf", a_pdf("Revenue rose"), "application/pdf"),
    ):
        response = await client.post(
            f"{org}/files", data={"botId": bot["id"], "keepBoth": "true"}, files={"file": (name, data, kind)}
        )
        assert response.status_code == 201, response.text
        attached.append(response.json()["id"])

    await _run(client, org, thread, {"text": "/tool files.read path=q3.pdf", "attachments": attached})
    events = (await client.get(f"{thread}/events", params={"follow": False}, headers={"Last-Event-ID": "0"})).text
    assert "Revenue rose" in events

    await _run(client, org, thread, {"text": '/tool files.save path=report.md text="All good."'})
    files = (await client.get(f"{org}/files", params={"botId": bot["id"]})).json()
    report = next(file for file in files if file["path"] == "report.md")
    opened = await client.get(f"{org}/files/{report['id']}/content")
    assert (opened.text, opened.headers["content-type"]) == ("All good.", "text/markdown; charset=utf-8")
    assert opened.headers["content-disposition"] == "inline; filename*=UTF-8''report.md"

    await sign_up(client, email="eve@globex.dev")  # now signed in as Eve
    assert (await client.get(f"{org}/files/{report['id']}/content")).status_code == 404


async def test_an_upload_during_a_bots_removal_leaves_no_bytes(diskless: httpx.AsyncClient) -> None:
    me = await sign_up(diskless, email="sara@acme.dev")
    org_id = uuid.UUID(me["organizations"][0]["id"])
    org = f"/api/v1/orgs/{org_id}"
    bot_id = (await diskless.post(f"{org}/bots", json={"name": "Scout"})).json()["id"]
    engine = create_async_engine(pg_settings().sqlalchemy_url)
    try:
        async with AsyncSession(engine) as db:
            # An upload as far as its commit: the bytes and the row are written, nobody sees them yet.
            await DatabaseStorage(db, org_id, LIMITS).put("botdesk/scout/late.txt", b"late", content_type="text/plain")
            db.add(
                File(
                    org_id=org_id,
                    bot_id=uuid.UUID(bot_id),
                    path="late.txt",
                    storage_key="botdesk/scout/late.txt",
                    storage="database",
                    content_type="text/plain",
                    size_bytes=4,
                    sha256="0" * 64,
                )
            )
            await db.flush()
            removing = asyncio.create_task(diskless.delete(f"{org}/bots/{bot_id}"))
            await asyncio.sleep(1)
            await db.commit()
            assert (await removing).status_code == 204
        async with AsyncSession(engine) as db:
            assert await used_bytes(db, org_id) == 0
    finally:
        await engine.dispose()


async def test_the_table_on_disk_has_a_ceiling_every_process_sees(database: tuple[AsyncEngine, uuid.UUID]) -> None:
    engine, org_id = database
    async with AsyncSession(engine) as db:
        limits = Limits(file_mb=1, org_mb=1, total_mb=2, table_mb=0)
        with pytest.raises(StorageError, match="storage is full"):
            await DatabaseStorage(db, org_id, limits).put("botdesk/a", b"a", content_type="text/plain")


async def test_replacing_a_file_while_its_bot_is_removed_doesnt_deadlock(diskless: httpx.AsyncClient) -> None:
    me = await sign_up(diskless, email="sara@acme.dev")
    org_id = uuid.UUID(me["organizations"][0]["id"])
    org = f"/api/v1/orgs/{org_id}"
    bot_id = (await diskless.post(f"{org}/bots", json={"name": "Scout"})).json()["id"]
    await diskless.post(f"{org}/files", data={"botId": bot_id}, files={"file": ("a.txt", b"old", "text/plain")})
    engine = create_async_engine(pg_settings().sqlalchemy_url)
    removing: list[asyncio.Task[httpx.Response]] = []

    class RemovedMeanwhile(DatabaseStorage):
        """Its bot is being removed, and that waits for this save, when the bytes are written."""

        async def put(self, key: str, data: bytes, *, content_type: str) -> None:
            removing.append(asyncio.create_task(diskless.delete(f"{org}/bots/{bot_id}")))
            await _someone_waits(engine)
            await super().put(key, data, content_type=content_type)

    try:
        async with AsyncSession(engine) as db:
            await file_service.save(
                db,
                OrgStorage(RemovedMeanwhile(db, org_id, LIMITS), "database"),
                org_id=org_id,
                bot=await db.get_one(Bot, uuid.UUID(bot_id)),
                path="a.txt",
                data=b"newer",
                content_type="text/plain",
                settings=pg_settings(local_files=False),
            )
            await db.commit()
        assert (await removing[0]).status_code == 204
        async with AsyncSession(engine) as db:
            assert await used_bytes(db, org_id) == 0
    finally:
        await engine.dispose()


async def _someone_waits(engine: AsyncEngine) -> None:
    """Until one of the database's sessions waits for a lock another one holds."""
    async with engine.connect() as watching:
        for _ in range(400):
            if await watching.scalar(text("SELECT count(*) FROM pg_locks WHERE NOT granted")):
                return
            await asyncio.sleep(0.05)
    raise AssertionError("Nobody waits for the save.")


async def test_two_changes_at_the_same_moment_are_never_lost(diskless: httpx.AsyncClient) -> None:
    """Both read the file, then both write: the second finds it changed, and says so instead of undoing it."""
    me = await sign_up(diskless, email="sara@acme.dev")
    org_id = uuid.UUID(me["organizations"][0]["id"])
    org = f"/api/v1/orgs/{org_id}"
    bot_id = (await diskless.post(f"{org}/bots", json={"name": "Scout"})).json()["id"]
    await diskless.post(f"{org}/files", data={"botId": bot_id}, files={"file": ("a.txt", b"one two", "text/plain")})
    engine = create_async_engine(pg_settings().sqlalchemy_url)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    read = hashlib.sha256(b"one two").hexdigest()

    async def change(text: str) -> None:
        async with sessions() as db:
            await file_service.save(
                db,
                OrgStorage(DatabaseStorage(db, org_id, LIMITS), "database"),
                org_id=org_id,
                bot=await db.get_one(Bot, uuid.UUID(bot_id)),
                path="a.txt",
                data=text.encode(),
                content_type="text/plain",
                settings=pg_settings(local_files=False),
                instead_of=read,
            )
            await asyncio.sleep(0.2)  # the other one is writing meanwhile
            await db.commit()

    try:
        done = await asyncio.gather(change("ONE two"), change("one TWO"), return_exceptions=True)
        assert sorted(type(result).__name__ for result in done) == ["Conflict", "NoneType"]
        kept = "ONE two" if done[0] is None else "one TWO"
        async with sessions() as db:
            assert await DatabaseStorage(db, org_id, LIMITS).get("botdesk/scout/a.txt") == kept.encode()
    finally:
        await engine.dispose()
