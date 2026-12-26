"""With everything going as on a real server: a line for the app, what was missed while away, and answers that find
their way by themselves."""

import asyncio
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select, update

from src.channels import listener, outbox
from src.channels.listener import AppLine
from src.models import ChannelApp
from src.services import channel_service
from tests.conftest import sql_statements
from tests.support.slack_fake import APP_KEY, BOT_KEY, labels, shown, until
from tests.support.slack_office import SARA, Json, SlackOffice, live_office, slack_office


@pytest.fixture(autouse=True)
def no_working_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """It would be asked about after four seconds, and every test would wait for that."""
    monkeypatch.setattr(outbox, "WORKING", ())


async def app_out(office: SlackOffice) -> Json:
    found: Json = (await office.client.get(f"{office.org}/slack")).json()["app"]
    return found


async def titles(office: SlackOffice) -> list[str]:
    return sorted(each["title"] for each in await office.slack_threads())


async def soon(office: SlackOffice, wanted: list[str]) -> None:
    """Until these chats are there."""
    for _ in range(100):
        if await titles(office) == wanted:
            return
        await asyncio.sleep(0.05)
    assert await titles(office) == wanted


async def test_the_whole_way(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Connect, ask, get an answer, approve, stop: only through the line and the pump. And no key in any log line."""
    caplog.set_level("DEBUG")
    async with live_office(tmp_path) as office:
        await office.says("Write to Omar")
        (thread,) = await office.slack_threads()
        approval_id = await office.asks(thread["id"], catch_up=False)
        await until(lambda: any("needs your yes" in shown(each) for each in office.since()))
        await office.presses("Approve")
        assert (await office.approval(approval_id)).status == "approved"
        await until(lambda: any("You approved this." in shown(each) for each in office.since()))
        await office.bot_says(thread["id"], "Omar knows.", catch_up=False)
        await until(lambda: any(shown(each).startswith("Omar knows.") for each in office.since()))
        assert (await app_out(office))["lastHeardAt"] is not None
        slack = office.slack
    assert all(line.closed for line in slack.lines)
    assert BOT_KEY not in caplog.text
    assert APP_KEY not in caplog.text
    assert "ticket=" not in caplog.text


async def test_what_was_written_while_we_were_away(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        first = await office.says("One")
        office.slack.says(SARA, "Two", deliver=False)
        office.slack.says(SARA, "A reply", thread=first["ts"], deliver=False)
        office.slack.lines[-1].cut()
        await soon(office, ["One", "Two"])
        thread = next(each for each in await office.slack_threads() if each["title"] == "One")
        for _ in range(100):
            if len(await office.messages(thread["id"])) == 2:
                break
            await asyncio.sleep(0.05)
        assert len(await office.messages(thread["id"])) == 2


async def test_new_keys_close_the_old_line_first(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        office.slack.app_key = "test-slack-newer-app-not-real-1234"
        keys = {"botKey": BOT_KEY, "appKey": office.slack.app_key}
        assert (await office.client.put(f"{office.org}/slack", json=keys)).status_code == 200
        await until(lambda: len(office.slack.lines) == 2 and office.slack.lines[0].closed)
        await office.says("Hello")
        assert office.slack.called("apps.connections.open")[-1].key == office.slack.app_key
        assert await titles(office) == ["Hello"]


async def test_removing_it_closes_the_line(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await until(lambda: office.slack.lines[-1].closed)


@pytest.mark.parametrize(
    ("answer", "why"),
    [("invalid_auth", channel_service.REMOVED_THERE), ("missing_scope", channel_service.LINE_REFUSED)],
)
async def test_a_key_that_stopped_working_is_said_in_settings(tmp_path: Path, answer: str, why: str) -> None:
    async with live_office(tmp_path) as office:
        office.slack.trouble["apps.connections.open"].append(answer)
        office.slack.lines[-1].cut()
        for _ in range(100):
            if (await app_out(office))["state"] == "broken":
                break
            await asyncio.sleep(0.05)
        assert (await app_out(office))["problem"] == why
        opened = len(office.slack.called("apps.connections.open"))
        await asyncio.sleep(0.1)
        assert len(office.slack.called("apps.connections.open")) == opened  # quiet until somebody does something
        await office.set_up()
        await office.says("Back again")
        assert (await app_out(office))["state"] == "on"


async def test_one_that_was_broken_is_tried_again_at_the_next_start(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        async with office.db() as db:
            await db.execute(update(ChannelApp).values(state="broken", last_error=channel_service.REMOVED_THERE))
            await db.commit()
        office.runs.channels.changed.set()
        await until(lambda: all(line.closed for line in office.slack.lines))
        listening = asyncio.create_task(listener.Listener(office.runs, office.door).run())
        try:
            for _ in range(100):
                if (await app_out(office))["state"] == "on":
                    break
                await asyncio.sleep(0.02)
            assert (await app_out(office))["problem"] is None
        finally:
            listening.cancel()
            await asyncio.gather(listening, return_exceptions=True)
        assert all(line.closed for line in office.slack.lines)


async def test_another_server_with_the_same_keys_is_noticed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(listener, "LOOK_AGAIN", 0.0)

    async def shared(office: SlackOffice, wanted: bool) -> bool:
        for _ in range(100):
            if (await app_out(office))["shared"] is wanted:
                return True
            await asyncio.sleep(0.05)
        return False

    async with live_office(tmp_path, connected=False) as office:
        assert (await app_out(office))["shared"] is False
        office.slack.other_lines = 1
        office.slack.lines[-1].put({"type": "disconnect", "reason": "refresh_requested"})
        assert await shared(office, True)
        office.slack.other_lines = 0
        office.slack.lines[-1].put({"type": "disconnect", "reason": "refresh_requested"})
        assert await shared(office, False)


# Without the server around it


async def a_line(office: SlackOffice) -> AppLine:
    async with office.db() as db:
        app = (await db.scalars(select(ChannelApp))).one()
        return AppLine(office.runs, office.door, app)


async def test_while_nobody_writes_the_database_is_left_alone() -> None:
    async with slack_office() as office:
        await office.says("Hello")
        line = await a_line(office)
        await line._read_what_was_missed(everything=True)
        reads = len(office.slack.called("conversations.history"))
        async with sql_statements(office.app) as asked:
            await line._read_what_was_missed(everything=False)
        assert len(office.slack.called("conversations.history")) > reads
        assert asked == []


async def test_reading_back_waits_when_slack_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.channels.slack.client._seconds", lambda _: 0.01)
    async with slack_office() as office:
        office.slack.says(SARA, "While you were away", deliver=False)
        office.slack.trouble["conversations.history"] += ["slow down", "slow down"]
        await (await a_line(office))._read_what_was_missed(everything=True)
        assert await titles(office) == ["While you were away"]


async def test_what_could_not_be_saved_is_read_again(monkeypatch: pytest.MonkeyPatch) -> None:
    async with slack_office() as office:
        line = await a_line(office)
        office.slack.says(SARA, "Hello", deliver=False)

        async def away(_: Any) -> None:
            raise RuntimeError("The database is away.")

        with monkeypatch.context() as broken:
            broken.setattr(office.door, "receive", away)
            heard = line._heard
            await line._read_what_was_missed(everything=True)
            assert line._heard == heard  # it doesn't count as heard
        await line._read_what_was_missed(everything=False)
        assert await titles(office) == ["Hello"]


async def test_a_card_still_works_after_the_line_changed(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        await office.says("bots")
        card = office.since()[-1]
        assert labels(card) == ["Ada", "Max"]
        office.slack.lines[-1].put({"type": "disconnect", "reason": "warning"})
        await until(lambda: len(office.slack.lines) == 2 and office.slack.lines[0].closed)
        await office.presses("Max")
        await until(lambda: shown(office.since()[-1]).startswith("Hi, I'm Max"))
