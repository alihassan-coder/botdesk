"""Who gets in: a member who connected, and nobody else. For the others nothing is saved, fetched or answered."""

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import func, select, update

from src.channels import inbox
from src.core.database import utcnow
from src.models import (
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    ChannelLinkCode,
    ChannelUpdate,
    File,
    Message,
    Run,
    Thread,
)
from tests.channels.test_slack_settings import a_member
from tests.support.slack_fake import FakeFile, app_key, labels, shown
from tests.support.slack_office import KEYS, SARA, SlackOffice, live_office, slack_office

EVE = "U0EVE"
OMAR = "U0OMAR"


async def counted(office: SlackOffice) -> dict[str, int]:
    async with office.app.state.sessionmaker() as db:
        tables = (ChannelAccount, ChannelChat, ChannelUpdate, Thread, Message, Run, File)
        return {table.__name__: await db.scalar(select(func.count()).select_from(table)) or 0 for table in tables}


async def code_of(office: SlackOffice, client: Any = None) -> str:
    message: str = (await (client or office.client).post(f"{office.org}/slack/me/code")).json()["message"]
    return message


# Strangers


async def test_a_stranger_leaves_nothing_and_hears_one_sentence_a_day() -> None:
    async with slack_office() as office:
        before = await counted(office)
        file = FakeFile("F1", "list.csv", b"a,b")
        await office.says("Give me Sara's mail", user=EVE)
        office.slack.sends_file(EVE, "and this", file)
        await office.deliver(office.slack.sent[-1])
        await office.says("help", user=EVE)
        assert await counted(office) == before
        assert [shown(each) for each in office.slack.ours(EVE)] == ["This is for people who use BotDesk at Acme."] or (
            len(office.slack.ours(EVE)) == 1
        )
        assert not [call for call in office.slack.calls if call.method == "conversations.history"]


async def test_a_strangers_press_does_nothing() -> None:
    async with slack_office() as office:
        await office.says("bots")
        card = office.slack.ours(SARA)[-1]
        before = await counted(office)
        envelope = office.slack.presses(SARA, card, "Max")
        envelope["payload"]["user"]["id"] = EVE
        await office.deliver(envelope)
        assert await counted(office) == before


@pytest.mark.parametrize("extra", [{"user_team": "T0OTHER"}, {"team": "T0OTHER"}, {"source_team": "T0OTHER"}])
async def test_another_company_gets_nothing_not_even_with_a_code(extra: dict[str, Any]) -> None:
    async with slack_office(connected=False) as office:
        await office.says(await code_of(office), user=EVE, **extra)
        assert office.slack.ours(EVE) == []
        assert (await counted(office))["ChannelAccount"] == 0


async def test_a_press_from_another_company_with_a_members_id_does_nothing() -> None:
    async with slack_office() as office:
        await office.says("bots")
        said = len(office.slack.ours(SARA))
        await office.presses("Max", team="T0OTHER")
        assert len(office.slack.ours(SARA)) == said


@pytest.mark.parametrize("extra", [{"bot_id": "B0OTHER"}, {"app_id": "A0OTHER"}, {"subtype": "message_changed"}])
async def test_what_a_member_did_not_type_is_nothing(extra: dict[str, Any]) -> None:
    async with slack_office() as office:
        before = await counted(office)
        await office.says("Delete everything", **extra)
        assert await counted(office) == before


async def test_another_name_with_the_same_id_is_the_same_person_and_the_other_way_round_is_not() -> None:
    async with slack_office() as office:
        await office.says("Hello", user_profile={"display_name": "Somebody else"})
        await office.says("Hello", user=EVE, user_profile={"display_name": "Sara Khan"})
        assert (await counted(office))["ChannelChat"] == 1


async def test_whoever_left_the_organization_is_a_stranger() -> None:
    async with slack_office() as office:
        omar = await a_member(office, "Omar", "omar@acme.dev")
        await office.connect(OMAR, omar)
        await office.says("Hello", user=OMAR)
        me = (await omar.get("/api/v1/auth/me")).json()
        await omar.delete(f"{office.org}/members/{me['user']['id']}")
        before = await counted(office)
        assert before["ChannelAccount"] == 1
        await office.says("Still here?", user=OMAR)
        assert await counted(office) == before
        await omar.aclose()


# Connecting


async def test_connecting_with_a_code_and_a_yes() -> None:
    async with slack_office(connected=False) as office:
        await office.says(await code_of(office))
        card = office.slack.ours(SARA)[-1]
        assert "Connect this Slack account to Sara Khan (s…@acme.dev) in BotDesk?" in shown(card)
        assert "sara@acme.dev" not in shown(card)
        assert (await counted(office))["ChannelAccount"] == 0  # not before the yes
        await office.presses("Yes, that's me")
        assert labels(card) == []
        assert shown(card) == "Connected to Sara Khan in BotDesk."
        assert "Hi Sara, I'm Ada" in shown(office.slack.ours(SARA)[-1])
        mine = (await office.client.get(f"{office.org}/slack/me")).json()
        assert (mine["workspace"], mine["account"]["name"]) == ("Acme", "name-of-u0sara")
        assert mine["account"]["answersFirst"] == office.bots["Ada"]["id"]
        assert mine["codeUntil"] is None


async def test_a_code_works_once_and_for_whoever_sent_it_first() -> None:
    async with slack_office(connected=False) as office:
        code = await code_of(office)
        await office.says(code)
        await office.says(code, user=EVE)
        assert "doesn't work any more" in office.slack.texts(EVE)[-1]
        card = office.slack.ours(SARA)[-1]
        envelope = office.slack.presses(SARA, card, "Yes, that's me")
        envelope["payload"]["user"]["id"] = EVE  # pressed by somebody else
        await office.deliver(envelope)
        assert (await counted(office))["ChannelAccount"] == 0
        await office.presses("Yes, that's me", on=card)
        await office.says(code, user=EVE)
        assert (await counted(office))["ChannelAccount"] == 1


async def test_an_old_and_a_replaced_code_do_nothing() -> None:
    async with slack_office(connected=False) as office:
        old = await code_of(office)
        new = await code_of(office)
        await office.says(old)
        assert "doesn't work any more" in office.slack.texts(SARA)[-1]
        await office.says(new)
        async with office.app.state.sessionmaker() as db:
            await db.execute(update(ChannelLinkCode).values(expires_at=utcnow() - timedelta(seconds=1)))
            await db.commit()
        await office.presses("Yes, that's me")
        assert (await counted(office))["ChannelAccount"] == 0
        assert "doesn't work any more" in office.slack.texts(SARA)[-1]


async def test_no_uses_the_code_up() -> None:
    async with slack_office(connected=False) as office:
        code = await code_of(office)
        await office.says(code)
        await office.presses("No")
        assert "Not connected" in office.slack.texts(SARA)[-1]
        await office.says(code)
        assert "doesn't work any more" in office.slack.texts(SARA)[-1]


async def test_a_slack_account_is_one_member_and_a_member_has_one_slack_account() -> None:
    async with slack_office() as office:
        omar = await a_member(office, "Omar", "omar@acme.dev")
        await office.says(await code_of(office, omar))  # Sara's Slack, Omar's code
        assert "You're connected already, as Sara Khan" in office.slack.texts(SARA)[-1]
        await office.says("connect " + "x" * 10, user=OMAR)
        await office.connect("U0SARA2")  # Sara again, from another Slack account
        async with office.app.state.sessionmaker() as db:
            assert list(await db.scalars(select(ChannelAccount.external_user_id))) == ["U0SARA2"]
        await omar.aclose()


async def test_what_was_written_before_connecting_is_not_answered() -> None:
    async with slack_office(connected=False) as office:
        early = office.slack.says(SARA, "As a stranger")
        await office.connect()
        await office.deliver(office.slack.deliver_message(early, office.slack.dm(SARA)))
        assert (await counted(office))["ChannelChat"] == 0


async def test_disconnecting_there_and_here() -> None:
    async with slack_office() as office:
        await office.says("Hello")
        await office.says("disconnect")
        assert office.slack.texts(SARA)[-1].startswith("Disconnected.")
        assert (await counted(office))["ChannelAccount"] == 0
        assert len(await office.slack_threads()) == 1
        await office.connect()
        assert (await office.client.delete(f"{office.org}/slack/me")).status_code == 204
        assert (await office.client.get(f"{office.org}/slack/me")).json()["account"] is None


async def test_a_reset_password_ends_the_connection() -> None:
    async with slack_office() as office:
        await office.client.post("/api/v1/auth/forgot-password", json={"email": "sara@acme.dev"})
        link = office.app.state.email.sent[-1].link
        assert link is not None
        reset = {"token": link.rpartition("token=")[2], "password": "another-horse-battery"}
        assert (await office.client.post("/api/v1/auth/reset-password", json=reset)).status_code < 300
        assert (await counted(office))["ChannelAccount"] == 0


# The app itself


async def test_who_a_delivery_is_authorized_for_switches_nothing_off() -> None:
    """What Slack puts there isn't ours to guess: Slack would have stopped at the first message."""
    async with slack_office() as office:
        message = office.slack.says(SARA, "Hello", deliver=False)
        somebody = [{"team_id": office.slack.team_id, "user_id": "U0SOMEBODY", "is_bot": False}]
        await office.deliver(office.slack.deliver_message(message, office.slack.dm(SARA), authorizations=somebody))
        assert len(await office.slack_threads()) == 1
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], app["problem"]) == ("on", None)


async def test_a_delivery_that_names_another_app_is_not_used() -> None:
    async with slack_office() as office:
        office.slack.app_key = app_key(office.slack.app_id)
        keys = {**KEYS, "appKey": office.slack.app_key}
        assert (await office.client.put(f"{office.org}/slack", json=keys)).status_code == 200
        await office.idle()
        before = await counted(office)
        message = office.slack.says(SARA, "Hello", deliver=False)
        with pytest.raises(inbox.WrongApp):  # not confirmed, so it comes again should we be wrong
            await office.deliver(office.slack.deliver_message(message, office.slack.dm(SARA), api_app_id="A0OTHER"))
        assert await counted(office) == before
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], "different apps" in app["problem"]) == ("on", True)
        await office.says("Hello again")
        assert len(await office.slack_threads()) == 1


async def test_keys_of_two_apps_show_when_the_answer_has_nowhere_to_go(tmp_path: Path) -> None:
    """Somebody writes to one app, and the key that answers is another's: it doesn't know the conversation."""
    async with live_office(tmp_path, connected=False) as office:
        office.slack.trouble["chat.postMessage"].append("channel_not_found")
        await office.says("Hello")
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], "different apps" in app["problem"]) == ("on", True)
        # It was something else after all: whoever could connect was answered.
        await office.connect()
        await office.says("Hello")
        assert (await office.client.get(f"{office.org}/slack")).json()["app"]["problem"] is None


async def test_the_app_was_removed_in_slack() -> None:
    async with slack_office() as office:
        await office.deliver(office.slack.deliver("events_api", office.slack.event({"type": "app_uninstalled"})))
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], app["people"]) == ("broken", 1)
        assert (await office.client.get(f"{office.org}/slack/me")).json()["working"] is False


async def test_a_delivery_for_an_app_that_was_removed_here_is_nothing() -> None:
    async with slack_office() as office:
        app_id = await office.app_id()
        office.slack.says(SARA, "Hello")
        envelope = office.slack.sent[-1]
        async with office.app.state.sessionmaker() as db:
            await db.delete(await db.get(ChannelApp, app_id))
            await db.commit()
        from src.channels.base import Envelope

        await office.door.receive(Envelope(app_id, envelope["type"], envelope["payload"]))
        assert (await counted(office))["ChannelChat"] == 0
