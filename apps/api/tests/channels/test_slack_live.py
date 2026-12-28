"""With everything going as on a real server: a line for the app, what was missed while away, and answers that find
their way by themselves."""

import asyncio
import gc
import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import delete, select, text, update

from src.channels import listener, outbox
from src.channels.base import Envelope
from src.channels.inbox import Inbox
from src.channels.listener import AppLine, HeldBack
from src.channels.outbox import Pump
from src.channels.slack.socket import Delivery, Hello
from src.core.breaker import NotAnswering
from src.core.database import as_utc, utcnow
from src.jobs import background
from src.jobs.tasks import JOBS
from src.models import ChannelAccount, ChannelApp, ChannelChat, ChannelUpdate
from src.services import channel_service
from tests.conftest import sql_statements
from tests.platform.test_ending import SLOW
from tests.support.slack_fake import APP_KEY, BOT_KEY, labels, shown, until
from tests.support.slack_office import SARA, Json, SlackOffice, live_office, slack_office


@pytest.fixture(autouse=True)
def no_working_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """It would be asked about after four seconds, and every test would wait for that."""
    monkeypatch.setattr(outbox, "WORKING", ())


@pytest.fixture
def app_lines(monkeypatch: pytest.MonkeyPatch) -> list[AppLine]:
    """Every line the listener began."""
    begun: list[AppLine] = []
    start = AppLine.start

    def starts(self: AppLine) -> None:
        begun.append(self)
        start(self)

    monkeypatch.setattr(AppLine, "start", starts)
    return begun


@pytest.fixture
def pump(monkeypatch: pytest.MonkeyPatch) -> list[Pump]:
    """The server's own, and nothing else that brings Slack up to date: `catch_up_channels` comes at every full ten
    minutes of the day, in the middle of a test too."""
    timed = JOBS.tasks["catch_up_channels"]
    monkeypatch.setitem(JOBS.tasks, timed.name, replace(timed, cron=None))
    begun: list[Pump] = []
    run = Pump.run

    async def runs(self: Pump) -> None:
        begun.append(self)
        await run(self)

    monkeypatch.setattr(Pump, "run", runs)
    return begun


async def all_heard(office: SlackOffice, pump: list[Pump]) -> None:
    """Until the pump has looked at everything so far, and Slack has it. A chat that isn't linked is announced last."""
    last = uuid.uuid4()
    office.runs.bus.announce(last)
    await until(lambda: last in pump[0]._not_linked)
    await office.idle()


@pytest.fixture
def no_clean_up() -> Iterator[None]:
    """Python frees what nobody uses any more whenever it likes. What a test needs mustn't come by that."""
    gc.disable()
    yield
    gc.enable()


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


async def test_new_keys_while_the_line_is_being_replaced(
    tmp_path: Path, app_lines: list[AppLine], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The line before still saves something. Else both stay open with the old keys, and no app is looked at again."""
    saving = asyncio.Event()

    async def slowly(*_: Any) -> None:
        saving.set()
        await asyncio.sleep(60)

    async with live_office(tmp_path) as office:
        with monkeypatch.context() as slow:
            slow.setattr(Inbox, "receive", slowly)
            office.slack.says(SARA, "One")
            await saving.wait()
            app_lines[-1]._line.renew()
            await until(lambda: office.slack.lines[0].closed)
        office.slack.app_key = "test-slack-newer-app-not-real-1234"
        keys = {"botKey": BOT_KEY, "appKey": office.slack.app_key}
        assert (await office.client.put(f"{office.org}/slack", json=keys)).status_code == 200
        await until(lambda: len(office.slack.lines) == 3 and office.slack.lines[1].closed)
        await soon(office, ["One"])


async def test_removing_it_closes_the_line(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await until(lambda: office.slack.lines[-1].closed)


async def is_busy(line: AppLine, office: SlackOffice) -> None:
    """The listener has asked the database something and waits for the answer, on a slow machine."""
    began = asyncio.Event()

    async def looks() -> None:
        async with office.db() as db:
            await db.execute(text("SELECT 1"))
            began.set()
            await db.execute(SLOW)

    line._later(looks())
    await began.wait()
    await asyncio.sleep(0.05)


async def test_the_server_ends_while_slack_is_being_removed(tmp_path: Path, app_lines: list[AppLine]) -> None:
    """`live_office` says what is left. A connection that was still closing was: the test after it waited for ever."""
    async with live_office(tmp_path) as office:
        await is_busy(app_lines[-1], office)
        assert (await office.client.delete(f"{office.org}/slack")).status_code == 204
        await until(lambda: office.slack.lines[-1].closed)


async def test_a_line_that_is_stopped_begins_nothing(tmp_path: Path, app_lines: list[AppLine]) -> None:
    async with live_office(tmp_path) as office:
        line, later = app_lines[-1], asyncio.Event()

        async def something_new() -> None:
            later.set()

        await is_busy(line, office)
        stopping = asyncio.create_task(line.stop())
        await asyncio.sleep(0.01)
        line._later(something_new())
        stopping.cancel()
        with pytest.raises(asyncio.CancelledError):
            await stopping
        assert not line._tasks
        assert line.ended
        await asyncio.sleep(0.01)
        assert not later.is_set()


async def test_a_line_that_ends_while_it_notes_something_locks_nothing(
    tmp_path: Path, app_lines: list[AppLine], no_clean_up: None
) -> None:
    """The database was locked for whatever came next: a message wasn't saved, and an answer didn't go out."""
    async with live_office(tmp_path) as office:
        line, began = app_lines[-1], asyncio.Event()
        note = f"UPDATE channel_apps SET name = name WHERE ({SLOW}) > 0 RETURNING id"  # noqa: S608  (our own words)

        async def notes() -> None:
            async with office.db() as db:
                await db.execute(text("SELECT 1"))
                began.set()
                await db.execute(text(note))

        line._later(notes())
        await began.wait()
        await asyncio.sleep(0.1)
        await line.stop()
        office.runs.channels.changed.set()
        await until(lambda: len(office.slack.lines) == 2)
        await office.says("Hello")
        assert await titles(office) == ["Hello"]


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
        await line._read_what_was_missed()
        reads = len(office.slack.called("conversations.history"))
        async with sql_statements(office.app) as asked:
            await line._read_what_was_missed()
        assert len(office.slack.called("conversations.history")) > reads
        assert asked == []


async def test_reading_back_waits_when_slack_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.channels.slack.client._seconds", lambda _: 0.01)
    async with slack_office() as office:
        office.slack.says(SARA, "While you were away", deliver=False)
        office.slack.trouble["conversations.history"] += ["slow down", "slow down"]
        await (await a_line(office))._read_what_was_missed()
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
            await line._read_what_was_missed()
            assert line._heard == heard  # it doesn't count as heard
        await line._read_what_was_missed()
        assert await titles(office) == ["Hello"]


class Clock:
    """Time that passes only while somebody waits. Slack counts its calls a minute by it."""

    def __init__(self, office: SlackOffice, monkeypatch: pytest.MonkeyPatch) -> None:
        self.now, self.waits = 0.0, 0
        office.slack.clock = lambda: self.now
        monkeypatch.setattr(listener, "_sleep", self.passes)

    async def passes(self, seconds: float) -> None:
        self.now += seconds
        self.waits += 1


async def connected_long_ago(office: SlackOffice, days: int = 40) -> None:
    """Sara connected then, so what she wrote since is hers."""
    for each in office.slack.conversations[office.slack.dm(SARA)]:
        each["ts"] = f"{float(each['ts']) - days * 86_400:.6f}"
    async with office.db() as db:
        await db.execute(update(ChannelAccount).values(linked_at=utcnow() - timedelta(days=days)))
        await db.commit()


async def away_for_an_hour(office: SlackOffice) -> AppLine:
    line = await a_line(office)
    line._heard = utcnow() - timedelta(hours=1)
    return line


async def last_words(office: SlackOffice, title: str) -> str:
    thread = next(each for each in await office.slack_threads() if each["title"] == title)
    text: str = (await office.messages(thread["id"]))[-1]["parts"][0]["text"]
    return text


async def test_sixty_threads_at_fifty_calls_a_minute(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing is lost when Slack says "not so fast" in the middle, and new messages don't wait for old threads."""
    async with slack_office() as office:
        await connected_long_ago(office)
        threads = [await office.says(f"Chat {number}", ago=7200) for number in range(60)]
        clock, line = Clock(office, monkeypatch), await away_for_an_hour(office)
        office.slack.calls.clear()
        for number, thread in enumerate(threads):
            office.slack.says(SARA, f"Reply {number}", thread=thread["ts"], ago=1200, deliver=False)
        office.slack.says(SARA, "Something new", ago=1200, deliver=False)
        saved: list[str] = []
        receive = office.door.receive

        async def noted(envelope: Envelope) -> None:
            saved.append(envelope.body["event"]["text"])
            await receive(envelope)

        monkeypatch.setattr(office.door, "receive", noted)
        await line._read_what_was_missed()
        assert saved[0] == "Something new"
        assert sorted(saved[1:]) == sorted(f"Reply {number}" for number in range(60))  # each of them, once
        assert (clock.waits, 60 <= clock.now < 70) == (1, True)
        assert len(office.slack.called("conversations.replies")) <= 63  # it went on where it was
        assert await last_words(office, "Chat 59") == "Reply 59"
        assert utcnow() - line._heard < timedelta(minutes=1)


async def test_a_thread_that_stays_unread_is_noted_for_the_next_round(monkeypatch: pytest.MonkeyPatch) -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=7200)
        two = await office.says("Two", ago=7200)
        Clock(office, monkeypatch)
        line = await away_for_an_hour(office)
        before = line._heard
        office.slack.says(SARA, "To one", thread=one["ts"], ago=1200, deliver=False)
        office.slack.says(SARA, "To two", thread=two["ts"], ago=1200, deliver=False)
        office.slack.trouble["conversations.replies"] += ["slow down"] * listener.TRIES
        await line._read_what_was_missed()
        assert sorted([await last_words(office, "One"), await last_words(office, "Two")]) != ["To one", "To two"]
        # What comes in meanwhile doesn't make it look as if everything had been heard: after a restart too.
        office.slack.says(SARA, "Three")
        await line._pass_on(Envelope(await office.app_id(), "events_api", office.slack.sent[-1]["payload"]))
        assert line._heard == before
        async with office.db() as db:
            saved = await db.scalar(select(ChannelApp.last_heard_at))
        assert saved is None or as_utc(saved) <= before
        await line._read_what_was_missed()
        assert [await last_words(office, "One"), await last_words(office, "Two")] == ["To one", "To two"]
        assert line._heard > before


async def test_a_reply_to_something_that_was_missed_too() -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        line = await away_for_an_hour(office)
        new = office.slack.says(SARA, "Something new", ago=2400, deliver=False)
        office.slack.says(SARA, "And one more thing", thread=new["ts"], ago=1800, deliver=False)
        await line._read_what_was_missed()
        assert await last_words(office, "Something new") == "And one more thing"


async def comes(line: AppLine, envelope: Json) -> None:
    """Down the line, as Slack brings it."""
    await line._take(Delivery(envelope["type"], envelope["payload"]))


async def said(office: SlackOffice, title: str) -> list[str]:
    """What Sara said in that chat, in the order the bot reads it."""
    thread = next(each for each in await office.slack_threads() if each["title"] == title)
    messages = await office.messages(thread["id"])
    return [each["parts"][0]["text"] for each in messages if each["author"]["type"] == "user"]


def while_slack_says_wait(
    office: SlackOffice, line: AppLine, thread: str, monkeypatch: pytest.MonkeyPatch
) -> list[asyncio.Task[None]]:
    """The first look back has to wait, and meanwhile a reply comes down the line."""
    coming: list[asyncio.Task[None]] = []
    office.slack.trouble["conversations.history"].append("slow down")

    async def meanwhile(_: float) -> None:
        if not coming:
            office.slack.says(SARA, "Second", thread=thread)
            coming.append(asyncio.create_task(comes(line, office.slack.sent[-1])))
        await asyncio.sleep(0.01)

    monkeypatch.setattr(listener, "_sleep", meanwhile)
    return coming


async def test_a_reply_waits_for_what_was_missed_before_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Or the bot would read "No, Thursday" before the "Tuesday?" it's about."""
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=7200)
        for number in range(3):
            await office.says(f"Chat {number}", ago=7000)
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "First", thread=one["ts"], ago=1200, deliver=False)
        coming = while_slack_says_wait(office, line, one["ts"], monkeypatch)
        await line._read_what_was_missed()
        await asyncio.gather(*coming)
        assert await said(office, "One") == ["One", "First", "Second"]


async def test_a_reply_waits_when_what_it_replies_to_was_missed_too(monkeypatch: pytest.MonkeyPatch) -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        line = await away_for_an_hour(office)
        new = office.slack.says(SARA, "Something new", ago=1200, deliver=False)
        office.slack.says(SARA, "First", thread=new["ts"], ago=900, deliver=False)
        coming = while_slack_says_wait(office, line, new["ts"], monkeypatch)
        await line._read_what_was_missed()
        await asyncio.gather(*coming)
        assert await said(office, "Something new") == ["Something new", "First", "Second"]


async def test_a_reply_right_after_a_gap_comes_after_what_was_missed_in_it(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        one = await office.says("One")
        office.slack.says(SARA, "First", thread=one["ts"], deliver=False)
        lines = len(office.slack.lines)
        office.slack.lines[-1].cut()
        await until(lambda: len(office.slack.lines) > lines)
        await office.says("Second", thread=one["ts"])  # until it's confirmed
        assert await said(office, "One") == ["One", "First", "Second"]


async def test_a_reply_where_nothing_was_missed_waits_for_nothing() -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=600)
        line = await a_line(office)
        await line._read_what_was_missed()
        reads = len(office.slack.called("conversations.replies"))
        office.slack.says(SARA, "Second", thread=one["ts"])
        await comes(line, office.slack.sent[-1])
        assert await said(office, "One") == ["One", "Second"]
        assert len(office.slack.called("conversations.replies")) == reads


async def test_a_reply_in_a_thread_that_cannot_be_read_is_answered_all_the_same() -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=7200)
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "First", thread=one["ts"], ago=1200, deliver=False)
        office.slack.trouble["conversations.replies"] += ["missing_scope"] * 2
        await line._read_what_was_missed()
        office.slack.says(SARA, "Second", thread=one["ts"])
        await comes(line, office.slack.sent[-1])
        assert await said(office, "One") == ["One", "Second"]
        await line._read_what_was_missed()  # late is better than never
        assert await said(office, "One") == ["One", "Second", "First"]


async def test_the_line_goes_on_while_a_reply_waits_and_a_repeat_is_confirmed(monkeypatch: pytest.MonkeyPatch) -> None:
    """Slack brings again what isn't confirmed. It's saved once, and confirmed only then."""
    monkeypatch.setattr(listener, "HELD_FOR", 0.01)
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=7200)
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "First", thread=one["ts"], ago=1200, deliver=False)
        office.slack.trouble["conversations.history"].append("slow down")
        over = asyncio.Event()

        async def for_a_minute(_: float) -> None:
            await over.wait()

        monkeypatch.setattr(listener, "_sleep", for_a_minute)
        reading = asyncio.create_task(line._read_what_was_missed())
        await until(line._read_back.locked)
        office.slack.says(SARA, "Second", thread=one["ts"])
        for _ in range(2):
            with pytest.raises(HeldBack):
                await comes(line, office.slack.sent[-1])
        over.set()
        await reading
        assert await said(office, "One") == ["One", "First", "Second"]
        await comes(line, office.slack.sent[-1])
        assert await said(office, "One") == ["One", "First", "Second"]


async def shares_its_keys(office: SlackOffice, since: timedelta) -> None:
    async with office.db() as db:
        await db.execute(update(ChannelApp).values(shared_since=utcnow() - since))
        await db.commit()


async def test_what_another_server_got_is_not_read_back_and_answered_twice() -> None:
    """Slack gives each message to one of the two. What came to the other one is missing here, and answered there."""
    async with slack_office() as office:
        await connected_long_ago(office)
        one = await office.says("One", ago=7200)
        await shares_its_keys(office, timedelta(minutes=30))
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "Before that", ago=2400, deliver=False)
        office.slack.says(SARA, "Theirs", ago=600, deliver=False)
        office.slack.says(SARA, "Theirs too", thread=one["ts"], ago=600, deliver=False)
        await line._read_what_was_missed()
        assert await titles(office) == ["Before that", "One"]

        office.slack.says(SARA, "Ours", thread=one["ts"])
        await comes(line, office.slack.sent[-1])
        assert await said(office, "One") == ["One", "Ours"]

        # The other one is gone: what comes from now on is ours again, and what it answered stays answered.
        line._latest = Hello(office.slack.app_id, 1)
        await line._after_opening(line._latest)
        assert (await app_out(office))["shared"] is False
        office.slack.says(SARA, "Missed", deliver=False)
        await line._read_what_was_missed()
        assert await titles(office) == ["Before that", "Missed", "One"]
        assert await said(office, "One") == ["One", "Ours"]


async def test_what_was_written_while_neither_was_there_is_read_back() -> None:
    """The other server was switched off, and this one was away for a while after that."""
    async with slack_office() as office:
        await connected_long_ago(office)
        await office.says("One", ago=9000)
        await shares_its_keys(office, timedelta(hours=2))
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "Theirs", ago=3900, deliver=False)
        office.slack.says(SARA, "Nobody's", ago=1200, deliver=False)
        line._latest = Hello(office.slack.app_id, 1, after_a_gap=True)
        await line._after_opening(line._latest)
        assert await titles(office) == ["Nobody's", "One"]


async def test_threads_from_before_a_long_silence_are_read_too() -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        old = await office.says("Old", ago=600)
        async with office.db() as db:
            await db.execute(update(ChannelChat).values(last_used_at=utcnow() - timedelta(days=12)))
            await db.commit()
        line = await a_line(office)
        line._heard = utcnow() - timedelta(days=10)
        office.slack.says(SARA, "Still there?", thread=old["ts"], deliver=False)
        await line._read_what_was_missed()
        assert await last_words(office, "Old") == "Still there?"


async def test_when_the_conversations_cannot_be_looked_up_they_are_next_time(monkeypatch: pytest.MonkeyPatch) -> None:
    async with slack_office() as office:
        await connected_long_ago(office)
        line = await away_for_an_hour(office)
        office.slack.says(SARA, "Hello", ago=1200, deliver=False)

        async def away() -> None:
            raise RuntimeError("The database is away.")

        with monkeypatch.context() as broken:
            broken.setattr(line, "_load_conversations", away)
            with pytest.raises(RuntimeError):
                await line._read_what_was_missed()
        await line._read_what_was_missed()
        assert await titles(office) == ["Hello"]


async def last_heard(office: SlackOffice) -> datetime:
    async with office.db() as db:
        saved = await db.scalar(select(ChannelApp.last_heard_at))
    assert saved is not None
    return as_utc(saved)


async def test_while_nobody_writes_it_is_noted_once_an_hour_that_all_is_well() -> None:
    async with slack_office() as office:
        line = await away_for_an_hour(office)
        await line._read_what_was_missed()
        assert utcnow() - await last_heard(office) < timedelta(minutes=1)
        async with sql_statements(office.app) as asked:
            await line._read_what_was_missed()
        assert asked == []
        assert line._saved_at is not None
        line._saved_at -= timedelta(minutes=61)
        async with sql_statements(office.app) as asked:
            await line._read_what_was_missed()
        assert [each.split()[:2] for each in asked] == [["UPDATE", "channel_apps"]]


async def test_after_a_quiet_month_nobody_hears_that_we_were_away() -> None:
    """What was answered then is forgotten by now, and must not look like something we missed."""
    async with slack_office() as office:
        await office.says("Long ago")
        await connected_long_ago(office, days=32)
        async with office.db() as db:
            await db.execute(delete(ChannelUpdate))
            await db.execute(update(ChannelApp).values(last_heard_at=utcnow() - timedelta(days=33)))
            await db.commit()
        before = office.slack.texts(SARA)
        await (await a_line(office))._read_what_was_missed()
        await office.idle()
        assert office.slack.texts(SARA) == before
        assert await titles(office) == ["Long ago"]


# Without Slack


async def test_where_nobody_uses_slack_the_database_is_asked_nothing() -> None:
    async with slack_office(set_up=False) as office:
        await listener.Listener(office.runs, office.door)._look()
        async with sql_statements(office.app) as asked:
            office.pump.hear(uuid.uuid4())
            await office.pump.wake_jobs()
            await outbox.catch_up(office.runs, utcnow())
        assert asked == []
        (timed,) = [task for task in JOBS.periodic if task.name == "catch_up_channels"]
        assert timed.cron == "*/10 * * * *"


async def test_the_listener_looks_when_told_and_every_ten_minutes(monkeypatch: pytest.MonkeyPatch) -> None:
    assert listener.LOOK_EVERY == 600
    looked: list[float] = []

    async def look(_: listener.Listener) -> None:
        looked.append(asyncio.get_running_loop().time())

    monkeypatch.setattr(listener.Listener, "_look", look)
    async with slack_office(set_up=False) as office:
        listening = asyncio.create_task(listener.Listener(office.runs, office.door).run())
        await until(lambda: len(looked) == 1)
        await asyncio.sleep(0.05)
        assert len(looked) == 1
        office.runs.channels.changed.set()
        await until(lambda: len(looked) == 2)
        monkeypatch.setattr(listener, "LOOK_EVERY", 0.01)
        office.runs.channels.changed.set()
        await until(lambda: len(looked) > 4)
        listening.cancel()
        await asyncio.gather(listening, return_exceptions=True)


async def test_nobody_listens_to_other_processes_until_somebody_uses_slack() -> None:
    """`listen_to_postgres` keeps a connection open while the bus is in use, and asks the database something on it
    every minute."""
    async with slack_office(set_up=False) as office:
        bus = office.runs.bus
        tasks = background._channels(office.runs)
        try:
            await until(lambda: office.runs.channels.in_use is False)
            await asyncio.sleep(0.05)
            assert not bus.in_use
            office.runs.channels.looked(in_use=True)
            await until(lambda: bus.in_use)
            with bus.listen(uuid.uuid4()):
                pass
            assert bus.in_use  # somebody closed a page, and Slack still listens
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


async def test_what_the_bus_did_not_hear_goes_out_once_it_is_back(tmp_path: Path, pump: list[Pump]) -> None:
    async with live_office(tmp_path) as office:
        await office.says("Hello")
        (thread,) = await office.slack_threads()
        await all_heard(office, pump)
        with pytest.MonkeyPatch.context() as away:
            away.setattr(office.runs.bus, "announce", lambda _: None)
            await office.bot_says(thread["id"], "Nobody heard this", catch_up=False)
            await asyncio.sleep(0.7)  # longer than the pump gathers
        assert not any("Nobody heard this" in shown(each) for each in office.since())
        office.runs.bus.announce_all()
        await until(lambda: any("Nobody heard this" in shown(each) for each in office.since()))


@pytest.mark.parametrize(
    ("told", "times", "wait"), [("by name", 3, 0.05), ("that something was missed", 3, 0.05), ("by name", 1, 600.0)]
)
async def test_what_the_pump_could_not_look_up_goes_out_soon_after(
    tmp_path: Path, pump: list[Pump], monkeypatch: pytest.MonkeyPatch, told: str, times: int, wait: float
) -> None:
    """The bus is back on a connection of its own, while others are still told that the database doesn't answer. And
    after a long wait has begun, the bus coming back ends it."""
    monkeypatch.setattr(outbox, "LOOK_AGAIN", (wait, wait))
    refused: list[str] = []
    async with live_office(tmp_path) as office:
        await office.says("Hello")
        (thread,) = await office.slack_threads()
        await all_heard(office, pump)
        with pytest.MonkeyPatch.context() as away:
            away.setattr(office.runs.bus, "announce", lambda _: None)
            await office.bot_says(thread["id"], "It took a while", catch_up=False)

        class NotYet:
            """The server as the pump sees it: its first looks at the database are refused."""

            def __getattr__(self, name: str) -> Any:
                if name == "sessionmaker" and len(refused) < times:
                    refused.append(name)
                    raise NotAnswering("the database didn't answer a moment ago")
                return getattr(office.runs, name)

        monkeypatch.setattr(pump[0], "_runs", NotYet())
        if told == "by name":
            office.runs.bus.announce(uuid.UUID(thread["id"]))
        else:
            office.runs.bus.announce_all()
        await until(lambda: len(refused) == times)
        if wait > 1:
            office.runs.bus.announce_all()
        await until(lambda: any("It took a while" in shown(each) for each in office.since()))


async def test_while_the_database_is_gone_the_pump_looks_less_and_less(monkeypatch: pytest.MonkeyPatch) -> None:
    """It may be gone for days. When the bus has news, it begins again at ten seconds."""
    waits: list[float | None] = []

    async def news(_: Pump, within: float | None) -> bool:
        waits.append(within)
        if len(waits) == 12:
            await asyncio.Event().wait()
        return within is None or len(waits) == 10  # at the start, and when the bus is back

    async def gone(*_: Any) -> None:
        raise NotAnswering("the database didn't answer a moment ago")

    monkeypatch.setattr(Pump, "_news", news)
    monkeypatch.setattr(outbox, "catch_up", gone)
    async with slack_office(set_up=False) as office:
        office.runs.channels.looked(in_use=True)
        pumping = asyncio.create_task(Pump(office.runs, gather_seconds=0).run())
        await until(lambda: len(waits) == 12)
        pumping.cancel()
        await asyncio.gather(pumping, return_exceptions=True)
    assert waits == [None, 10, 20, 40, 80, 160, 320, 600, 600, 600, 10, 20]


async def test_a_suspicion_about_the_keys_does_not_keep_the_line_closed(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        async with office.db() as db:
            await db.execute(update(ChannelApp).values(last_error=channel_service.DIFFERENT_APPS))
            await db.commit()
        opened = len(office.slack.lines)
        after_a_restart = listener.Listener(office.runs, office.door)
        await after_a_restart._look()
        await until(lambda: len(office.slack.lines) > opened)
        await asyncio.sleep(0.05)
        assert not office.slack.lines[-1].closed
        await asyncio.gather(*(line.stop() for line in after_a_restart._kept.values()))


async def test_a_card_still_works_after_the_line_changed(tmp_path: Path) -> None:
    async with live_office(tmp_path) as office:
        await office.says("bots")
        card = office.since()[-1]
        assert labels(card) == ["Ada", "Max"]
        office.slack.lines[-1].put({"type": "disconnect", "reason": "warning"})
        await until(lambda: len(office.slack.lines) == 2 and office.slack.lines[0].closed)
        await office.presses("Max")
        await until(lambda: shown(office.since()[-1]).startswith("Hi, I'm Max"))
