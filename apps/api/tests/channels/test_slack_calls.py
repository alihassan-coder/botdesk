"""Slack's calls: what went wrong decides what the outbox does next, and the keys go nowhere else."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from src.channels.base import (
    Address,
    Card,
    ChannelError,
    Document,
    Gone,
    MaybeSent,
    NotSent,
    Refused,
    Text,
    TheirFile,
    Wait,
)
from src.channels.slack.client import SlackApi, SlackChannel, SlackKeys
from tests.support.slack_fake import APP_KEY, BOT_KEY, FILES, FakeFile, FakeSlack

HERE = Address("D0SARA")
LONG_AGO = datetime.now(UTC) - timedelta(days=1)


@pytest.fixture
def slack() -> FakeSlack:
    return FakeSlack()


@pytest.fixture
async def channel(slack: FakeSlack) -> AsyncIterator[SlackChannel]:
    api = SlackApi(transport=slack.transport)
    yield SlackChannel(api, SlackKeys(BOT_KEY, APP_KEY), app_id=uuid.uuid4(), team_id=slack.team_id)
    await api.close()


async def test_a_message_goes_out_without_previews_and_with_our_mark(slack: FakeSlack, channel: SlackChannel) -> None:
    first = await channel.send(HERE, Text("Hello", by="Ada"), "mark-1")
    await channel.send(Address("D0SARA", first), Text("Later", by="Ada", everywhere=True), "mark-2")
    sent = [call.args for call in slack.called("chat.postMessage")]
    assert all(each["unfurl_links"] is False and each["unfurl_media"] is False for each in sent)
    assert all(each["metadata"]["event_type"] == "botdesk_message" for each in sent)  # never "approval"
    assert ("reply_broadcast" in sent[0], sent[1]["reply_broadcast"], sent[1]["thread_ts"]) == (False, True, first)
    assert await channel.find(HERE, "mark-1", LONG_AGO) == first
    assert await channel.find(Address("D0SARA", first), "mark-2", LONG_AGO) is not None
    assert await channel.find(HERE, "mark-3", LONG_AGO) is None


@pytest.mark.parametrize(
    ("trouble", "error"),
    [
        ("down", NotSent),
        ("lost", MaybeSent),
        ("lost before", MaybeSent),
        ("broken inside", MaybeSent),
        ("slow down", Wait),
        ("ratelimited", Wait),
        ("token_revoked", Gone),
        ("account_inactive", Gone),
        ("msg_blocks_too_long", Refused),
    ],
)
async def test_every_way_to_fail_is_one_of_five(
    slack: FakeSlack, channel: SlackChannel, trouble: str, error: type[ChannelError]
) -> None:
    slack.trouble["chat.postMessage"].append(trouble)
    with pytest.raises(error) as raised:
        await channel.send(HERE, Text("a secret plan", by="Ada"), "m")
    assert type(raised.value) is error
    assert BOT_KEY not in repr(raised.value)
    assert "secret plan" not in repr(raised.value)
    if isinstance(raised.value, Wait):
        assert raised.value.seconds >= 3


async def test_a_server_error_or_nonsense_leaves_it_open(channel: SlackChannel) -> None:
    for answer in (httpx.Response(503), httpx.Response(200, text="<html>"), httpx.Response(200, json=[1])):
        api = SlackApi(transport=httpx.MockTransport(lambda _, answer=answer: answer))
        with pytest.raises(MaybeSent):
            await api.call("chat.postMessage", BOT_KEY)
        await api.close()


async def test_editing_and_taking_away(slack: FakeSlack, channel: SlackChannel) -> None:
    ts = await channel.send(HERE, Card("Working"), "m")
    await channel.edit(HERE, ts, Card("Still working"))
    assert slack.conversations["D0SARA"][0]["blocks"][0]["text"]["text"] == "Still working"
    await channel.take_away(HERE, ts)
    await channel.take_away(HERE, ts)  # gone already: fine
    assert slack.conversations["D0SARA"] == []


async def test_a_file_is_shown_once(slack: FakeSlack, channel: SlackChannel) -> None:
    invoice = Document("invoice.pdf", b"%PDF", by="Max")
    upload = await channel.hand_over(invoice)
    assert slack.conversations["D0SARA"] == []  # nobody sees it yet
    await channel.finish(HERE, upload, invoice)
    assert slack.files[upload.file_id].data == b"%PDF"
    assert await channel.find(HERE, upload.file_id, LONG_AGO) is not None
    with pytest.raises(Refused):
        await channel.finish(HERE, upload, invoice)
    assert len(slack.conversations["D0SARA"]) == 1


def theirs(url: str, size: int = 3, kind: str = "text/csv") -> TheirFile:
    return TheirFile("F1", "list.csv", size, kind, url)


async def test_a_file_they_sent(slack: FakeSlack, channel: SlackChannel) -> None:
    slack.files["F1"] = FakeFile("F1", "list.csv", b"a,b", "text/csv")
    address = f"{FILES}/files-pri/F1/list.csv"
    assert await channel.fetch(theirs(address), 10) == b"a,b"
    with pytest.raises(Refused, match="too_big"):
        await channel.fetch(theirs(address), 2)
    slack.bot_key = "another"  # no permission: Slack answers with a page to sign in
    with pytest.raises(Refused, match="not_given"):
        await channel.fetch(theirs(address), 10)


@pytest.mark.parametrize(
    "url",
    [
        "http://files.slack.com/files-pri/F1/x",
        "https://files.slack.com.evil.test/x",
        "https://evil.test/files.slack.com/x",
        "https://files.slack.com@evil.test/x",
        "https://user:pw@files.slack.com/x",
        "https://files.slack.com:8443/x",
        "https://slack.com/x",
        "//files.slack.com/x",
        "",
    ],
)
async def test_the_key_goes_to_slacks_own_file_address_only(slack: FakeSlack, channel: SlackChannel, url: str) -> None:
    with pytest.raises(Refused, match="kept_elsewhere"):
        await channel.fetch(theirs(url), 10)
    assert slack.asked_elsewhere == []


async def test_a_redirect_does_not_carry_the_key_away() -> None:
    asked: list[str] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return httpx.Response(302, headers={"location": "https://evil.test/take"})

    api = SlackApi(transport=httpx.MockTransport(answer))
    channel = SlackChannel(api, SlackKeys(BOT_KEY), app_id=uuid.uuid4(), team_id="T1")
    with pytest.raises(Refused):
        await channel.fetch(theirs(f"{FILES}/x"), 10)
    assert asked == [f"{FILES}/x"]
    await api.close()


async def test_reading_back_what_was_missed(slack: FakeSlack, channel: SlackChannel) -> None:
    old = slack.says("U0SARA", "An old question", ago=3600)
    since = datetime.now(UTC) - timedelta(minutes=30)
    slack.says("U0SARA", "In the old thread", thread=old["ts"], ago=60)
    slack.says("U0SARA", "A new one", ago=30)
    at_the_top = await channel.missed(HERE, since)
    in_the_thread = await channel.missed(Address("D0SARA", old["ts"]), since)
    assert [each.body["event"]["text"] for each in at_the_top] == ["A new one"]
    assert [each.body["event"]["text"] for each in in_the_thread] == ["In the old thread"]
    for each in (*at_the_top, *in_the_thread):
        assert each.kind == "events_api"
        assert each.body["event"]["channel_type"] == "im"


async def test_reading_back_more_than_a_page_or_two(slack: FakeSlack, channel: SlackChannel) -> None:
    for number in range(1_300):
        slack.says("U0SARA", str(number), deliver=False)
    found = await channel.missed(HERE, LONG_AGO)
    assert [each.body["event"]["text"] for each in found] == [str(number) for number in range(1_300)]


async def test_a_conversation_that_is_not_there_has_nothing_to_read(slack: FakeSlack, channel: SlackChannel) -> None:
    slack.trouble["conversations.history"].append("channel_not_found")
    assert await channel.missed(HERE, LONG_AGO) == []


async def test_reading_one_message_again(slack: FakeSlack, channel: SlackChannel) -> None:
    first = slack.says("U0SARA", "Hello")
    reply = slack.says("U0SARA", "And this", thread=first["ts"])
    assert (await channel.read_again(HERE, first["ts"])) is not None
    found = await channel.read_again(Address("D0SARA", first["ts"]), reply["ts"])
    assert found is not None
    assert found.body["event"]["text"] == "And this"
    assert await channel.read_again(HERE, "1.000001") is None


async def test_who_the_keys_belong_to(slack: FakeSlack) -> None:
    api = SlackApi(transport=slack.transport)
    who = await api.whoami(BOT_KEY)
    assert (who.team_id, who.team, who.bot_user_id) == (slack.team_id, "Acme", slack.bot_user)
    assert who.permissions == frozenset(slack.permissions)
    assert (await api.open_line(APP_KEY)).startswith("wss://")
    with pytest.raises(Gone):
        await api.open_line("test-wrong")
    await api.close()


def test_the_keys_are_never_shown_by_accident() -> None:
    keys = SlackKeys(BOT_KEY, APP_KEY, "test-signing")
    assert BOT_KEY not in repr(keys)
    assert APP_KEY not in repr(keys)
    assert SlackKeys.from_json(keys.to_json()) == keys
