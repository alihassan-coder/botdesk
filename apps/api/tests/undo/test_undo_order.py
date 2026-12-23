"""Undoing several things a bot did to the same file, email or draft (ADR 0051): whatever is pressed first, a person
gets back what was there before the bot came."""

import uuid
from collections.abc import Sequence
from datetime import timedelta
from typing import Any

import pytest

from src.core.database import utcnow
from src.models import Run, ToolExecution
from src.services import file_undo
from src.services.undo_marks import UNDO_LATER_FIRST
from src.services.undo_service import STILL_WORKING
from tests.checking.test_check_step import Office
from tests.undo.conftest import Desk, off, states

WORDS = "one two three four five six seven eight nine ten eleven twelve"
CHANGED = "This file was changed since, so it stays."
AGAIN = ("failed", UNDO_LATER_FIRST)


def save(text: str, path: str = "plan.md", **where: Any) -> tuple[str, dict[str, Any]]:
    return "files__save", {"path": path, "text": text, **where}


def edit(before: str, after: str, path: str = "plan.md") -> tuple[str, dict[str, Any]]:
    return "files__edit", {"path": path, "before": before, "after": after}


def delete(path: str = "plan.md") -> tuple[str, dict[str, Any]]:
    return "files__delete", {"path": path}


class Files:
    """Ali's `plan.md`, what bots did to it, and pressing Undo on the lines about that."""

    def __init__(self, office: Office) -> None:
        self.office = office

    async def upload(self, text: str, path: str = "plan.md") -> None:
        sent = await self.office.client.post(
            f"{self.office.org}/files",
            data={"botId": self.office.bot_id, "path": path},
            files={"file": ("f", text.encode())},
        )
        assert sent.status_code == 201, sent.text

    async def text(self, path: str = "plan.md", *, shared: bool = False) -> str | None:
        whose = {} if shared else {"botId": self.office.bot_id}
        listed = (await self.office.client.get(f"{self.office.org}/files", params=whose)).json()
        found = [file["id"] for file in listed if file["path"] == path]
        if not found:
            return None
        return (await self.office.client.get(f"{self.office.org}/files/{found[0]}/content")).text

    async def did(self, *script: Any) -> list[dict[str, Any]]:
        """One run that did this. The rows of its receipt about files."""
        self.office.worker.script = [*script, "Done."]
        run = await self.office.run("Rewrite it")
        if run.status == "waiting_approval":  # deleting asks at every level
            await self.office.approve()
            await self.office.app.state.runs.wait_until_idle()
            run = await self.office.ended(run.id)
        assert run.receipt is not None
        return [row for row in run.receipt["rows"] if row.get("undo")]

    async def press(self, *action_ids: str) -> list[tuple[str, str]]:
        answer = await self.office.client.post(f"{self.office.org}/actions/undo", json={"actionIds": action_ids})
        assert answer.status_code == 200, answer.text
        return [(result["state"], result["detail"]) for result in answer.json()["results"]]

    async def press_row(self, title: str) -> list[tuple[str, str]]:
        _, receipt = await self.office.last()
        (row,) = [row for row in receipt["rows"] if row["title"] == title]
        return await self.press(*row["undo"]["actionIds"])

    async def press_home(self, start: str) -> list[tuple[str, str]]:
        """The line on "While you were away" that starts like this, if it still has its button."""
        report = (await self.office.client.get(f"{self.office.org}/away")).json()
        lines = [action for item in report["done"] for action in item["actions"] if action["text"].startswith(start)]
        offered = [line["undo"]["actionIds"] for line in lines if line["undo"]]
        return await self.press(*offered[0]) if offered else []


@pytest.fixture
async def files(office: Office) -> Files:
    await office.set_bot(security_level="autonomous")
    ali = Files(office)
    await ali.upload(WORDS)
    return ali


# One file, changed again and again


@pytest.mark.parametrize("changes", [6, 12])
async def test_one_press_on_many_changes_of_a_file_brings_the_original_back(files: Files, changes: int) -> None:
    (row,) = await files.did(*(edit(word, word.upper()) for word in WORDS.split()[:changes]))
    assert row["count"] == changes
    assert {state for state, _ in await files.press(*row["undo"]["actionIds"])} == {"undone"}
    assert await files.text() == WORDS


async def test_an_earlier_change_waits_for_the_later_one_and_keeps_its_button(files: Files) -> None:
    await files.did(save("draft of the bot"), edit("draft", "final"))
    assert await files.press_row("plan.md saved") == [AGAIN]
    assert await files.text() == "final of the bot"
    assert (await files.press_row("plan.md changed"))[0][0] == "undone"
    assert (await files.press_row("plan.md saved"))[0][0] == "undone"
    assert await files.text() == WORDS


async def test_both_in_one_request_go_newest_first(files: Files) -> None:
    rows = await files.did(save("draft of the bot"), edit("draft", "final"))
    ids = [row["actionIds"][0] for row in rows]
    for asked in (ids, ids[::-1]):  # in whatever order they're asked for: again finds them undone
        assert [state for state, _ in await files.press(*asked)] == ["undone", "undone"]
    assert await files.text() == WORDS


@pytest.mark.parametrize("order", [("Saved", "Changed"), ("Changed", "Saved")])
async def test_home_brings_it_back_in_any_order(files: Files, order: Sequence[str]) -> None:
    """There, alike tools share a line: the two saves around a change are one button."""
    await files.did(save("draft one of the bot"), edit("one", "two"), save("draft three of the bot"))
    for start in [*order, *order]:
        await files.press_home(start)
    assert await files.text() == WORDS


async def test_deleted_and_made_again(files: Files) -> None:
    deleted, made = sorted(await files.did(delete(), save("The bot's own")), key=lambda row: str(row["title"]))
    assert await files.press(*deleted["actionIds"]) == [AGAIN]
    assert [state for state, _ in await files.press(*made["actionIds"], *deleted["actionIds"])] == ["undone"] * 2
    assert await files.text() == WORDS


async def test_another_runs_change_goes_first_too(files: Files) -> None:
    (first,) = await files.did(save("Monday's plan"))
    (second,) = await files.did(delete())
    (third,) = await files.did(save("Wednesday's plan"))
    assert await files.press(*first["actionIds"]) == [AGAIN]
    assert await files.press(*second["actionIds"]) == [AGAIN]
    for row in (third, second, first):
        assert (await files.press(*row["actionIds"]))[0][0] == "undone"
    assert await files.text() == WORDS


async def test_a_change_that_isnt_written_down_yet_goes_first_too(files: Files) -> None:
    """Another run has just saved the file, and its record doesn't say so yet: no reason to give up for good."""
    (first,) = await files.did(save("Monday's plan"))
    (second,) = await files.did(save("Tuesday's plan"))
    async with files.office.app.state.sessionmaker() as db:
        call = await db.get(ToolExecution, uuid.UUID(second["actionIds"][0]))
        run = await db.get(Run, call.run_id) if call else None
        assert call is not None and run is not None
        result, call.status, call.result, run.status = call.result, "started", None, "running"
        await db.commit()
        assert await files.press(*first["actionIds"]) == [AGAIN]
        call.status, call.result, run.status = "succeeded", result, "succeeded"
        await db.commit()
    for row in (second, first):
        assert (await files.press(*row["actionIds"]))[0][0] == "undone"
    assert await files.text() == WORDS


async def test_nor_one_that_is_written_down_while_the_undo_looks(files: Files, monkeypatch: pytest.MonkeyPatch) -> None:
    (first,) = await files.did(save("Monday's plan"))
    (second,) = await files.did(save("Tuesday's plan"))
    async with files.office.app.state.sessionmaker() as db:
        call = await db.get(ToolExecution, uuid.UUID(second["actionIds"][0]))
        run = await db.get(Run, call.run_id) if call else None
        assert call is not None and run is not None
        result, call.status, call.result, run.status = call.result, "started", None, "running"
        await db.commit()

        def then_it_ends(question: Any) -> Any:
            async def asked(*args: Any, **more: Any) -> bool:
                answer: bool = await question(*args, **more)
                call.status, call.result, run.status = "succeeded", result, "succeeded"
                await db.commit()
                return answer

            return asked

        for name in ("_being_changed", "_changed_again"):
            monkeypatch.setattr(file_undo, name, then_it_ends(getattr(file_undo, name)))
        assert await files.press(*first["actionIds"]) == [AGAIN]


async def test_the_bots_own_file_and_the_shared_one_are_two(files: Files) -> None:
    (own,) = await files.did(save("The bot's plan"))
    await files.did(save("Everyone's plan", shared=True))
    assert (await files.press(*own["actionIds"]))[0][0] == "undone"
    assert (await files.text(), await files.text(shared=True)) == (WORDS, "Everyone's plan")


async def test_a_persons_change_on_top_stays_and_holds_nothing_up(files: Files) -> None:
    (first,) = await files.did(save("Monday's plan"))
    (second,) = await files.did(save("Tuesday's plan"))
    await files.upload("Sara's words")
    assert await files.press(*first["actionIds"]) == [AGAIN]
    assert await files.press(*second["actionIds"]) == [("kept", CHANGED)]
    assert await files.press(*first["actionIds"]) == [("kept", CHANGED)]
    assert await files.text() == "Sara's words"


async def test_a_person_in_between_isnt_lost_when_the_bot_saves_the_same_again(files: Files) -> None:
    """A routine that writes the same words each day: undoing Monday's mustn't skip what Sara wrote after it."""
    (monday,) = await files.did(save("All fine."))
    await files.upload("Sara's words")
    (tuesday,) = await files.did(save("All fine."))
    assert await files.press(*monday["actionIds"]) == [AGAIN]
    assert (await files.press(*tuesday["actionIds"]))[0][0] == "undone"
    assert await files.text() == "Sara's words"


# Any other app: what changed is a place in it, from the whole to the part


async def test_what_was_done_to_the_whole_goes_before_what_was_done_to_a_part(desk: Desk) -> None:
    label, other, moved = await desk.did("mail/red", "mail/blue", "mail", account=await desk.connect())
    (result,) = (await desk.undone(label))["results"]
    assert (result["state"], result["detail"]) == AGAIN and desk.shelf.asked == []
    (row,) = await desk.rows()
    assert row["undo"] == {"actionIds": [moved, other, label], "removes": []} and row["undone"] is None
    assert states(await desk.undone(moved)) == ["undone"]
    assert states(await desk.undone(label)) == ["undone"]  # the other part has nothing to do with it
    assert off(desk.shelf) == ["mail", "mail/red"]


async def test_while_the_later_one_cant_be_reached_the_earlier_one_waits(desk: Desk) -> None:
    label, moved = await desk.did("mail/red", "mail", account=await desk.connect())
    desk.shelf.says["mail"] = 503
    assert states(await desk.undone(label, moved)) == ["failed", "failed"]
    assert off(desk.shelf) == ["mail"]
    desk.shelf.says["mail"] = 409  # it changed since, so it stays for good: nothing left to wait for
    assert states(await desk.undone(label, moved)) == ["undone", "kept"]


async def test_only_what_can_still_be_undone_is_waited_for(desk: Desk) -> None:
    account = await desk.connect()
    label, failed, same = await desk.did("mail/red", "mail", "mail", account=account)
    await desk.change(failed, status="failed")
    await desk.change(same, result={"put": ""})  # it found it like that, and changed nothing
    assert states(await desk.undone(label)) == ["undone"]


async def test_another_account_is_another_place(desk: Desk) -> None:
    here, there = await desk.connect("Team shelf"), await desk.connect("Another shelf")
    first, second = await desk.did("mail", "mail", account=here)
    await desk.change(second, connection_id=there)
    assert states(await desk.undone(first)) == ["undone"]


async def test_the_one_that_ended_last_is_the_later_one(desk: Desk) -> None:
    """Of two asked for together, the first can wait for a person while the second goes ahead."""
    first, second = await desk.did("mail/red", "mail", account=await desk.connect())
    await desk.change(first, finished_at=utcnow())
    await desk.change(second, finished_at=utcnow() - timedelta(minutes=5))
    assert states(await desk.undone(second)) == ["failed"]
    assert states(await desk.undone(first)) == ["undone"]
    assert uuid.UUID(second) and states(await desk.undone(second)) == ["undone"]


@pytest.mark.parametrize("status", ["waiting_handoff", "running", "waiting_approval"])
async def test_what_a_teammate_did_waits_for_the_bot_that_asked(desk: Desk, status: str) -> None:
    """It goes on with what came of it."""
    top = await desk.team.run(status=status, steps_used=2)
    middle = await desk.team.run(parent_run_id=top)
    (book,) = await desk.did("a book", account=await desk.connect(), parent_run_id=middle)
    (result,) = (await desk.undone(book))["results"]
    assert (result["state"], result["detail"]) == ("failed", STILL_WORKING) and desk.shelf.asked == []
