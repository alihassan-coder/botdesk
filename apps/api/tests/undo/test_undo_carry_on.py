"""Continue and Try again after an undo (ADR 0051): the run's saved step still says that what was undone was done,
so a new message goes on instead, and that run reads in the chat what is gone."""

import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.core.errors import Conflict
from src.models import Run, ToolExecution
from src.models.run import FINISHED_STATUSES
from src.services import run_retry_service
from tests.checking.test_check_step import Office
from tests.undo.conftest import Desk, states

CANT_GO_ON = "Something this bot did was undone, so it can't just go on. Tell it what to do now."
SAVE = ("files__save", {"path": "plan.md", "text": "The bot's plan"})


async def _act(office: Office, what: str, run: Run) -> httpx.Response:
    return await office.client.post(f"{office.org}/runs/{run.id}/{what}")


async def _undo_all(office: Office, run: Run) -> list[str]:
    async with office.app.state.sessionmaker() as db:
        ids = await db.scalars(select(ToolExecution.id).where(ToolExecution.run_id == run.id))
        body = {"actionIds": [str(action_id) for action_id in ids]}
    return states((await office.client.post(f"{office.org}/actions/undo", json=body)).json())


async def _limit_stop(office: Office) -> dict[str, Any]:
    (reply, *_) = [
        m for m in (await office.client.get(f"{office.chat}/messages")).json() if m["author"]["type"] == "bot"
    ]
    (part,) = [part for part in reply["parts"] if part["type"] == "limit-stop"]
    return dict(part)


@pytest.fixture
async def stopped(office: Office) -> Run:
    """It saved a file, and stopped at its limit of steps."""
    await office.set_bot(security_level="autonomous", max_steps=1)
    office.worker.script = [SAVE, "I got this far."]
    run = await office.run("Write the plan, then mail it")
    assert (run.status, run.error_code) == ("succeeded", "limit")
    return run


async def test_continue_after_an_undo_asks_for_a_message(office: Office, stopped: Run) -> None:
    assert "cantContinue" not in await _limit_stop(office)
    assert await _undo_all(office, stopped) == ["undone"]
    assert (await _limit_stop(office))["cantContinue"] == CANT_GO_ON
    asked = len(office.worker.prompts)
    refused = await _act(office, "continue", stopped)
    assert (refused.status_code, refused.json()) == (409, {"detail": CANT_GO_ON, "code": "send_instead"})
    await office.app.state.runs.wait_until_idle()
    assert len(office.worker.prompts) == asked
    assert (await office.ended(stopped.id)).status in FINISHED_STATUSES  # it isn't queued after all

    office.worker.script = ["I'll write it again."]
    assert (await office.run("Continue where you left off.")).status == "succeeded"
    read = "\n".join(str(message.content) for message in office.worker.prompts[-1])
    assert "undid: plan.md saved" in read


async def test_continue_goes_on_when_the_undo_changed_nothing(office: Office, stopped: Run) -> None:
    sent = await office.client.post(
        f"{office.org}/files",
        data={"botId": office.bot_id, "path": "plan.md"},
        files={"file": ("f", b"Sara's words")},
    )
    assert sent.status_code == 201
    assert await _undo_all(office, stopped) == ["kept"]
    assert "cantContinue" not in await _limit_stop(office)
    office.worker.script = ["Finished."]
    assert (await _act(office, "continue", stopped)).status_code == 200
    await office.app.state.runs.wait_until_idle()
    assert (await office.replies())[-1][0].endswith("Finished.")


@pytest.mark.parametrize("ended", ["failed", "cancelled"])
async def test_try_again_after_an_undo_asks_for_a_message(office: Office, ended: str) -> None:
    """Failed: it would go on from its saved step. Stopped: it would start afresh, and read the chat only up to
    the message it answered, so neither would hear of the undo."""
    await office.set_bot(security_level="autonomous")
    office.worker.script = [SAVE, RuntimeError("The provider went away."), "Your plan is saved."]
    run = await office.run("Write the plan")
    assert run.status == "failed"
    if ended == "cancelled":
        async with office.app.state.sessionmaker() as db:
            row = await db.get(Run, run.id)
            row.status, row.error = "cancelled", None
            await db.commit()
    assert await _undo_all(office, run) == ["undone"]
    refused = await _act(office, "retry", run)
    assert (refused.status_code, refused.json()) == (409, {"detail": CANT_GO_ON, "code": "send_instead"})
    await office.app.state.runs.wait_until_idle()
    assert (await office.ended(run.id)).status == ended
    async with office.app.state.sessionmaker() as db:
        assert list(await db.scalars(select(Run.id))) == [run.id]


# With an app outside BotDesk, and a teammate


async def _retry(desk: Desk, run_id: uuid.UUID) -> tuple[int, str, str | None]:
    answer = await desk.team.client.post(f"{desk.org}/runs/{run_id}/retry")
    said = answer.json()
    return answer.status_code, said["detail"], said.get("code")


async def _run_of(desk: Desk, action_id: str) -> uuid.UUID:
    run_id = (await desk.call(action_id)).run_id
    async with desk.team.db() as db:
        run = await db.get(Run, run_id)
        assert run is not None
        run.reply_message_id = None  # it ended before it answered
        await db.commit()
    return run_id


async def test_what_was_undone_isnt_said_to_be_done(desk: Desk) -> None:
    """It names what a new message would do twice: not what's gone."""
    book, lamp = await desk.did("a book", "a lamp", account=await desk.connect(), status="cancelled")
    run_id = await _run_of(desk, book)
    status, detail, code = await _retry(desk, run_id)
    assert (status, code) == (409, None) and "2 times" in detail
    assert states(await desk.undone(lamp)) == ["undone"]
    status, detail, code = await _retry(desk, run_id)
    assert (status, code) == (409, None) and "It already" in detail and "2 times" not in detail
    assert states(await desk.undone(book)) == ["undone"]
    assert await _retry(desk, run_id) == (409, CANT_GO_ON, "send_instead")


async def test_what_a_teammate_did_counts_too(desk: Desk) -> None:
    asked = await desk.team.run(status="failed", steps_used=2)
    (book,) = await desk.did("a book", account=await desk.connect(), parent_run_id=asked)
    assert states(await desk.undone(book)) == ["undone"]
    assert await _retry(desk, asked) == (409, CANT_GO_ON, "send_instead")


async def test_an_undo_whose_answer_got_lost_counts_too(desk: Desk) -> None:
    """The app may have done it: the run would go on as if nothing had happened."""
    (book,) = await desk.did("a book", account=await desk.connect(), error_code="limit", steps_used=3)
    desk.shelf.says["a book"] = 503
    assert states(await desk.undone(book)) == ["failed"]
    runs = desk.team.app.state.runs
    async with desk.team.db() as db:
        run = await db.get(Run, (await desk.call(book)).run_id)
        assert run is not None
        with pytest.raises(Conflict, match="it may be undone all the same"):
            await run_retry_service.carry_on(
                db, run, user_id=desk.team.ali, saved_step=True, registry=runs.registry, settings=runs.settings
            )
