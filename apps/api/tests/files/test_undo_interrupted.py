"""Files and their old versions when something breaks halfway (ADR 0051): a storage whose answer is lost, a call
that is cut off, a worker that stops, bytes that are gone. What a person wrote is never lost without a word, and
Undo never says it's back when it isn't."""

import asyncio
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import UndoResult
from sqlalchemy import delete, select

from src.models import File, FileBlob, FileVersion
from src.services import file_history, file_service, storage_service
from src.services.file_tools import ToolFailed
from src.services.file_undo import BACK, GONE_AGAIN, NEWER, NOT_KEPT
from src.storage import S3Location, S3Storage, database
from tests.files.test_storage_s3 import FakeS3
from tests.files.test_undo_files import DISKLESS, Desk, _in
from tests.support.bot_at_work import a_bot_at_work

ALIS, BOTS = "Ali's plan", "The bot's plan"


class Bucket(FakeS3):
    """It does what it's asked, but the answer to one request can get lost on the way."""

    lose: tuple[str, str] | None = None  # the method, and a part of the path
    meanwhile: tuple[str, str, Callable[[], Awaitable[Any]]] | None = None  # and what happens just before it

    async def answer(self, request: httpx.Request) -> httpx.Response:
        if self.meanwhile and request.method == self.meanwhile[0] and self.meanwhile[1] in request.url.path:
            happens, self.meanwhile = self.meanwhile[2], None
            await happens()
        return self.handle(request)

    def handle(self, request: httpx.Request) -> httpx.Response:
        said = super().handle(request)
        if self.lose and request.method == self.lose[0] and self.lose[1] in request.url.path:
            self.lose = None
            raise httpx.ReadTimeout("no answer", request=request)
        return said

    def holds(self, text: str) -> bool:
        return text.encode() in self.objects.values()

    def by_hand(self, text: str) -> None:
        """Somebody changes plan.md in the bucket itself."""
        self.objects["team/botdesk/scout/plan.md"] = text.encode()

    def storage(self) -> S3Storage:
        place = S3Location(bucket="files", region="auto", endpoint="https://r2.example.com", prefix="team")
        return S3Storage(
            place,
            access_key_id="key-id",
            secret_access_key="secret",
            allow_private=False,
            transport=httpx.MockTransport(self.answer),
        )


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
    monkeypatch.setattr(storage_service, "open_storage", _in(bucket.storage(), "s3:r2.example.com/files/team"))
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


# What a person wrote that the list doesn't know, or only just


async def test_an_upload_while_a_delete_is_undone_stays(away: Away) -> None:
    deleted = await away.desk.work.call("files.delete", path="plan.md")
    away.bucket.meanwhile = ("GET", "_replaced", lambda: away.desk.upload("plan.md", b"Sara's plan"))
    assert await away.desk.undo("delete", deleted, path="plan.md") == UndoResult(False, NEWER)
    assert await away.desk.text("plan.md") == "Sara's plan"


@pytest.mark.parametrize("what", ["saved", "made", "deleted"])
async def test_an_undo_writes_over_nothing_it_cant_account_for(away: Away, what: str) -> None:
    """An upload whose answer got lost, or a file somebody changed or put in the bucket itself."""
    if what == "made":
        away.bucket.objects.clear()
        await away.desk.work.call("files.delete", path="plan.md")
    tool = "delete" if what == "deleted" else "save"
    result = await (away.desk.work.call("files.delete", path="plan.md") if what == "deleted" else away.save())
    if what == "saved":
        away.bucket.lose = ("PUT", "scout/plan.md")
        form = {"botId": away.desk.work.bot["id"], "path": "plan.md"}
        sent = await away.desk.work.client.post(
            f"{away.desk.work.org}/files", data=form, files={"file": ("f", b"Sara's plan")}
        )
        assert sent.status_code == 400
    else:
        away.bucket.by_hand("Sara's plan")
    with pytest.raises(ToolFailed, match="something in this file that BotDesk didn't save there"):
        await away.desk.undo(tool, result, path="plan.md")
    away.bucket.objects = {key: data for key, data in away.bucket.objects.items() if "_replaced" not in key}
    assert list(away.bucket.objects.values()) == [b"Sara's plan"]


async def test_what_was_changed_by_hand_isnt_said_to_be_kept(away: Away) -> None:
    """The bot saves over it as over anything, but no older words are passed off as the ones it replaced."""
    assert (await away.desk.undo("save", await away.save(), path="plan.md")).undone is True
    away.bucket.by_hand("Ali's plan, with two hours more work in it")
    assert (await away.save("Another plan"))["before"] == "lost"


async def test_a_save_that_fails_costs_no_older_version(away: Away, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_history, "KEPT_PER_FILE", 3)
    results = [await away.save(f"day {day}") for day in range(3)]
    away.bucket.lose = ("PUT", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.save("day 3")
    away.bucket.by_hand("day 2")  # as it was: the storage had refused it
    for result in reversed(results):
        assert (await away.desk.undo("save", result, path="plan.md")).undone is True
    assert await away.desk.text("plan.md") == ALIS


# Cut off halfway


async def _cut_off_at(reached: asyncio.Event, work: Any) -> None:
    """As a call's time limit does it, but only once `work` is where it waits. A limit on the clock comes earlier on
    a slow computer, in the middle of a query, and the in-memory database goes with its connection."""
    going = asyncio.ensure_future(work)
    async with asyncio.timeout(20):
        await reached.wait()
    going.cancel()
    with pytest.raises(asyncio.CancelledError):
        await going


async def _cut_off(monkeypatch: pytest.MonkeyPatch, work: Any) -> None:
    """It takes too long after the storage was written to, and before that was recorded."""
    reached = asyncio.Event()

    async def slow(*_: Any) -> None:
        reached.set()
        await asyncio.sleep(60)

    with monkeypatch.context() as patch:
        patch.setattr(file_history, "make_room", slow)
        await _cut_off_at(reached, work)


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


def _slow_after(
    real: Callable[..., Awaitable[Any]], reached: asyncio.Event, *, times: int
) -> Callable[..., Awaitable[Any]]:
    left = [None] * times

    async def slow(*args: Any, **named: Any) -> Any:
        if not left:
            reached.set()
            await asyncio.sleep(60)
        left.pop()
        return await real(*args, **named)

    return slow


async def test_cut_off_before_anything_was_written_over(away: Away, monkeypatch: pytest.MonkeyPatch) -> None:
    reached = asyncio.Event()
    with monkeypatch.context() as patch:
        patch.setattr(file_service, "find_by_path", _slow_after(file_service.find_by_path, reached, times=1))
        await _cut_off_at(reached, away.save())  # the copy is made and listed, and it looks again
    assert await away.desk.kept() == await away.desk.bytes_kept() == 0
    assert await away.desk.text("plan.md") == ALIS


async def test_a_server_that_goes_down_halfway(away: Away) -> None:
    """Nothing gets to tidy up, and an edit isn't run again by itself: what Ali wrote is already in the list. When
    the same call does run again, it finds that."""
    versions = away.desk.work.app.state.runs.files
    real, versions._settle = versions._settle, _nothing
    away.bucket.lose = ("PUT", "scout/plan.md")
    with pytest.raises(ToolFailed):
        await away.save(call_id="call-9")
    versions._settle = real
    assert await away.desk.kept() == 1 and away.bucket.holds(ALIS)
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


async def test_nor_written_over(diskless: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    await diskless.upload("plan.md", ALIS.encode())
    result = await diskless.save("plan.md", "Two hours of research")

    async def nearly_full(_db: Any) -> int:
        return 500 * database.MB

    with monkeypatch.context() as patch:
        patch.setattr(database, "_table_bytes", nearly_full)
        with pytest.raises(ToolFailed, match="so it changed nothing"):
            await diskless.undo("save", result, path="plan.md")
        assert await diskless.text("plan.md") == "Two hours of research"
    assert await diskless.undo("save", result, path="plan.md") == UndoResult(True, BACK)


async def test_a_file_gets_a_new_id_when_its_own_is_taken(diskless: Desk) -> None:
    """Ids come from the call, and a call can only be itself: this only shows nothing breaks on it."""
    ctx = replace(diskless.work.ctx, idempotency_key="the same")
    files = diskless.work.app.state.runs.files
    await files.save(ctx, path="a.md", text="a", shared=False)
    await files.save(ctx, path="b.md", text="b", shared=False)
    async with diskless.work.app.state.sessionmaker() as db:
        ids = list(await db.scalars(select(File.id)))
    assert len(set(ids)) == 2 and all(isinstance(file_id, uuid.UUID) for file_id in ids)
