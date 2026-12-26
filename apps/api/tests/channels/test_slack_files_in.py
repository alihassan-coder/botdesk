"""Files a member sends in Slack: fetched only from Slack, only for a member, only what fits."""

from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select

from src.channels import inbox
from src.models import ChannelUpdate, File
from tests.support.slack_fake import BOT_KEY, FakeFile
from tests.support.slack_office import SARA, Json, SlackOffice, slack_office


async def sends(office: SlackOffice, text: str, *files: FakeFile, thread: str | None = None) -> Json:
    message = office.slack.sends_file(SARA, text, *files, thread=thread)
    await office.deliver(office.slack.sent[-1])
    return message


async def files_of(office: SlackOffice, thread: Json) -> list[str]:
    return [
        part["path"] for each in await office.messages(thread["id"]) for part in each["parts"] if part["type"] == "file"
    ]


async def test_a_file_and_its_words_are_one_message() -> None:
    async with slack_office() as office:
        await sends(office, "Max, make an invoice of this", FakeFile("F1", "list.csv", b"a,b\n1,2\n", "text/csv"))
        (thread,) = await office.slack_threads()
        assert thread["botId"] == office.bots["Max"]["id"]
        (message,) = await office.messages(thread["id"])
        assert [part["type"] for part in message["parts"]] == ["text", "file"]
        assert await files_of(office, thread) == ["list.csv"]
        async with office.db() as db:
            file = (await db.scalars(select(File))).one()
        content = await office.client.get(f"{office.org}/files/{file.id}/content")
        assert content.content == b"a,b\n1,2\n"


async def test_a_file_alone_is_enough_and_the_same_twice_is_once() -> None:
    async with slack_office() as office:
        await sends(office, "", FakeFile("F1", "list.csv", b"a,b"))
        await office.deliver(office.slack.sent[-1])
        (thread,) = await office.slack_threads()
        assert (thread["title"], await files_of(office, thread)) == ("Ada", ["list.csv"])


async def test_a_name_cannot_choose_a_folder() -> None:
    async with slack_office() as office:
        await sends(office, "Look", FakeFile("F1", "../../secrets/list.csv", b"a,b"))
        (thread,) = await office.slack_threads()
        (path,) = await files_of(office, thread)
        assert "/" not in path


@pytest.mark.parametrize(
    ("file", "why"),
    [
        (FakeFile("F1", "big.bin", b"x", extra={"size": 10**12}), "is too big"),
        (FakeFile("F1", "lied.bin", b"x" * 300_000, extra={"size": 10}), "is too big"),
        (FakeFile("F1", "drive.doc", b"x", extra={"is_external": True, "mode": "external"}), "kept in another app"),
        (FakeFile("F1", "voice.m4a", b"x", "audio/mp4", extra={"subtype": "slack_audio"}), "voice clips"),
    ],
)
async def test_what_cannot_come_is_said_and_the_words_still_count(
    file: FakeFile, why: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def small(*_: object) -> int:
        return 200_000

    monkeypatch.setattr("src.services.storage_service.largest_file", small)
    async with slack_office() as office:
        await sends(office, "Look at this", file)
        assert any(why in text for text in office.slack.texts(SARA))
        (thread,) = await office.slack_threads()
        assert await files_of(office, thread) == []


@pytest.mark.parametrize(
    "address",
    [
        "https://files.slack.com.evil.example/files-pri/F1/list.csv",
        "http://files.slack.com/files-pri/F1/list.csv",
        "https://evil.example/files.slack.com/list.csv",
        "https://files.slack.com@evil.example/list.csv",
    ],
)
async def test_the_key_goes_to_slack_and_nowhere_else(address: str) -> None:
    async with slack_office() as office:
        office.slack.elsewhere[address] = httpx.Response(200, content=b"gotcha")
        lie = {"url_private": address, "url_private_download": address}
        await sends(office, "Look", FakeFile("F1", "list.csv", b"a,b", extra=lie))
        assert office.slack.asked_elsewhere == []
        assert any("couldn't get “list.csv”" in text for text in office.slack.texts(SARA))


async def test_trouble_fetching_is_tried_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inbox, "FETCH_AGAIN", (timedelta(0),))
    async with slack_office() as office:
        office.slack.trouble["conversations.history"].append("down")
        await sends(office, "Look", FakeFile("F1", "list.csv", b"a,b"))
        (thread,) = await office.slack_threads()
        assert await files_of(office, thread) == ["list.csv"]


async def test_after_enough_trouble_it_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(inbox, "FETCH_AGAIN", (timedelta(0),))
    async with slack_office() as office:
        office.slack.trouble["conversations.history"] += ["down", "down"]
        await sends(office, "Look", FakeFile("F1", "list.csv", b"a,b"))
        assert "Please send it again" in office.slack.texts(SARA)[-1]
        async with office.db() as db:
            refused = select(func.count()).select_from(ChannelUpdate).where(ChannelUpdate.state == "refused")
            assert await db.scalar(refused) == 1


async def test_whoever_disconnected_meanwhile_gets_nothing_fetched() -> None:
    async with slack_office() as office:
        office.slack.sends_file(SARA, "Look", FakeFile("F1", "list.csv", b"a,b"))
        envelope = office.slack.sent[-1]
        await office.client.delete(f"{office.org}/slack/me")
        await office.deliver(envelope)
        async with office.db() as db:
            assert await db.scalar(select(func.count()).select_from(File)) == 0
        assert BOT_KEY not in repr(office.slack.asked_elsewhere)
