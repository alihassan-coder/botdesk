"""On the database of a real server: two deliveries at the same moment, and a bot that really answers."""

import asyncio

from sqlalchemy import func, select

from src.channels.base import Envelope
from src.channels.inbox import Inbox
from src.models import ChannelChat, ChannelDelivery, ChannelUpdate, Message
from tests.conftest import Postgres, sign_up
from tests.support.slack_fake import FakeSlack, shown, until
from tests.support.slack_office import SARA, SlackOffice


async def an_office(pg: Postgres) -> SlackOffice:
    slack = FakeSlack()
    pg.runs.channels.slack.transport = slack.transport
    pg.runs.channels.connect = slack.connect
    pg.runs.channels.pace = 0
    me = await sign_up(pg.client, "Sara Khan", "sara@acme.dev")
    office = SlackOffice(pg.client._transport.app, pg.client, slack, me, None, live=True)  # type: ignore[attr-defined, arg-type]
    await office.hire("Ada")
    await office.set_up()
    await office.connect()
    return office


async def test_the_same_message_at_the_same_moment(pg: Postgres) -> None:
    office = await an_office(pg)
    old = office.slack.now(3600)
    message = office.slack.says(SARA, "Hello", thread=old, deliver=False)
    other = office.slack.says(SARA, "And this", thread=old, deliver=False)
    app_id, chat = await office.app_id(), office.slack.dm(SARA)

    def as_event(what: dict[str, object]) -> Envelope:
        return Envelope(app_id, "events_api", {"event": {**what, "channel": chat, "channel_type": "im"}})

    doors = [Inbox(pg.runs) for _ in range(6)]
    await asyncio.gather(
        *(door.receive(as_event(message if n % 2 else other)) for n, door in enumerate(doors)),
    )
    async with office.db() as db:
        assert await db.scalar(select(func.count()).select_from(ChannelChat)) == 1
        assert await db.scalar(select(func.count(Message.id)).where(Message.author_type == "user")) == 2
        assert await db.scalar(select(func.count()).select_from(ChannelUpdate)) == 2


async def test_a_question_and_its_answer(pg: Postgres) -> None:
    office = await an_office(pg)
    message = await office.says("What's the capital of Portugal?")
    await until(lambda: [each for each in office.since() if each.get("username") == "Ada (BotDesk)"])
    await office.idle()
    (answer,) = [each for each in office.since() if each.get("username") == "Ada (BotDesk)"]
    assert answer["thread_ts"] == message["ts"]
    (thread,) = await office.slack_threads()
    said = await office.messages(thread["id"])
    assert said[-1]["author"]["type"] == "bot"
    assert shown(answer).startswith(said[-1]["parts"][0]["text"][:40])
    async with office.db() as db:
        states = list(await db.scalars(select(ChannelDelivery.state).where(ChannelDelivery.subject == "message")))
    assert states == ["sent"]
