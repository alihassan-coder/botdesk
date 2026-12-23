"""Files and their old versions when something breaks halfway (ADR 0051): a storage whose answer is lost, a call
that is cut off, a worker that stops, bytes that are gone. What a person wrote is never lost without a word, and
Undo never says it's back when it isn't."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, replace
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import UndoResult
from sqlalchemy import delete, select

from src.models import File, FileBlob, FileVersion
from src.services import file_history, storage_service
from src.services.file_tools import ToolFailed
from src.services.file_undo import BACK, GONE_AGAIN, NOT_KEPT
from src.storage import database
from tests.files import test_storage_s3
from tests.files.test_storage_s3 import FakeS3
from tests.files.test_undo_files import DISKLESS, Desk, _in
from tests.support.bot_at_work import a_bot_at_work

ALIS, BOTS = "Ali's plan", "The bot's plan"


class Bucket(FakeS3):
    """It does what it's asked, but the answer to one request can get lost on the way."""

    lose: tuple[str, str] | None = None  # the method, and a part of the path

    def handle(self, request: httpx.Request) -> httpx.Response:
        said = super().handle(request)
        if self.lose and request.method == self.lose[0] and self.lose[1] in request.url.path:
            self.lose = None
            raise httpx.ReadTimeout("no answer", request=request)
        return said

    def holds(self, text: str) -> bool:
        return text.encode() in self.objects.values()


@dataclass
class Away:
    """Ali's plan.md, in a bucket of his own."""

    desk: Desk
    bucket: Bucket

    async def save(self, text: str = BOTS, call_id: str | None = None) -> dict[str, Any]:
        return await self.desk.work.call("files.save", path="plan.md", text=text, call_id=call_id)

    async def spare(self) -> list[bool]:
        async with self.desk.work.app.state.sessionmaker() as db:
            return [version.spare for version in await db.scalars(select(FileVersion).order_by(FileVersion.created_at))]


@pytest.fixture
async def away(monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Away]:
    bucket = Bucket()
    files = test_storage_s3._storage(bucket)
    monkeypatch.setattr(storage_service, "open_storage", _in(files, "s3:r2.example.com/files/team"))
    async with a_bot_at_work("Scout", DISKLESS) as work:
        desk = Desk(work, lambda: list(bucket.objects))
        await desk.upload("plan.md", ALIS.encode())
        yield Away(desk, bucket)


@pytest.fixture
async def diskless() -> AsyncIterator[Desk]:
    async with a_bot_at_work("Scout", DISKLESS) as work:
        yield Desk(work)


# A lost answer


async def test_a_lost_answer_never_loses_what_a_person_wrote(away: Away) -> None:
    """The bucket has the bot's text and BotDesk thinks it failed: the copy is the last one of Ali's."""
    away.bucket.lose = ("PUT", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.save()
    assert away.bucket.holds(ALIS) and await away.spare() == [True]  # listed, so the clean-up knows of it
    result = await away.save()
    assert await away.spare() == [False]
    assert await away.desk.undo("save", result, path="plan.md") == UndoResult(True, BACK)
    assert await away.desk.text("plan.md") == ALIS


async def test_a_delete_whose_answer_is_lost(away: Away) -> None:
    away.bucket.lose = ("DELETE", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.desk.work.call("files.delete", path="plan.md")
    assert away.bucket.holds(ALIS)
    result = await away.desk.work.call("files.delete", path="plan.md")
    assert await away.desk.undo("delete", result, path="plan.md") == UndoResult(True, BACK)
    assert await away.desk.text("plan.md") == ALIS


async def test_an_undo_whose_answer_is_lost_can_be_pressed_again(away: Away) -> None:
    result = await away.save()
    away.bucket.lose = ("PUT", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.desk.undo("save", result, path="plan.md")
    assert await away.desk.undo("save", result, path="plan.md") == UndoResult(True, BACK)
    assert await away.desk.text("plan.md") == ALIS
    assert away.bucket.holds(BOTS) and await away.desk.kept() == await away.desk.bytes_kept() == 2


async def test_without_the_copy_it_says_so_instead_of_putting_the_bots_words_back(away: Away) -> None:
    """The file was written over and nothing of Ali's is left: the bot's text is never kept as his."""
    for key in list(away.bucket.objects):
        away.bucket.objects[key] = BOTS.encode()
    result = await away.save("Another plan")
    assert result["before"] == "lost" and await away.desk.kept() == 0
    assert await away.desk.undo("save", result, path="plan.md") == UndoResult(False, NOT_KEPT)


async def test_old_bytes_that_arent_what_was_kept_arent_put_back(away: Away) -> None:
    result = await away.save()
    (kept,) = [key for key in away.bucket.objects if "_replaced" in key]
    away.bucket.objects[kept] = b"Something else"
    assert await away.desk.undo("save", result, path="plan.md") == UndoResult(False, NOT_KEPT)
    assert await away.desk.text("plan.md") == BOTS


async def test_a_copy_whose_answer_was_lost_isnt_left_behind(away: Away) -> None:
    away.bucket.lose = ("PUT", "_replaced")
    assert (await away.save())["before"] == "lost"
    assert await away.desk.kept() == await away.desk.bytes_kept() == 0


# Cut off halfway


async def _cut_off(monkeypatch: pytest.MonkeyPatch, work: Any) -> None:
    """It takes too long after the storage was written to, and before that was recorded."""

    async def slow(*_: Any) -> None:
        await asyncio.sleep(60)

    with monkeypatch.context() as patch, pytest.raises(TimeoutError):
        patch.setattr(file_history, "make_room", slow)
        async with asyncio.timeout(0.5):
            await work


async def test_a_save_that_is_cut_off(away: Away, monkeypatch: pytest.MonkeyPatch) -> None:
    await _cut_off(monkeypatch, away.save())
    assert await away.desk.kept() == await away.desk.bytes_kept() == 1
    result = await away.save()
    assert await away.desk.kept() == await away.desk.bytes_kept() == 1
    assert (await away.desk.undo("save", result, path="plan.md")).undone is True
    assert await away.desk.text("plan.md") == ALIS


async def test_an_undo_that_is_cut_off(away: Away, monkeypatch: pytest.MonkeyPatch) -> None:
    result = await away.save()
    for _ in range(3):  # again and again: no more copies each time
        await _cut_off(monkeypatch, away.desk.undo("save", result, path="plan.md"))
        assert await away.desk.kept() == await away.desk.bytes_kept() == 2
    assert (await away.desk.undo("save", result, path="plan.md")).undone is True
    assert await away.desk.text("plan.md") == ALIS


async def test_cut_off_before_anything_was_written_over(away: Away, monkeypatch: pytest.MonkeyPatch) -> None:
    async def slow(*_: Any, **__: Any) -> None:
        await asyncio.sleep(60)

    with monkeypatch.context() as patch, pytest.raises(TimeoutError):
        patch.setattr(file_history, "drop", slow)  # the copy is made, and the old ones are tidied up
        async with asyncio.timeout(0.5):
            await away.save()
    assert await away.desk.kept() == await away.desk.bytes_kept() == 0
    assert await away.desk.text("plan.md") == ALIS


async def test_a_server_that_goes_down_halfway(away: Away) -> None:
    """Nothing gets to tidy up. The same call runs again, and finds the copy its first try made."""
    versions = away.desk.work.app.state.runs.files
    real, versions._settle = versions._settle, _nothing
    away.bucket.lose = ("PUT", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.save(call_id="call-9")
    versions._settle = real
    assert await away.desk.kept() == 0 and away.bucket.holds(ALIS)
    result = await away.save(call_id="call-9")
    assert (await away.desk.undo("save", result, path="plan.md")).undone is True
    assert await away.desk.text("plan.md") == ALIS


async def _nothing(*_: Any) -> None: ...


# A worker that stops after a call and before writing it down: the call runs again


@pytest.mark.parametrize("before", [ALIS, None])
async def test_a_save_that_runs_again_remembers_what_it_replaced(diskless: Desk, before: str | None) -> None:
    if before is not None:
        await diskless.upload("plan.md", before.encode())
    first = await diskless.work.call("files.save", path="plan.md", text=BOTS, call_id="call-7")
    again = await diskless.work.call("files.save", path="plan.md", text=BOTS, call_id="call-7")
    assert again["before"] == first["before"] != "the same"
    assert (await diskless.undo("save", again, path="plan.md")).undone is True
    assert await diskless.text("plan.md") == before


async def test_a_delete_that_runs_again_touches_no_new_file(diskless: Desk) -> None:
    await diskless.upload("plan.md", ALIS.encode())
    first = await diskless.work.call("files.delete", path="plan.md", call_id="call-7")
    assert await diskless.work.call("files.delete", path="plan.md", call_id="call-7") == first
    await diskless.upload("plan.md", b"Sara's plan")
    assert await diskless.work.call("files.delete", path="plan.md", call_id="call-7") == first
    assert await diskless.text("plan.md") == "Sara's plan"


async def test_another_call_that_saves_the_same_still_changed_nothing(diskless: Desk) -> None:
    await diskless.work.call("files.save", path="plan.md", text=BOTS)
    assert (await diskless.work.call("files.save", path="plan.md", text=BOTS))["before"] == "the same"


async def test_a_call_that_runs_again_over_a_persons_change_keeps_that_too(diskless: Desk) -> None:
    await diskless.upload("plan.md", ALIS.encode())
    await diskless.work.call("files.save", path="plan.md", text=BOTS, call_id="call-7")
    await diskless.upload("plan.md", b"Sara's plan")
    again = await diskless.work.call("files.save", path="plan.md", text=BOTS, call_id="call-7")
    assert (await diskless.undo("save", again, path="plan.md")).undone is True
    assert (await diskless.text("plan.md"), await diskless.kept()) == ("Sara's plan", 3)


# Bytes that are gone, and no room to keep any


async def test_a_version_whose_bytes_are_gone_is_given_up(diskless: Desk) -> None:
    await diskless.upload("plan.md", ALIS.encode())
    result = await diskless.save("plan.md", BOTS)
    async with diskless.work.app.state.sessionmaker() as db:  # as an older server does when a bot is removed
        await db.execute(delete(FileBlob).where(FileBlob.storage_key.contains("_replaced")))
        await db.commit()
    assert await diskless.undo("save", result, path="plan.md") == UndoResult(False, NOT_KEPT)
    assert await diskless.text("plan.md") == BOTS


async def test_in_a_bucket_too_but_not_while_it_doesnt_answer(away: Away) -> None:
    result = await away.save()
    away.bucket.lose = ("GET", "_replaced")
    with pytest.raises(ToolFailed):  # so: failed, and offered again
        await away.desk.undo("save", result, path="plan.md")
    away.bucket.objects = {key: data for key, data in away.bucket.objects.items() if "_replaced" not in key}
    assert await away.desk.undo("save", result, path="plan.md") == UndoResult(False, NOT_KEPT)


async def test_what_the_bot_made_isnt_removed_when_it_cant_be_kept(
    diskless: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    result = await diskless.save("report.md", "Two hours of research")

    async def nearly_full(_db: Any) -> int:
        return 500 * database.MB

    with monkeypatch.context() as patch:
        patch.setattr(database, "_table_bytes", nearly_full)
        with pytest.raises(ToolFailed, match="keep a copy of this file, so it left it there"):
            await diskless.undo("save", result, path="report.md")
        assert await diskless.text("report.md") == "Two hours of research"
    assert await diskless.undo("save", result, path="report.md") == UndoResult(True, GONE_AGAIN)
    assert await diskless.kept() == 1


async def test_a_file_gets_a_new_id_when_its_own_is_taken(diskless: Desk) -> None:
    """Ids come from the call, and a call can only be itself: this only shows nothing breaks on it."""
    ctx = replace(diskless.work.ctx, idempotency_key="the same")
    files = diskless.work.app.state.runs.files
    await files.save(ctx, path="a.md", text="a", shared=False)
    await files.save(ctx, path="b.md", text="b", shared=False)
    async with diskless.work.app.state.sessionmaker() as db:
        ids = list(await db.scalars(select(File.id)))
    assert len(set(ids)) == 2 and all(isinstance(file_id, uuid.UUID) for file_id in ids)
