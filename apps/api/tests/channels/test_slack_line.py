"""One line to Slack and its rules: save first, `hello`, no gap at a restart, silence, and what ends it for good."""

import asyncio
import contextlib
import gc
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import pytest

from src.channels.base import Gone, NotSent, Refused
from src.channels.slack.socket import Delivery, Hello, Line, LineBroke, SlackLine
from tests.support.slack_fake import FakeSlack, until


class Heard:
    def __init__(self) -> None:
        self.deliveries: list[Delivery] = []
        self.hellos: list[Hello] = []
        self.hellos_before: list[int] = []  # how many there were at each delivery
        self.fails = 0
        self.takes = 0.0  # seconds to save one
        self.saving = 0  # how many it began to save

    async def handle(self, delivery: Delivery) -> None:
        if self.fails:
            self.fails -= 1
            raise RuntimeError("The database is away.")
        self.saving += 1
        await asyncio.sleep(self.takes)
        self.deliveries.append(delivery)
        self.hellos_before.append(len(self.hellos))


@asynccontextmanager
async def line(slack: FakeSlack, **extra: Any) -> AsyncIterator[tuple[Heard, asyncio.Task[None], SlackLine]]:
    heard = Heard()
    made = SlackLine(
        ticket=extra.pop("ticket", lambda: _ticket(slack)),
        handle=heard.handle,
        opened=heard.hellos.append,
        connect=slack.connect,
        **{"hello_seconds": 0.05, "try_again": (0.001,), **extra},
    )
    running = asyncio.create_task(made.run())
    try:
        yield heard, running, made
    finally:
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await running


async def _ticket(slack: FakeSlack) -> str:
    return str(slack._open_line({})["url"])


async def test_saved_first_and_then_confirmed() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, _, _):
        await until(lambda: heard.hellos)
        heard.fails = 1
        slack.says("U0SARA", "Hi")
        envelope = slack.sent[0]
        await until(lambda: not heard.fails)
        assert slack.confirmed == set()  # not saved, not confirmed
        slack.again(envelope)
        await until(lambda: envelope["envelope_id"] in slack.confirmed)
        assert len(heard.deliveries) == 1


async def test_without_hello_it_starts_again() -> None:
    slack = FakeSlack()
    slack.greets = False
    async with line(slack) as (heard, _, _):
        await until(lambda: len(slack.lines) >= 2)
        assert heard.hellos == []
        assert slack.lines[0].closed
        slack.greets = True
        await until(lambda: heard.hellos)


async def test_a_restart_leaves_no_gap() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, _, _):
        await until(lambda: heard.hellos)
        old = slack.lines[0]
        slack.greets = False
        old.put({"type": "disconnect", "reason": "warning"})
        await until(lambda: len(slack.lines) == 2)
        assert not old.closed  # until the new one said hello, everything still comes through here
        slack.deliver("events_api", {"n": 1}, line=old)
        await until(lambda: heard.deliveries)
        slack.lines[1].put({"type": "hello", "num_connections": 2, "connection_info": {"app_id": "A1"}})
        await until(lambda: old.closed)
        slack.deliver("events_api", {"n": 2})
        await until(lambda: len(heard.deliveries) == 2)
        assert heard.hellos == [Hello("A0BOTDESK", 1), Hello("A1", 2, after_a_gap=False)]


async def test_silence_opens_a_new_line_before_the_old_one_closes(caplog: pytest.LogCaptureFixture) -> None:
    slack = FakeSlack()
    async with line(slack, silent_seconds=0.02) as (heard, _, _):
        await until(lambda: len(heard.hellos) >= 3)
        assert slack.lines[0].closed
    gc.collect()
    assert "never retrieved" not in caplog.text  # how the old one ended is nothing to tell anyone


async def test_a_gap_is_known_before_anything_comes_down_the_new_line(monkeypatch: pytest.MonkeyPatch) -> None:
    """Else a reply would go ahead of what was missed before it (`listener._waits_for_its_thread`)."""
    slack = FakeSlack()
    async with line(slack) as (heard, _, _):
        await until(lambda: heard.hellos)

        async def slowly() -> None:
            await asyncio.sleep(0.05)

        monkeypatch.setattr(slack.lines[0], "close", slowly)
        slack.lines[0].cut()
        await until(lambda: len(slack.lines) == 2)
        slack.says("U0SARA", "Still there?")
        await until(lambda: heard.deliveries)
        assert heard.hellos_before == [2]


async def test_ended_while_the_line_before_still_saves() -> None:
    """New keys, or Slack removed, during a renewal: else the line stays open with the old keys, and whoever ended it
    waits for ever."""
    slack = FakeSlack()
    async with line(slack) as (heard, running, made):
        await until(lambda: heard.hellos)
        heard.takes = 60
        slack.says("U0SARA", "Hi")
        await until(lambda: heard.saving)
        made.renew()
        await until(lambda: slack.lines[0].closed)  # and what it's saving is waited for
        await asyncio.sleep(0.01)
        running.cancel()
        _, going = await asyncio.wait({running}, timeout=2)
        assert not going
        assert running.cancelled()
        assert all(each.closed for each in slack.lines)
        assert [each for each in asyncio.all_tasks() if each.get_name() == "slack line"] == []


async def test_a_broken_line_is_replaced() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, _, _):
        await until(lambda: heard.hellos)
        slack.lines[0].cut()
        await until(lambda: len(heard.hellos) == 2)
        assert heard.hellos[1].after_a_gap
        slack.says("U0SARA", "Still there?")
        await until(lambda: heard.deliveries)


async def test_slack_out_of_reach_is_tried_again() -> None:
    slack = FakeSlack()
    tries = 0

    async def ticket() -> str:
        nonlocal tries
        tries += 1
        if tries < 4:
            raise NotSent("no connection")
        return await _ticket(slack)

    async with line(slack, ticket=ticket) as (heard, _, _):
        await until(lambda: heard.hellos)
        assert tries == 4


@pytest.mark.parametrize("why", [Gone("apps.connections.open: invalid_auth"), Refused("not_allowed_token_type")])
async def test_a_worthless_key_ends_it(why: Exception) -> None:
    async def ticket() -> str:
        raise why

    async with line(FakeSlack(), ticket=ticket) as (_, running, _):
        with pytest.raises(type(why)):
            await asyncio.wait_for(running, 5)


async def test_socket_mode_switched_off_ends_it() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, running, _):
        await until(lambda: heard.hellos)
        slack.lines[0].put({"type": "disconnect", "reason": "link_disabled"})
        with pytest.raises(Refused, match="link_disabled"):
            await asyncio.wait_for(running, 5)


async def test_stopping_closes_the_line_and_finishes_what_is_being_saved() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, running, _):
        await until(lambda: heard.hellos)
        running.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await running
        assert slack.lines[0].closed


async def test_nonsense_on_the_line_is_passed_over() -> None:
    slack = FakeSlack()
    async with line(slack) as (heard, _, _):
        await until(lambda: heard.hellos)
        slack.lines[0]._waiting.put_nowait("not json")
        slack.lines[0].put({"type": "events_api", "payload": {}})  # no envelope: nothing to confirm
        slack.lines[0].put({"type": "something_new"})
        slack.says("U0SARA", "Hi")
        await until(lambda: heard.deliveries)


async def test_no_error_says_the_lines_address(caplog: pytest.LogCaptureFixture) -> None:
    slack = FakeSlack()

    async def refuses(address: str) -> Line:
        raise LineBroke("No line to Slack (OSError).")

    caplog.set_level("DEBUG")
    heard = Heard()
    made = SlackLine(
        ticket=lambda: _ticket(slack), handle=heard.handle, opened=heard.hellos.append, connect=refuses, try_again=(0,)
    )
    running = asyncio.create_task(made.run())
    await until(lambda: len(slack._tickets) > 2)
    running.cancel()
    assert "ticket" not in caplog.text
