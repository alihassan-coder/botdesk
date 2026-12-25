"""Undoing what a bot did to files (ADR 0051): what a save, a change or a delete replaced is kept, in whichever
storage the organization uses, and comes back only while the file is still as the bot left it."""

import uuid
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from botdesk_plugin_sdk import UndoResult
from sqlalchemy import func, select, update

from src.core.database import utcnow
from src.models import FileBlob, FileVersion
from src.services import file_history, storage_service
from src.services.file_tools import ToolFailed
from src.services.storage_service import OrgStorage
from src.storage import StorageError
from tests.conftest import TEST_SETTINGS
from tests.files import test_storage_cloudinary, test_storage_s3
from tests.files.test_storage_cloudinary import FakeCloudinary
from tests.files.test_storage_s3 import FakeS3
from tests.support.bot_at_work import BotAtWork, a_bot_at_work

DISKLESS = TEST_SETTINGS.model_copy(update={"local_files": False})
KB = 1024


@dataclass
class Desk:
    """A bot at work, and a look at the bytes its organization's storage really holds."""

    work: BotAtWork
    keys: Callable[[], Iterable[str]] | None = None  # None: the database

    async def save(self, path: str, text: str, **args: Any) -> dict[str, Any]:
        return await self.work.call("files.save", path=path, text=text, **args)

    async def undo(self, tool: str, result: dict[str, Any], **args: Any) -> UndoResult:
        registered = self.work.app.state.runs.registry.get(f"files.{tool}")
        filler = {"save": {"text": ""}, "edit": {"before": "x", "after": ""}, "delete": {}}[tool]
        ctx = self.work.as_call("undone:undo")
        came = await registered.spec.undo(registered.spec.args_model(**filler, **args), result, ctx)
        assert isinstance(came, UndoResult)
        return came

    async def text(self, path: str) -> str | None:
        """What people read when they open it."""
        listed = (await self.work.client.get(f"{self.work.org}/files", params={"botId": self.work.bot["id"]})).json()
        file = next((f for f in listed if f["path"] == path), None)
        if file is None:
            return None
        return (await self.work.client.get(f"{self.work.org}/files/{file['id']}/content")).text

    async def upload(self, path: str, data: bytes) -> dict[str, Any]:
        """A person saves it."""
        form = {"botId": self.work.bot["id"], "path": path}
        sent = await self.work.client.post(f"{self.work.org}/files", data=form, files={"file": ("f", data)})
        assert sent.status_code == 201, sent.text
        uploaded: dict[str, Any] = sent.json()
        return uploaded

    async def kept(self) -> int:
        async with self.work.app.state.sessionmaker() as db:
            return int(await db.scalar(select(func.count()).select_from(FileVersion)) or 0)

    async def bytes_kept(self) -> int:
        """How many old versions the storage itself holds: always as many as are listed."""
        async with self.work.app.state.sessionmaker() as db:
            held = self.keys() if self.keys else await db.scalars(select(FileBlob.storage_key))
            return sum("/_replaced/" in key for key in held)

    async def age(self, days: int) -> None:
        async with self.work.app.state.sessionmaker() as db:
            await db.execute(update(FileVersion).values(created_at=utcnow() - timedelta(days=days)))
            await db.commit()


def _in(files: Any, name: str) -> Callable[..., Any]:
    async def open_storage(*_args: Any, **_kwargs: Any) -> OrgStorage:
        return OrgStorage(files, name)

    return open_storage


@pytest.fixture(params=["local", "database", "s3", "cloudinary"])
async def desk(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> AsyncIterator[Desk]:
    settings, keys = DISKLESS, None
    if request.param == "s3":
        bucket = FakeS3()
        files = test_storage_s3._storage(bucket)
        monkeypatch.setattr(storage_service, "open_storage", _in(files, "s3:r2.example.com/files/team"))
        keys = lambda: list(bucket.objects)  # noqa: E731
    elif request.param == "cloudinary":
        cloud = FakeCloudinary()
        assets = test_storage_cloudinary._storage(cloud)
        monkeypatch.setattr(storage_service, "open_storage", _in(assets, "cloudinary:acme"))
        keys = lambda: [public_id for _, public_id in cloud.assets]  # noqa: E731
    elif request.param == "local":
        settings = TEST_SETTINGS
    async with a_bot_at_work("Scout", settings) as work:
        if request.param == "local":
            folder = Path(TEST_SETTINGS.files_dir) / str(work.ctx.org_id)
            keys = lambda: [p.as_posix() for p in folder.rglob("*") if p.is_file()]  # noqa: E731
        yield Desk(work, keys)


@pytest.fixture
async def diskless() -> AsyncIterator[Desk]:
    async with a_bot_at_work("Scout", DISKLESS) as work:
        yield Desk(work)


# What comes back


async def test_a_save_over_a_persons_file_can_be_undone(desk: Desk) -> None:
    theirs = await desk.upload("plan.md", b"Ali's plan")
    result = await desk.save("plan.md", "The bot's plan")
    assert await desk.text("plan.md") == "The bot's plan"
    for _ in range(2):  # again after a crash in the middle
        came = await desk.undo("save", result, path="plan.md")
        assert came == UndoResult(True, "The file is back the way it was.")
        assert await desk.text("plan.md") == "Ali's plan"
    listed = (await desk.work.client.get(f"{desk.work.org}/files", params={"botId": desk.work.bot["id"]})).json()
    assert [file["id"] for file in listed] == [theirs["id"]]
    assert await desk.kept() == await desk.bytes_kept() == 2  # Ali's, and the bot's: an undo loses nothing either


async def test_a_change_and_a_change_after_it_are_undone_newest_first(desk: Desk) -> None:
    await desk.save("notes.md", "one two")
    first = await desk.work.call("files.edit", path="notes.md", before="one", after="1")
    second = await desk.work.call("files.edit", path="notes.md", before="two", after="2")
    assert (await desk.undo("edit", second, path="notes.md")).undone is True
    assert await desk.text("notes.md") == "1 two"
    assert (await desk.undo("edit", first, path="notes.md")).undone is True
    assert await desk.text("notes.md") == "one two"


async def test_a_deleted_file_comes_back_as_the_same_file(desk: Desk) -> None:
    theirs = await desk.upload("logo.png", b"\x89PNG\r\n\x1a\n")
    result = await desk.work.call("files.delete", path="logo.png")
    assert await desk.text("logo.png") is None
    assert (await desk.undo("delete", result, path="logo.png")).undone is True
    listed = (await desk.work.client.get(f"{desk.work.org}/files", params={"botId": desk.work.bot["id"]})).json()
    assert [(f["id"], f["path"], f["contentType"]) for f in listed] == [(theirs["id"], "logo.png", "image/png")]
    opened = await desk.work.client.get(f"{desk.work.org}/files/{theirs['id']}/content")
    assert opened.content == b"\x89PNG\r\n\x1a\n"


async def test_a_file_the_bot_made_goes_but_is_kept_for_a_while(desk: Desk) -> None:
    result = await desk.save("new.md", "Made by the bot")
    assert (result["before"], await desk.kept()) == ("nothing", 0)
    for _ in range(2):
        assert await desk.undo("save", result, path="new.md") == UndoResult(True, "The file is gone again.")
    assert await desk.text("new.md") is None
    assert await desk.kept() == await desk.bytes_kept() == 1


async def test_a_person_who_deletes_what_the_bot_wrote_still_gets_their_own_back(desk: Desk) -> None:
    theirs = await desk.upload("plan.md", b"Ali's plan")
    result = await desk.save("plan.md", "Nonsense")
    gone = await desk.work.client.delete(f"{desk.work.org}/files/{theirs['id']}")
    assert (gone.status_code, await desk.text("plan.md")) == (204, None)
    assert await desk.kept() == await desk.bytes_kept() == 1  # for its thirty days, as before
    assert await desk.undo("save", result, path="plan.md") == UndoResult(True, "The file is back the way it was.")
    listed = (await desk.work.client.get(f"{desk.work.org}/files", params={"botId": desk.work.bot["id"]})).json()
    assert [file["id"] for file in listed] == [theirs["id"]]
    assert await desk.text("plan.md") == "Ali's plan"


# What stays


async def test_what_a_person_saved_since_is_never_overwritten(desk: Desk) -> None:
    await desk.upload("plan.md", b"Ali's plan")
    saved = await desk.save("plan.md", "The bot's plan")
    made = await desk.save("new.md", "Made by the bot")
    for path in ("plan.md", "new.md"):
        await desk.upload(path, b"Sara's words")
    for path, result in (("plan.md", saved), ("new.md", made)):
        came = await desk.undo("save", result, path=path)
        assert came == UndoResult(False, "This file was changed since, so it stays.")
        assert await desk.text(path) == "Sara's words"


async def test_a_new_file_with_that_name_stays(diskless: Desk) -> None:
    await diskless.upload("plan.md", b"Ali's plan")
    deleted = await diskless.work.call("files.delete", path="plan.md")
    await diskless.upload("plan.md", b"Sara's plan")
    assert (await diskless.undo("delete", deleted, path="plan.md")).detail.startswith("There's a new file")
    assert await diskless.text("plan.md") == "Sara's plan"


async def test_saving_what_was_there_already_changes_nothing(diskless: Desk) -> None:
    await diskless.upload("plan.md", b"Ali's plan")
    result = await diskless.save("plan.md", "Ali's plan")
    assert (await diskless.undo("save", result, path="plan.md")).undone is False
    assert (await diskless.text("plan.md"), await diskless.kept()) == ("Ali's plan", 0)


async def test_a_result_points_only_at_its_own_file(diskless: Desk) -> None:
    """The id of another file's version, or no note at all (a save from before this), puts nothing back."""
    await diskless.save("salaries.md", "secret")
    other = await diskless.save("salaries.md", "changed")
    await diskless.save("notes.md", "one")
    mine = await diskless.save("notes.md", "two")
    for before in (other["before"], str(uuid.uuid4()), "lost", "../x"):
        came = await diskless.undo("save", {**mine, "before": before}, path="notes.md")
        assert came.undone is False and "any more" in came.detail
    assert (await diskless.undo("save", {"saved": "x"}, path="notes.md")).undone is False
    assert await diskless.text("notes.md") == "two"


async def test_the_shared_folder_has_a_history_of_its_own(diskless: Desk) -> None:
    await diskless.save("brand.md", "mine")
    await diskless.save("brand.md", "Be kind.", shared=True)
    result = await diskless.save("brand.md", "Be loud.", shared=True)
    assert (await diskless.undo("save", result, path="brand.md")).undone is False  # that's the bot's own file
    assert (await diskless.undo("save", result, path="brand.md", shared=True)).undone is True
    assert (await diskless.work.call("files.read", path="brand.md", shared=True))["text"] == "Be kind."
    assert await diskless.text("brand.md") == "mine"


# How much is kept, and for how long


async def test_thirty_versions_of_a_file_and_not_more(desk: Desk) -> None:
    results = [await desk.save("log.md", f"day {day}") for day in range(33)]
    assert await desk.kept() == await desk.bytes_kept() == 30
    for day in range(32, 2, -1):  # an undo keeps what it replaces, and pushes out none of the others
        assert (await desk.undo("save", results[day], path="log.md")).undone is True
        assert await desk.text("log.md") == f"day {day - 1}"
    assert await desk.kept() == await desk.bytes_kept() == 60
    assert (await desk.undo("save", results[2], path="log.md")).undone is False
    await desk.save("log.md", "a new day")  # what undos kept makes room, not what a save did
    assert await desk.kept() == await desk.bytes_kept() == 30
    async with desk.work.app.state.sessionmaker() as db:
        kept = list(await db.scalars(select(FileVersion).order_by(FileVersion.created_at)))
    assert [version.spare for version in kept] == [True] * 29 + [False]


async def test_saving_and_deleting_over_and_over_keeps_no_more(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_history, "KEPT_PER_FILE", 3)
    for day in range(5):
        await desk.save("log.md", f"day {day}")
        await desk.work.call("files.delete", path="log.md")
    assert await desk.kept() == await desk.bytes_kept() == 3


async def test_after_thirty_days_they_go(desk: Desk) -> None:
    await desk.save("plan.md", "one")
    result = await desk.save("plan.md", "two")
    await desk.age(29)
    assert await desk.work.app.state.runs.files.drop_old_versions(utcnow()) == 0
    await desk.age(31)
    assert await desk.work.app.state.runs.files.drop_old_versions(utcnow()) == 1
    assert await desk.kept() == await desk.bytes_kept() == 0
    came = await desk.undo("save", result, path="plan.md")
    assert came == UndoResult(False, "BotDesk doesn't have the version before this any more, so it can't come back.")
    assert await desk.text("plan.md") == "two"


@pytest.mark.parametrize("where", ["local", "database"])
async def test_old_versions_make_room_and_never_stop_a_save(where: str) -> None:
    """2 MB for everything: a file of 0.8 MB saved over and over always fits, with one old version at most."""
    limits: dict[str, Any] = {"local_files_quota_mb": 2, "database_files_quota_mb": 2, "local_files": where == "local"}
    async with a_bot_at_work("Scout", TEST_SETTINGS.model_copy(update=limits)) as work:
        desk = Desk(work)
        texts = [letter * (800 * KB // 2) for letter in "abcd"]
        for text in texts:  # over the tool's limit of characters in one go, so as a person would, and the bot after
            await desk.save("big.md", text)
        assert await desk.kept() == 3
        await desk.upload("a.bin", b"x" * 900 * KB)
        assert await desk.kept() == 1  # 0.4 + 0.9 leaves room for one of 0.4
        await desk.upload("b.bin", b"y" * 700 * KB)
        assert await desk.kept() == 0
        assert await desk.text("big.md") == texts[-1]
        full = await work.client.post(f"{work.org}/files", files={"file": ("c.bin", b"z" * 200 * KB)})
        assert full.status_code == 400 and "has used its 2 MB" in full.text


@pytest.mark.parametrize("where", ["local", "database"])
async def test_when_space_is_short_an_undos_own_copy_goes_first(where: str) -> None:
    """2 MB for everything, and four times 0.4 of it is taken: the first undo has no room for a copy of its own."""
    limits: dict[str, Any] = {"local_files_quota_mb": 2, "database_files_quota_mb": 2, "local_files": where == "local"}
    async with a_bot_at_work("Scout", TEST_SETTINGS.model_copy(update=limits)) as work:
        desk = Desk(work)
        texts = [letter * (800 * KB // 2) for letter in "abcde"]
        results = [await desk.save("big.md", text) for text in texts]
        await desk.upload("a.bin", b"x" * 40 * KB)
        assert await desk.kept() == 4
        for result, before in zip(results[:0:-1], texts[-2::-1], strict=True):
            assert (await desk.undo("save", result, path="big.md")).undone is True
            assert await desk.text("big.md") == before


@pytest.mark.parametrize("where", ["local", "database"])
async def test_an_undo_makes_no_room_with_what_the_next_one_needs(where: str) -> None:
    """1 MB for everything, and what the first undo puts back is bigger than what it replaces."""
    limits: dict[str, Any] = {"local_files_quota_mb": 1, "database_files_quota_mb": 1, "local_files": where == "local"}
    async with a_bot_at_work("Scout", TEST_SETTINGS.model_copy(update=limits)) as work:
        desk = Desk(work)
        await desk.upload("big.md", b"A" * 400 * KB)
        results = [await desk.save("big.md", "b" * 450 * KB), await desk.save("big.md", "c" * KB)]
        for result in reversed(results):
            assert (await desk.undo("save", result, path="big.md")).undone is True
        assert await desk.text("big.md") == "A" * 400 * KB


async def test_a_full_server_takes_the_oldest_of_anyones(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = DISKLESS.model_copy(update={"database_files_total_mb": 1})
    async with a_bot_at_work("Scout", settings) as work:
        desk = Desk(work)
        for letter in "ab":
            await desk.save("big.md", letter * 400 * KB)
        assert await desk.kept() == 1
        other = await work.client.post("/api/v1/orgs", json={"name": "Neighbours"})
        assert other.status_code == 201, other.text
        sent = await work.client.post(
            f"/api/v1/orgs/{other.json()['id']}/files", files={"file": ("theirs.bin", b"t" * 500 * KB)}
        )
        assert sent.status_code == 201, sent.text
        assert await desk.kept() == 0


async def test_what_cant_be_kept_is_still_saved(desk: Desk, monkeypatch: pytest.MonkeyPatch) -> None:
    async def full(*_: Any, **__: Any) -> None:
        raise StorageError("The storage doesn't answer.")

    await desk.upload("plan.md", b"Ali's plan")
    monkeypatch.setattr(file_history, "_set_aside", full)
    result = await desk.save("plan.md", "The bot's plan")
    assert (result["before"], await desk.text("plan.md")) == ("lost", "The bot's plan")
    assert (await desk.undo("save", result, path="plan.md")).undone is False
    assert await desk.text("plan.md") == "The bot's plan"


async def test_a_save_that_fails_leaves_no_copy_behind(desk: Desk) -> None:
    await desk.upload("plan.md", b"Ali's plan")
    with pytest.raises(ToolFailed, match="same moment"):
        await desk.work.app.state.runs.files._write(
            desk.work.ctx, "plan.md", b"new", shared=False, kind="text/plain", instead_of="0" * 64
        )
    assert await desk.kept() == await desk.bytes_kept() == 0
    assert await desk.text("plan.md") == "Ali's plan"


# Nothing is left behind


async def test_when_the_bot_is_removed_its_old_versions_go(desk: Desk) -> None:
    await desk.save("plan.md", "one")
    await desk.save("plan.md", "two")
    await desk.work.call("files.delete", path="plan.md")
    await desk.save("brand.md", "Be kind.", shared=True)
    await desk.save("brand.md", "Be loud.", shared=True)
    assert await desk.bytes_kept() == 3
    removed = await desk.work.client.delete(f"{desk.work.org}/bots/{desk.work.bot['id']}")
    assert removed.status_code == 204, removed.text
    assert await desk.kept() == await desk.bytes_kept() == 1  # the shared one belongs to the team
