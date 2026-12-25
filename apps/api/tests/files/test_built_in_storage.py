"""The built-in storage (ADR 0039): on a server without a lasting disk (`LOCAL_FILES=false`), files
work with nothing to set up, within small limits."""

import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import NotDone, ToolContext
from fastapi import FastAPI
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from src.api.bodies import pieces
from src.api.v1.routes import files as files_routes
from src.core.errors import BadRequest
from src.models import FileBlob
from src.services import file_service, storage_service
from src.services.browser_tools import BrowserTools
from src.services.file_tools import FileTools
from src.storage.cloudinary import CloudinaryStorage
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up
from tests.files.test_storage_cloudinary import SECRET, FakeCloudinary
from tests.support.pdf import a_pdf

SETTINGS = TEST_SETTINGS.model_copy(
    update={"local_files": False, "database_file_max_mb": 1, "database_files_quota_mb": 2, "database_files_total_mb": 3}
)
KB = 1024


@dataclass
class Diskless:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: dict[str, Any]

    async def upload(
        self, name: str, data: bytes, content_type: str = "text/plain", *, org: str | None = None, shared: bool = False
    ) -> httpx.Response:
        form = {} if shared or org else {"botId": self.bot["id"]}
        return await self.client.post(f"{org or self.org}/files", data=form, files={"file": (name, data, content_type)})

    async def storage(self) -> dict[str, Any]:
        view: dict[str, Any] = (await self.client.get(f"{self.org}/storage")).json()
        return view

    async def kept(self) -> int:
        """Bytes in the database, everyone's."""
        async with self.app.state.sessionmaker() as db:
            return int(await db.scalar(select(func.coalesce(func.sum(FileBlob.size_bytes), 0))) or 0)


async def _org_with_bot(client: httpx.AsyncClient, email: str) -> tuple[str, dict[str, Any]]:
    me = await sign_up(client, email=email)
    org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
    bot = (await client.post(f"{org}/bots", json={"name": "Inbox Manager"})).json()
    return org, bot


@pytest.fixture
async def diskless() -> AsyncIterator[Diskless]:
    async with api_client(SETTINGS, FakeProviders()) as (app, client):
        org, bot = await _org_with_bot(client, "ali@acme.dev")
        yield Diskless(app, client, org, bot)


async def test_files_work_with_nothing_set_up(diskless: Diskless) -> None:
    view = await diskless.storage()
    assert (view["provider"], view["localAvailable"]) == ("database", False)
    assert view["builtIn"] == {"usedBytes": 0, "quotaBytes": 2 * KB * KB, "fileMaxBytes": KB * KB, "serverFull": False}

    report = a_pdf("Quarterly numbers")
    saved = await diskless.upload("Q3 report.pdf", report, "application/pdf")
    assert saved.status_code == 201, saved.text
    assert saved.json()["available"] is True

    opened = await diskless.client.get(f"{diskless.org}/files/{saved.json()['id']}/content")
    assert opened.content == report
    assert opened.headers["content-type"] == "application/pdf"
    assert opened.headers["content-disposition"] == "attachment; filename*=UTF-8''Q3%20report.pdf"
    assert opened.headers["x-content-type-options"] == "nosniff"
    assert (await diskless.storage())["builtIn"]["usedBytes"] == len(report)


async def test_another_organization_cant_open_it(diskless: Diskless) -> None:
    file = (await diskless.upload("secret.txt", b"x")).json()
    other, _ = await _org_with_bot(diskless.client, "sara@globex.dev")  # now signed in as Sara

    assert (await diskless.client.get(f"{diskless.org}/files/{file['id']}/content")).status_code == 404
    assert (await diskless.client.get(f"{other}/files/{file['id']}/content")).status_code == 404


async def test_replacing_and_deleting_free_the_space(diskless: Diskless) -> None:
    first = (await diskless.upload("notes.txt", b"a" * 100)).json()
    await diskless.upload("notes.txt", b"b" * 40)
    assert await diskless.kept() == 40

    assert (await diskless.client.delete(f"{diskless.org}/files/{first['id']}")).status_code == 204
    assert await diskless.kept() == 0


async def test_removing_a_bot_frees_its_files(diskless: Diskless) -> None:
    await diskless.upload("old.txt", b"x" * 10)
    await diskless.upload("brand.md", b"y" * 5, shared=True)
    assert (await diskless.client.delete(f"{diskless.org}/bots/{diskless.bot['id']}")).status_code == 204
    assert await diskless.kept() == 5


async def test_a_file_over_the_built_in_limit_says_what_to_do(diskless: Diskless) -> None:
    refused = await diskless.upload("big.bin", b"x" * (KB * KB + 1))
    assert refused.status_code == 400
    assert refused.json()["detail"] == ("That file is too big: files here can be up to 1 MB. Choose a smaller one.")


async def test_a_full_organization_says_what_to_do_and_deleting_helps(diskless: Diskless) -> None:
    first = (await diskless.upload("a.bin", b"a" * KB * KB)).json()
    await diskless.upload("b.bin", b"b" * KB * KB)

    refused = await diskless.upload("c.txt", b"c")
    assert refused.status_code == 400
    assert refused.json()["detail"] == (
        "This organization has used its 2 MB of built-in file storage. "
        "Delete some files, or an owner or admin can add your own storage in Settings → Computers."
    )
    assert [
        f["path"]
        for f in (await diskless.client.get(f"{diskless.org}/files", params={"botId": diskless.bot["id"]})).json()
    ] == ["a.bin", "b.bin"]
    # Replacing counts only what it adds, and deleting makes room.
    assert (await diskless.upload("a.bin", b"A" * KB * KB)).status_code == 201
    await diskless.client.delete(f"{diskless.org}/files/{first['id']}")
    assert (await diskless.upload("c.txt", b"c")).status_code == 201


async def test_the_whole_server_has_a_limit_too(diskless: Diskless) -> None:
    await diskless.upload("a.bin", b"a" * KB * KB)
    await diskless.upload("b.bin", b"b" * KB * KB)
    other, _ = await _org_with_bot(diskless.client, "sara@globex.dev")
    assert (await diskless.upload("c.bin", b"c" * KB * KB, org=other)).status_code == 201

    refused = await diskless.upload("d.txt", b"d", org=other)
    assert refused.status_code == 400
    assert "This server's built-in file storage is full" in refused.json()["detail"]
    assert (await diskless.client.get(f"{other}/storage")).json()["builtIn"]["serverFull"] is True


async def test_after_moving_to_your_own_storage_earlier_files_still_open_and_free_space(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    providers, fake = FakeProviders(), FakeCloudinary()
    providers.answer("api.cloudinary.com", handler=fake.handle)
    providers.answer("res.cloudinary.com", handler=fake.handle)  # where downloads are handed over
    # Opening a file doesn't take the app's fake network, so give the storage itself one.
    network = httpx.MockTransport(providers.handle)
    monkeypatch.setattr(
        storage_service, "CloudinaryStorage", lambda *keys, **_: CloudinaryStorage(*keys, transport=network)
    )
    async with api_client(SETTINGS, providers) as (app, client):
        org, bot = await _org_with_bot(client, "ali@acme.dev")
        here = Diskless(app, client, org, bot)
        old = (await here.upload("old.txt", b"before")).json()
        notes = (await here.upload("notes.txt", b"first")).json()
        keys = {"cloudName": "acme", "apiKey": "key-123", "apiSecret": SECRET}
        moved = await client.put(f"{org}/storage", json={"provider": "cloudinary", "cloudinary": keys})
        assert moved.status_code == 200, moved.text
        assert (moved.json()["provider"], moved.json()["builtIn"]["usedBytes"]) == ("cloudinary", 11)

        listed = (await client.get(f"{org}/files", params={"botId": bot["id"]})).json()
        assert [f["available"] for f in listed] == [True, True]
        assert (await client.get(f"{org}/files/{old['id']}/content")).content == b"before"

        # Saved again, a file goes to the new storage and leaves the database.
        assert (await here.upload("notes.txt", b"second")).json()["id"] == notes["id"]
        assert await here.kept() == 6
        assert (await client.delete(f"{org}/files/{old['id']}")).status_code == 204
        assert await here.kept() == 0
        assert (await client.get(f"{org}/files/{notes['id']}/content")).content == b"second"

        back = await client.put(f"{org}/storage", json={"provider": "database"})
        assert (back.status_code, back.json()["provider"]) == (200, "database")


async def test_replacing_over_and_over_runs_into_the_hourly_limit(diskless: Diskless) -> None:
    diskless.app.state.settings.database_writes_mb_per_hour = 2
    try:
        for _ in range(2):
            assert (await diskless.upload("a.bin", b"a" * KB * KB)).status_code == 201
        refused = await diskless.upload("a.bin", b"a")
    finally:
        diskless.app.state.settings.database_writes_mb_per_hour = 200
    assert refused.status_code == 400
    assert "a lot of files in the last hour" in refused.json()["detail"]


async def test_the_connection_is_given_back_before_the_bytes_are_sent(
    diskless: Diskless, monkeypatch: pytest.MonkeyPatch
) -> None:
    file = (await diskless.upload("a.txt", b"hello")).json()
    used: list[AsyncSession] = []
    load = file_service.load
    in_a_transaction: list[bool] = []

    async def remember(db: AsyncSession, *args: Any, **kwargs: Any) -> bytes:
        used.append(db)
        return await load(db, *args, **kwargs)

    async def look(data: bytes) -> AsyncIterator[bytes]:
        in_a_transaction.append(used[0].in_transaction())
        async for piece in pieces(data):
            yield piece

    monkeypatch.setattr(file_service, "load", remember)
    monkeypatch.setattr(files_routes, "pieces", look)
    opened = await diskless.client.get(f"{diskless.org}/files/{file['id']}/content")
    assert (opened.content, in_a_transaction) == (b"hello", [False])


async def test_a_broken_bucket_doesnt_hide_built_in_files_from_bots(
    diskless: Diskless, monkeypatch: pytest.MonkeyPatch
) -> None:
    await diskless.upload("notes.txt", b"still here")
    state = diskless.app.state
    tools = FileTools(state.sessionmaker, state.settings, state.vault)
    org_id = uuid.UUID(diskless.org.rsplit("/", 1)[1])
    ctx = ToolContext(
        org_id=org_id,
        bot_id=uuid.UUID(diskless.bot["id"]),
        run_id=uuid.uuid4(),
        tool_call_id="call-1",
        idempotency_key="call-1",
        logger=logging.getLogger("test"),
    )

    async def broken(*_: Any, **__: Any) -> None:
        raise BadRequest("The bucket is gone.")

    monkeypatch.setattr(storage_service, "open_storage", broken)
    read = await tools.read(ctx, path="notes.txt", shared=False, start=0)
    assert read["text"] == "still here"
    await tools.delete(ctx, path="notes.txt", shared=False)
    assert (await diskless.client.get(f"{diskless.org}/files")).json() == []


async def test_a_full_storage_refuses_before_reading_the_file(
    diskless: Diskless, monkeypatch: pytest.MonkeyPatch
) -> None:
    await diskless.upload("a.bin", b"a" * KB * KB)
    await diskless.upload("b.bin", b"b" * KB * KB)

    async def read(*_: Any, **__: Any) -> bytes:
        raise AssertionError("the file was read into memory")

    monkeypatch.setattr(UploadFile, "read", read)
    refused = await diskless.upload("c.txt", b"c")
    assert refused.status_code == 400
    assert "has used its 2 MB" in refused.json()["detail"]


async def test_a_full_storage_stops_a_browser_download_before_it_starts(diskless: Diskless) -> None:
    state = diskless.app.state
    tools = BrowserTools(None, state.sessionmaker, state.settings, state.vault)
    ctx = ToolContext(
        org_id=uuid.UUID(diskless.org.rsplit("/", 1)[1]),
        bot_id=uuid.UUID(diskless.bot["id"]),
        run_id=uuid.uuid4(),
        tool_call_id="call-1",
        idempotency_key="call-1",
        logger=logging.getLogger("test"),
    )
    assert await tools._largest_download(ctx) == KB * KB
    await diskless.upload("a.bin", b"a" * KB * KB)
    await diskless.upload("b.bin", b"b" * KB * KB)
    with pytest.raises(NotDone, match="has used its 2 MB"):
        await tools._largest_download(ctx)


async def test_the_card_shows_the_smaller_of_the_two_file_limits(diskless: Diskless) -> None:
    diskless.app.state.settings.file_max_mb, before = 0, diskless.app.state.settings.file_max_mb
    try:
        assert (await diskless.storage())["builtIn"]["fileMaxBytes"] == 0
    finally:
        diskless.app.state.settings.file_max_mb = before
