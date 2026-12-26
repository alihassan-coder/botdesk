"""The way in for a server that sleeps: Slack's calls lie in a queue, and what comes out of it goes through the same
door. The queue here is a pretend one, and the web app's half has its own tests (`slack-mailbox.test.ts`)."""

import hashlib
import hmac
import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any
from urllib.parse import urlencode

import pytest
from sqlalchemy import select, update

from src.channels.mailbox import Mailbox
from src.channels.slack.client import SlackKeys
from src.channels.slack.mailbox import Letter, address, opened, whose
from src.core.secrets import DEVELOPMENT_SECRET
from src.models import ChannelApp
from tests.support.slack_fake import APP_KEY, BOT_KEY, shown
from tests.support.slack_office import SARA, Json, SlackOffice, slack_office

SIGNING = "test-slack-signing-not-real-1234"


def letter(call: Json, to: str, *, ago: float = 0, signing: str = SIGNING) -> Letter:
    """What Slack sends for the same thing that would come down a line, as the web app's route keeps it."""
    said = json.dumps(call["payload"], ensure_ascii=False)
    body = (urlencode({"payload": said}) if call["type"] == "interactive" else said).encode()
    signed_at = str(int(time.time() - ago))
    right = hmac.new(signing.encode(), b"v0:" + signed_at.encode() + b":" + body, hashlib.sha256).hexdigest()
    return Letter(to, body, f"v0={right}", signed_at, time.time() - ago)


class Queue:
    """Keeps a letter until it was taken, as Vercel's does."""

    def __init__(self, taken_by: Callable[[Letter], Awaitable[bool]]) -> None:
        self.waiting: list[Letter] = []
        self._taken_by = taken_by

    async def brings(self) -> list[bool]:
        found, self.waiting = self.waiting, []
        answers = []
        for each in found:
            try:
                answers.append(await self._taken_by(each))
            except Exception:
                self.waiting.append(each)
        return answers


@asynccontextmanager
async def sleeping_office() -> AsyncIterator[tuple[SlackOffice, Queue, str]]:
    async with slack_office() as office:
        keys = SlackKeys(bot=BOT_KEY, app=APP_KEY, signing=SIGNING)
        async with office.db() as db:
            await db.execute(update(ChannelApp).values(sealed_keys=office.runs.channels.seal(keys)))
            await db.commit()
        to = address(DEVELOPMENT_SECRET, uuid.UUID(office.org_id))
        yield office, Queue(Mailbox(office.runs, office.door).receive), to


def writes(office: SlackOffice, text: str) -> Json:
    office.slack.says(SARA, text)
    return dict(office.slack.sent[-1])


async def test_a_message_and_a_press_come_through_the_same_door() -> None:
    async with sleeping_office() as (office, queue, to):
        queue.waiting.append(letter(writes(office, "Write to Omar, bitte schön & danke"), to))
        assert await queue.brings() == [True]
        (thread,) = await office.slack_threads()
        assert thread["title"] == "Write to Omar, bitte schön & danke"

        approval_id = await office.asks(thread["id"])
        card = office.since()[-1]
        queue.waiting.append(letter(office.slack.presses(SARA, card, "Deny"), to))
        assert await queue.brings() == [True]
        await office.catch_up()
        assert (await office.approval(approval_id)).status == "denied"
        assert "You said no." in shown(card)  # the press shows, though nobody answered Slack's call with it
        async with office.db() as db:
            assert await db.scalar(select(ChannelApp.last_heard_at)) is not None


async def test_the_same_letter_twice_is_one_message() -> None:
    async with sleeping_office() as (office, queue, to):
        once = letter(writes(office, "Hello"), to)
        queue.waiting += [once, once]
        assert await queue.brings() == [True, True]
        (thread,) = await office.slack_threads()
        assert len([each for each in await office.messages(thread["id"]) if each["author"]["type"] == "user"]) == 1


async def test_one_that_lay_in_the_queue_all_night_still_counts() -> None:
    async with sleeping_office() as (office, queue, to):
        queue.waiting.append(letter(writes(office, "Good evening"), to, ago=9 * 3600))
        assert await queue.brings() == [True]
        assert [each["title"] for each in await office.slack_threads()] == ["Good evening"]


@pytest.mark.parametrize(
    "wrong",
    [
        {"body": b'{"type":"event_callback","event":{}}'},
        {"signature": "v0=0000"},
        {"signature": "é"},
        {"signed_at": "yesterday"},
        {"arrived_at": time.time() + 3600},  # signed long before it arrived: somebody kept it and sent it again
        {"address": f"{uuid.uuid4().hex}.{'0' * 32}"},
        {"address": "nothing"},
    ],
)
async def test_a_letter_that_is_not_slacks_does_nothing(wrong: dict[str, Any]) -> None:
    async with sleeping_office() as (office, queue, to):
        queue.waiting.append(replace(letter(writes(office, "Hello"), to), **wrong))
        assert await queue.brings() == [False]
        assert queue.waiting == []  # and it isn't brought again
        assert await office.slack_threads() == []


async def test_without_a_signing_key_nothing_gets_in() -> None:
    async with sleeping_office() as (office, queue, to):
        await office.set_up()  # the two keys of a server that's always on
        queue.waiting.append(letter(writes(office, "Hello"), to, signing=""))
        assert await queue.brings() == [False]
        assert await office.slack_threads() == []


async def test_what_could_not_be_saved_is_brought_again(monkeypatch: pytest.MonkeyPatch) -> None:
    async with sleeping_office() as (office, queue, to):
        queue.waiting.append(letter(writes(office, "Hello"), to))

        async def away(_: Any) -> None:
            raise RuntimeError("The database is away.")

        with monkeypatch.context() as broken:
            broken.setattr(office.door, "receive", away)
            assert await queue.brings() == []
        assert len(queue.waiting) == 1
        assert await queue.brings() == [True]
        assert len(await office.slack_threads()) == 1


def test_the_address_is_the_one_the_web_app_makes() -> None:
    """The same example stands in `apps/web/src/lib/slack-mailbox.test.ts`."""
    org_id, secret = uuid.UUID("0f8fad5b-d9cb-469f-a165-70867728950e"), "test-server-secret-not-real-1234"
    made = "0f8fad5bd9cb469fa16570867728950e.a6afca9b362b5af7c9d94be00e3b3be7"
    assert address(secret, org_id) == made
    assert whose(["a newer one", secret], made) == org_id  # SECRET_KEY was changed since
    assert whose(["a newer one"], made) is None


@pytest.mark.parametrize("body", [b"", b"[]", b"payload=", b"payload=%7B", b"\xff", b'{"type":"url_verification"}'])
def test_what_is_in_no_shape_is_nothing(body: bytes) -> None:
    assert opened(Letter("", body, "", "", 0), uuid.uuid4()) is None
