"""A routine set up in a chat from Slack: what comes of it arrives in Slack, in a thread of its own."""

import logging
import uuid

import pytest
from botdesk_plugin_sdk import ToolContext

from src.api.platform_tools import PlatformTools
from src.channels import outbox
from src.services.credential_vault import CredentialVault
from tests.support.slack_fake import shown
from tests.support.slack_office import SARA, Json, SlackOffice, slack_office


async def made_by(office: SlackOffice, thread_id: str, *, bot: str = "max") -> Json:
    """What a bot does when it's asked in this chat for a routine of another bot."""
    tools = PlatformTools(
        office.runs.sessionmaker, lambda: office.runs, CredentialVault.from_settings(office.runs.settings)
    )
    context = ToolContext(
        org_id=uuid.UUID(office.org.rsplit("/", 1)[-1]),
        bot_id=uuid.UUID(office.bots["Ada"]["id"]),
        run_id=await office.run_of(thread_id),
        tool_call_id="one",
        idempotency_key="one",
        logger=logging.getLogger(__name__),
    )
    made = await tools.create_routine(
        context, handle=bot, name="Morning news", instructions="Sum it up.", cron="0 9 * * *", timezone="UTC"
    )
    assert made["created"]["name"] == "Morning news"
    (routine,) = (await office.client.get(f"{office.org}/routines")).json()
    return dict(routine)


async def runs_now(office: SlackOffice, routine: Json) -> str:
    started = await office.client.post(f"{office.org}/routines/{routine['id']}/run-now")
    assert started.status_code == 202, started.text
    return str(started.json()["threadId"])


async def test_its_answers_begin_a_thread_there_where_the_work_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING_AFTER", 0.0)
    async with slack_office() as office:
        await office.says("Max should send me the news every morning")
        (asked,) = await office.slack_threads()
        routine = await made_by(office, asked["id"])
        await office.catch_up()
        before = len(office.since())

        chat = await runs_now(office, routine)
        assert chat != asked["id"]
        assert {each["title"] for each in await office.slack_threads()} >= {"Morning news"}
        await office.catch_up()
        assert len(office.since()) == before  # "Max is working" would be where the thread begins, and then go
        await office.bot_says(chat, "Three things today.", bot="Max")
        first = office.since()[-1]
        assert shown(first).startswith("Three things today.")
        assert (first.get("thread_ts"), first["username"]) == (None, "Max (BotDesk)")

        await office.says("Tell me more about the second", thread=first["ts"])
        assert [each["author"]["type"] for each in await office.messages(chat)][-1] == "user"
        await office.bot_says(chat, "Here it is.", bot="Max")
        assert office.since()[-1]["thread_ts"] == first["ts"]


async def test_one_set_up_in_botdesk_stays_there() -> None:
    async with slack_office() as office:
        opened = await office.client.post(f"{office.org}/threads/dm", json={"botId": office.bots["Ada"]["id"]})
        body = {"botId": office.bots["Max"]["id"], "name": "News", "instructions": "Sum it up."}
        made = await office.client.post(f"{office.org}/routines", json={**body, "cron": "0 9 * * *", "timezone": "UTC"})
        assert made.status_code == 201, made.text
        chat = await runs_now(office, made.json())
        await office.bot_says(chat, "Three things today.", bot="Max")
        assert opened.status_code in (200, 201)
        assert await office.slack_threads() == []
        assert not any("Three things" in text for text in office.slack.texts(SARA))


async def test_given_to_another_bot_it_writes_in_that_ones_chat() -> None:
    async with slack_office() as office:
        await office.says("Max should send me the news every morning")
        (asked,) = await office.slack_threads()
        routine = await made_by(office, asked["id"])
        change = {"botId": office.bots["Ada"]["id"]}
        assert (await office.client.patch(f"{office.org}/routines/{routine['id']}", json=change)).status_code == 200
        chat = await runs_now(office, routine)
        assert chat not in [each["id"] for each in await office.slack_threads()]
