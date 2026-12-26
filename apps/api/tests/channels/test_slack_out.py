"""What bots say reaches Slack once, whole and in order, also when Slack, the line or BotDesk has trouble."""

import json
from datetime import timedelta

import pytest
from sqlalchemy import func, select, update

from src.channels import outbox
from src.core.database import utcnow
from src.models import ChannelApp, ChannelChat, ChannelDelivery, Run, ToolExecution
from tests.support.slack_fake import labels, shown
from tests.support.slack_office import SARA, Json, SlackOffice, slack_office

pytestmark = pytest.mark.usefixtures("no_waiting")


@pytest.fixture
def no_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    """Trouble is over at once, instead of after ten seconds or half a minute."""
    monkeypatch.setattr(outbox, "LOOK_AFTER", 0.01)
    monkeypatch.setattr(outbox, "AGAIN", (0.01,))
    monkeypatch.setattr("src.channels.slack.client._seconds", lambda _: 0.01)


async def a_chat(office: SlackOffice, text: str = "Hello") -> tuple[str, str]:
    """The chat's id in BotDesk, and its thread in Slack."""
    message = await office.says(text)
    return (await office.slack_threads())[0]["id"], message["ts"]


def answers(office: SlackOffice) -> list[str]:
    return [shown(each) for each in office.since()]


async def test_an_answer_stands_in_its_thread_under_the_bots_name() -> None:
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        await office.bot_says(chat, "Here you are.")
        (answer,) = office.since()
        assert answer["thread_ts"] == thread
        assert answer["username"] == "Ada (BotDesk)"
        assert shown(answer).startswith("Here you are.\nReply in this thread to go on.")
        assert "subtype" not in answer  # only in its thread
        (listed,) = await office.slack_threads()
        assert listed["unread"] == 0


async def test_the_hint_comes_once_in_the_first_chats() -> None:
    async with slack_office() as office:
        for number in range(4):
            chat, _ = await a_chat(office, f"Chat {number}")
            await office.bot_says(chat, "One")
            await office.bot_says(chat, "Two")
        assert [outbox.HINT in each for each in answers(office)] == [True, False] * 3 + [False, False]


async def test_no_message_of_ours_fetches_a_preview_or_carries_words_unseen() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "See https://example.com")
        await office.says("bots")
        posts = office.slack.called("chat.postMessage")
        assert len(posts) == 4
        for call in posts:
            assert (call.args["unfurl_links"], call.args["unfurl_media"]) == (False, False)
            assert call.args["metadata"]["event_type"] == "botdesk_message"
            assert set(call.args["metadata"]["event_payload"]) == {"mark"}


async def test_nobody_is_called_by_a_bots_words() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "<!channel> look, <@U0OMAR>")
        assert "<!channel>" not in answers(office)[0]
        assert "<@U0OMAR>" not in answers(office)[0]


async def test_a_long_answer_begins_there_and_is_whole_in_a_file() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        text = "\n\n".join(f"Paragraph {number}. " + "word " * 40 for number in range(80))
        await office.bot_says(chat, text)
        beginning, whole = answers(office)
        assert "It goes on in the file below." in beginning
        assert whole == "[answer.md]"
        (file,) = office.slack.files.values()
        assert file.data.decode() == text.strip()


async def test_files_a_bot_made_come_along() -> None:
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        invoice = await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")
        await office.bot_says(chat, "Your invoice", files=[invoice])
        _text, file = office.since()
        assert (shown(file), file["thread_ts"]) == ("[invoice.pdf]", thread)
        assert office.slack.files[file["files"][0]["id"]].data == b"%PDF-1.4 fake"


async def test_an_answer_that_comes_by_itself_shows_outside_its_thread_too() -> None:
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        await office.bot_says(chat, "Good morning. The report is ready.", by_itself=True)
        answer = office.slack.ours(SARA)[-1]
        assert (answer["thread_ts"], answer["subtype"]) == (thread, "thread_broadcast")


async def test_chats_that_began_in_botdesk_stay_there() -> None:
    async with slack_office() as office:
        opened = await office.client.post(f"{office.org}/threads/dm", json={"botId": office.bots["Ada"]["id"]})
        await office.bot_says(opened.json()["id"], "Only here")
        assert answers(office) == []


async def test_nothing_goes_to_somebody_who_disconnected() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.client.delete(f"{office.org}/slack/me")
        await office.bot_says(chat, "Too late")
        assert answers(office) == []


# Exactly once


@pytest.mark.parametrize("trouble", ["down", "lost", "lost before", "broken inside", "slow down"])
async def test_every_kind_of_trouble_ends_with_one_message(trouble: str) -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append(trouble)
        await office.bot_says(chat, "Once")
        await office.catch_up()
        assert len([each for each in answers(office) if each.startswith("Once")]) == 1


async def test_what_surely_did_not_arrive_is_not_looked_for() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("down")
        await office.bot_says(chat, "Once")
        assert office.slack.called("conversations.replies") == []


async def test_when_looking_fails_too_it_keeps_looking() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("lost")
        office.slack.trouble["conversations.replies"] += ["down", "lost"]
        await office.bot_says(chat, "Once")
        assert len(office.slack.called("conversations.replies")) == 3
        assert len(answers(office)) == 1


async def test_after_an_hour_without_a_look_it_is_sent_again(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "LOOK_FOR", timedelta(0))
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("lost before")
        office.slack.trouble["conversations.replies"].append("down")
        await office.bot_says(chat, "Once")
        assert len(answers(office)) == 1


async def test_a_server_that_died_between_sending_and_noting_it() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "Once")
        async with office.db() as db:  # as it was the moment before Slack's answer
            await db.execute(update(ChannelDelivery).values(state="sending", external_message_id=None))
            await db.execute(update(ChannelChat).values(sent_up_to=0))
            await db.commit()
        await office.catch_up()
        assert len(answers(office)) == 1
        async with office.db() as db:
            row = (await db.scalars(select(ChannelDelivery))).one()
        assert (row.state, row.external_message_id) == ("sent", office.slack.ours(SARA)[-1]["ts"])


@pytest.mark.parametrize("trouble", ["down", "lost", "lost before", "broken inside"])
async def test_a_file_is_shown_once(trouble: str) -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        invoice = await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")
        office.slack.trouble["files.completeUploadExternal"].append(trouble)
        await office.bot_says(chat, "", files=[invoice])
        await office.catch_up()
        assert answers(office) == ["[invoice.pdf]"]


async def test_a_file_slack_will_not_take_says_where_it_is() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        invoice = await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")
        office.slack.trouble["files.getUploadURLExternal"].append("file_uploads_disabled")
        await office.bot_says(chat, "", files=[invoice])
        assert answers(office) == ["“invoice.pdf” is in BotDesk. It couldn't be sent here."]
        assert labels(office.slack.ours(SARA)[-1]) == ["Open in BotDesk"]


async def test_a_file_that_never_arrived_and_is_refused_the_second_time_is_in_botdesk() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        invoice = await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")
        office.slack.trouble["files.completeUploadExternal"] += ["lost before", "file_not_found"]
        await office.bot_says(chat, "", files=[invoice])
        await office.catch_up()
        assert answers(office) == ["“invoice.pdf” is in BotDesk. It couldn't be sent here."]


async def test_a_file_that_shows_up_late_is_not_said_to_be_missing() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        invoice = await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")
        office.slack.trouble["files.completeUploadExternal"].append("lost")
        office.slack.trouble["conversations.replies"].append("thread_not_found")  # the first look finds nothing
        await office.bot_says(chat, "", files=[invoice])
        await office.catch_up()
        assert answers(office) == ["[invoice.pdf]"]


async def test_the_job_running_twice_sends_once() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "Once")
        async with office.db() as db:
            await db.execute(update(ChannelChat).values(sent_up_to=0))
            await db.commit()
        await office.catch_up()
        assert len(answers(office)) == 1


async def test_in_the_order_it_was_said() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"] += ["down", "slow down"]
        for text in ("One", "Two", "Three"):
            await office.bot_says(chat, text, catch_up=False)
        await office.catch_up()
        assert [each.partition("\n")[0] for each in answers(office)] == ["One", "Two", "Three"]


# Refused


TABLE = "| Who | How much |\n|---|---|\n| Omar | **900** |"


@pytest.mark.parametrize("why", ["invalid_blocks", "msg_blocks_too_long", "invalid_arguments"])
async def test_an_answer_slack_refuses_comes_once_more_as_plain_words(why: str) -> None:
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append(why)
        await office.bot_says(chat, f"# Open\n\n{TABLE}")
        await office.bot_says(chat, "Two")
        plain, two = office.since()
        assert (shown(plain), plain["blocks"]) == ("Open\n\nWho · How much\nOmar · 900", [])
        assert (plain["thread_ts"], plain["username"]) == (thread, "Ada (BotDesk)")
        assert shown(two).startswith("Two")
        await office.catch_up()
        assert len(office.since()) == 2


async def test_a_long_one_comes_in_pieces_each_once() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        text = "\n".join(f"Line {number} & {'word ' * 10}".strip() for number in range(150))
        office.slack.trouble["chat.postMessage"] += ["invalid_blocks", "", "lost", "lost before"]
        await office.bot_says(chat, text)
        await office.catch_up()
        assert len(answers(office)) >= 3
        assert "\n".join(answers(office)) == text


async def test_refused_again_it_says_where_the_answer_is() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"] += ["invalid_blocks", "invalid_arguments"]
        await office.bot_says(chat, "One")
        await office.bot_says(chat, "Two")
        assert answers(office)[0] == f"The answer is in BotDesk.\nOpen in BotDesk: {WEB}/chat/{chat}"
        assert office.since()[0]["blocks"] == []  # no button, which may be what Slack doesn't take
        assert answers(office)[1].startswith("Two")


WEB = "http://localhost:3000"


def leads_here(args: Json) -> str | None:
    """A Slack that takes no button to an address only this computer knows. Nobody has seen the real one do so."""
    return "invalid_blocks" if f'"url": "{WEB}' in json.dumps(args.get("blocks") or []) else None


async def test_an_approval_never_disappears_with_its_button() -> None:
    """The short card had the same button as the one that was refused, so both were, and nobody was asked."""
    async with slack_office() as office:
        office.slack.refuses = leads_here
        chat, thread = await a_chat(office)
        approval_id = await office.asks(chat)
        (asked,) = office.since()
        where = f"Open in BotDesk: {WEB}/approvals/{approval_id}"
        assert shown(asked) == f"Ada needs your yes. Please look at this one in BotDesk.\n{where}"
        assert (asked["blocks"], asked["thread_ts"]) == ([], thread)
        await office.catch_up()
        assert len(office.since()) == 1
        decided = await office.client.post(f"{office.org}/approvals/{approval_id}/decide", json={"decision": "deny"})
        assert decided.status_code == 200
        await office.catch_up()
        assert shown(office.since()[0]) == "You said no."


async def test_no_other_sentence_disappears_with_its_button_either() -> None:
    async with slack_office() as office:
        office.slack.refuses = leads_here
        chat, _ = await a_chat(office)
        where = f"Open in BotDesk: {WEB}/chat/{chat}"
        await office.tells(chat, "run_failed", {"code": None}, run_id=await office.run_of(chat))
        office.slack.trouble["files.getUploadURLExternal"].append("file_uploads_disabled")
        await office.bot_says(chat, "", files=[await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")])
        assert answers(office) == [
            f"Ada couldn't finish this.\n{where}",
            f"“invoice.pdf” is in BotDesk. It couldn't be sent here.\n{where}",
        ]
        await office.asks(chat)
        await office.says("approvals")
        assert (
            answers(office)[-1] == f"1 thing waits for your yes\nOpen in BotDesk: {WEB}/approvals\nAda: Send an email"
        )


async def test_what_is_said_instead_of_a_file_survives_trouble_too() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["files.getUploadURLExternal"] += ["file_uploads_disabled"] * 2
        office.slack.trouble["chat.postMessage"].append("down")
        await office.bot_says(chat, "", files=[await office.makes_file("invoice.pdf", b"%PDF-1.4 fake")])
        await office.catch_up()
        assert answers(office) == ["“invoice.pdf” is in BotDesk. It couldn't be sent here."]


@pytest.mark.parametrize(("rows", "columns"), [(120, 3), (4, 24)])
async def test_a_table_slack_does_not_show_is_whole_in_a_file(rows: int, columns: int) -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        line = "|" + " x |" * columns
        table = "\n".join([line, "|" + "---|" * columns, *([line] * rows)])
        await office.bot_says(chat, f"Here is the list.\n\n{table}\n\nAnything else?")
        said, file = answers(office)
        assert said.startswith("Here is the list.")
        assert f"A table with {rows} rows and {columns} columns is in the file below." in said
        assert "Anything else?" in said
        assert file == "[answer.md]"
        assert office.slack.files.popitem()[1].data.decode().count("\n| x |") == rows + 1


async def test_a_card_slack_refuses_says_where_to_decide() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("invalid_blocks")
        approval_id = await office.asks(chat)
        assert answers(office)[0].startswith("Ada needs your yes. Please look at this one in BotDesk.")
        assert (await office.approval(approval_id)).status == "pending"


async def test_a_removed_app_stops_and_settings_say_so() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("account_inactive")
        await office.bot_says(chat, "One")
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], "Install the app again" in app["problem"]) == ("broken", True)
        calls = len(office.slack.calls)
        await office.bot_says(chat, "Two")
        assert len(office.slack.calls) == calls
        # New keys, and everything that waited arrives.
        await office.set_up()
        await office.catch_up()
        assert [each.partition("\n")[0] for each in answers(office)] == ["One", "Two"]


# Caught up by the clock


async def test_a_lost_wake_up_is_caught_by_the_clock() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.catch_up()
        async with office.db() as db:
            assert await outbox.due(db, utcnow()) == []
        await office.bot_says(chat, "Hello?", catch_up=False)
        async with office.db() as db:
            assert len(await outbox.due(db, utcnow())) == 1
        await outbox.catch_up(office.runs, utcnow())
        await office.idle()
        assert len(answers(office)) == 1


async def test_after_trouble_the_clock_knows_when_to_go_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "AGAIN", (3600.0,))
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        office.slack.trouble["chat.postMessage"].append("down")
        await office.bot_says(chat, "Hello?")
        async with office.db() as db:
            now = utcnow()
            assert await outbox.due(db, now) == []
            next_time = await outbox.next_due(db, now)
            assert next_time is not None
            assert timedelta(minutes=59) < next_time - now <= timedelta(minutes=60)
            assert len(await outbox.due(db, now + timedelta(minutes=61))) == 1
            assert await outbox.next_due(db, next_time) is None


async def test_old_rows_go() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "Hello")
        async with office.db() as db:
            await db.execute(update(ChannelDelivery).values(created_at=utcnow() - timedelta(days=91)))
            await db.commit()
        await outbox.catch_up(office.runs, utcnow())
        async with office.db() as db:
            assert await db.scalar(select(func.count()).select_from(ChannelDelivery)) == 0


# While a bot works


async def test_somebody_is_working_and_can_be_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING_AFTER", 0.0)
    monkeypatch.setattr(outbox, "WORKING_CHANGES", 0.0)
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        run_id = await office.run_of(chat)
        await office.tells(chat, "run_started", {}, run_id=run_id)
        line = office.slack.ours(SARA)[-1]
        assert (shown(line), labels(line), line["thread_ts"]) == ("Ada is working", ["Stop"], thread)
        async with office.db() as db:
            run = await db.get(Run, run_id)
            assert run is not None
            db.add(
                ToolExecution(
                    org_id=run.org_id,
                    run_id=run_id,
                    tool_call_id="call-1",
                    tool_name="demo.send_email",
                    status="started",
                    args_hash="",
                )
            )
            await db.commit()
        await office.tells(chat, "tool_started", {"tool": "demo.send_email"}, run_id=run_id)
        assert shown(line) == "Ada is working: Send an email"
        await office.presses("Stop")
        async with office.db() as db:
            assert await db.scalar(select(Run.status).where(Run.id == run_id)) == "cancelled"
        await office.catch_up()
        assert answers(office) == []  # the line is gone


async def test_a_line_slack_does_not_delete_holds_up_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(outbox, "WORKING_AFTER", 0.0)
    monkeypatch.setattr(outbox, "WORKING_CHANGES", 0.0)
    async with slack_office() as office:
        chat, thread = await a_chat(office)
        await office.tells(chat, "run_started", {}, run_id=await office.run_of(chat))
        assert answers(office) == ["Ada is working"]
        office.slack.trouble["chat.delete"].append("cant_delete_message")
        await office.bot_says(chat, "Done")
        await office.says("One more", thread=thread)
        await office.tells(chat, "run_started", {}, run_id=await office.run_of(chat))
        said = [each.partition("\n")[0] for each in answers(office)]
        assert said == ["Ada is working", "Done", "Ada is working"]
        await office.bot_says(chat, "Done too")
        assert [each.partition("\n")[0] for each in answers(office)] == ["Ada is working", "Done", "Done too"]


async def test_a_quick_answer_needs_no_line() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        await office.bot_says(chat, "Quick")
        assert office.slack.called("chat.delete") == []
        assert len(answers(office)) == 1


@pytest.mark.parametrize(
    ("kind", "data", "says"),
    [
        ("run_failed", {"code": None, "error": "KeyError: 'secret detail'"}, "Ada couldn't finish this."),
        ("run_failed", {"code": "budget"}, "Ada stopped: its budget for this month is used up."),
        ("run_needs_attention", {}, "Ada isn't sure whether something was done."),
        ("run_finished", {"code": "limit"}, "Ada stopped at its limit"),
    ],
)
async def test_how_it_ended_in_one_sentence(kind: str, data: dict[str, str | None], says: str) -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        run_id = await office.run_of(chat)
        await office.run_becomes(run_id, "failed")
        await office.tells(chat, kind, data, run_id=run_id)
        (ending,) = office.since()
        assert shown(ending).startswith(says)
        assert "secret detail" not in shown(ending)
        assert labels(ending) == ["Open in BotDesk"]


async def test_keys_that_cannot_be_read_stop_it() -> None:
    async with slack_office() as office:
        chat, _ = await a_chat(office)
        async with office.db() as db:
            await db.execute(update(ChannelApp).values(sealed_keys="nonsense"))
            await db.commit()
        await office.bot_says(chat, "Hello")
        app = (await office.client.get(f"{office.org}/slack")).json()["app"]
        assert (app["state"], "Paste them again" in app["problem"]) == ("broken", True)
