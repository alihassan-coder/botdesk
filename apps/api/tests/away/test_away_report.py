"""The away report over HTTP: what a member's bots did, read from the records of their runs, and only
what that member may see."""

import uuid
from datetime import timedelta

from src.core.database import utcnow
from src.models import Connection, File, Routine, RoutineRun, Task, ThreadParticipant
from tests.away.conftest import HOUR, Team
from tests.conftest import sql_statements

SENT = ("gmail.send", "external-send", "succeeded")
READ_PAGE = ("browser.open", "read", "succeeded")
QUIET = {"done": 0, "answered": 0, "needsYou": 0, "failed": 0}


async def test_a_finished_run_is_done_by_what_its_tools_really_did(team: Team) -> None:
    failed_send = ("gmail.send", "external-send", "failed")
    run = await team.run("Send the invoices\nto everyone", tools=[SENT, SENT, SENT, failed_send, READ_PAGE])

    report = await team.report()

    assert report["counts"] == QUIET | {"done": 1}
    (item,) = report["done"]
    assert (item["id"], item["outcome"], item["source"]) == (str(run), "done", "you")
    assert item["title"] == "Send the invoices to everyone"
    assert [(a["text"], a["looked"]) for a in item["actions"]] == [("Sent 3 emails", False), ("Read a web page", True)]
    assert (item["botId"], item["threadId"]) == (str(team.bot), str(team.alis_chat))


async def test_a_run_with_nothing_but_a_reply_only_answered(team: Team) -> None:
    await team.run("How do I send it?")

    report = await team.report()

    assert report["counts"] == QUIET | {"answered": 1}
    (item,) = report["done"]
    assert (item["outcome"], item["actions"], item["problems"]) == ("answered", [], [])


async def test_a_run_that_could_not_do_it_did_not_work_whatever_it_replied(team: Team) -> None:
    """A model that says "I sent it" isn't believed."""
    await team.run(
        "Send it", tools=[("gmail.send", "external-send", "failed"), ("demo.send_email", "external-send", "denied")]
    )

    report = await team.report()

    assert report["counts"] == QUIET | {"failed": 1}
    (item,) = report["failed"]
    assert (item["outcome"], item["actions"]) == ("failed", [])
    assert item["problems"] == ["1 email wasn't sent", "Not allowed to use “Send an email” in Demo"]


async def test_an_answer_already_read_in_the_chat_is_not_news_but_work_done_is(team: Team) -> None:
    await team.run("What's 2 + 2?")
    await team.run("Send the invoice", tools=[SENT])
    await team.read_chat(team.ali, team.alis_chat, utcnow())

    report = await team.report()

    assert [item["title"] for item in report["done"]] == ["Send the invoice"]


async def test_another_members_direct_chat_never_shows(team: Team) -> None:
    """Not its runs, approvals, half-done calls or routines, and not to the organization's owner."""
    await team.run("My salary letter", by=team.sara, tools=[SENT])
    await team.run("My sick note", by=team.sara, status="failed", error="The model is down.")
    waiting = await team.run("Write to HR", by=team.sara, status="waiting_approval")
    await team.approval(waiting, team.saras_chat)
    await team.run("Pay rent", by=team.sara, status="needs_attention")
    await _routine(team, by=team.sara, skipped=1, due=timedelta(minutes=1))

    alis = await team.report()
    assert (alis["counts"], alis["done"], alis["failed"], alis["approvals"]) == (QUIET, [], [], [])
    assert (alis["checks"], alis["nextUp"]) == ([], [])

    await team.sign_in("sara@acme.dev")
    saras = await team.report()
    assert saras["counts"] == {"done": 1, "answered": 0, "needsYou": 2, "failed": 2}


async def test_a_chat_the_member_left_takes_its_runs_along(team: Team) -> None:
    await team.run("Plan the offsite", tools=[SENT], by=team.ali, chat=team.saras_chat)  # Ali isn't in this chat
    assert (await team.report())["counts"] == QUIET

    await team.add(ThreadParticipant(thread_id=team.saras_chat, participant_type="user", participant_id=team.ali))
    assert (await team.report())["counts"] == QUIET | {"done": 1}


async def test_people_outside_the_organization_get_nothing(team: Team) -> None:
    team.client.cookies.clear()
    assert (await team.client.get(team.url)).status_code == 401
    me = await team.client.post(
        "/api/v1/auth/sign-up", json={"name": "Omar", "email": "omar@acme.dev", "password": "correct-horse-battery"}
    )
    assert me.status_code == 201
    for response in (
        await team.client.get(team.url),
        await team.client.post(f"{team.url}/seen", json={"until": utcnow().isoformat()}),
        await team.client.put(f"{team.url}/email", json={"minute": 300}),
    ):
        assert response.status_code == 404


async def test_a_failed_run_says_why_in_one_line_and_a_stopped_one_is_left_out(team: Team) -> None:
    await team.run("Post the update", status="failed", error="The provider is down.\nTry again later.")
    await team.run("Never mind", status="cancelled")

    report = await team.report()

    assert report["counts"] == QUIET | {"failed": 1}
    (item,) = report["failed"]
    assert (item["title"], item["reason"]) == ("Post the update", "The provider is down. Try again later.")
    assert item["threadId"] == str(team.alis_chat)


async def test_a_failure_the_member_saw_and_asked_again_about_is_left_out(team: Team) -> None:
    await team.run("Post the update", status="failed", error="Down.", ago=2 * HOUR)
    await team.run("Post it now", tools=[SENT], ago=HOUR)

    report = await team.report()

    assert (report["failed"], [item["title"] for item in report["done"]]) == ([], ["Post it now"])


async def test_a_teammates_part_is_counted_in_the_job_it_belongs_to(team: Team) -> None:
    created = await team.client.post(f"/api/v1/orgs/{team.org_id}/bots", json={"name": "Writer"})
    writer = uuid.UUID(created.json()["id"])
    parent = await team.run("Prepare the launch", ago=HOUR, tools=[("team.handoff", "write-internal", "succeeded")])
    child = await team.run(
        None, ago=HOUR + timedelta(minutes=5), bot_id=writer, parent_run_id=parent, hop=1, tools=[SENT]
    )
    await team.add(_task(team, parent=parent, child=child, to=writer))

    report = await team.report()

    (item,) = report["done"]
    assert (item["id"], item["outcome"], item["helperBotIds"]) == (str(parent), "done", [str(writer)])
    assert [action["text"] for action in item["actions"]] == ["Sent an email"]
    assert [(task["botName"], task["task"], task["status"]) for task in item["tasks"]] == [
        ("Writer", "Write the post", "done")
    ]


async def test_a_teammates_part_that_failed_is_said_even_when_the_job_ended_well(team: Team) -> None:
    parent = await team.run("Prepare the launch", tools=[SENT])
    await team.run(None, parent_run_id=parent, hop=1, status="failed", error="Out of budget.")

    report = await team.report()

    assert report["counts"] == QUIET | {"done": 1, "failed": 1}
    assert report["failed"][0]["reason"] == "Out of budget."


async def test_saved_files_are_linked_to_the_run_that_saved_them(team: Team) -> None:
    run = await team.run("Write the report", tools=[("files.save", "write-internal", "succeeded")])
    file = File(
        id=uuid.uuid4(),
        org_id=team.org_id,
        bot_id=team.bot,
        path="reports/march.pdf",
        storage_key="botdesk/scout/reports/march.pdf",
        storage="local",
        content_type="application/pdf",
        size_bytes=12,
        sha256="0" * 64,
        run_id=run,
    )
    await team.add(file)

    (item,) = (await team.report())["done"]

    assert item["files"] == [{"id": str(file.id), "botId": str(team.bot), "path": "reports/march.pdf"}]
    assert (item["actions"][0]["text"], item["actions"][0]["savedFiles"]) == ("Saved march.pdf", True)


async def test_a_routines_run_goes_by_the_routines_name_and_a_triggers_by_what_happened(team: Team) -> None:
    routine = [{"type": "text", "text": "Routine: Digest"}, {"type": "routine-run", "name": "Morning digest"}]
    event = [{"type": "text", "text": "New email from \u202eSara"}, {"type": "trigger-event", "title": "New email"}]
    await team.run(None, parts=routine, author="system", tools=[SENT], ago=HOUR)
    await team.run(None, parts=event, author="system", tools=[SENT], ago=2 * HOUR)

    first, second = (await team.report())["done"]

    assert (first["title"], first["source"], first["repeat"]) == ("Morning digest", "routine", None)
    assert (second["source"], second["repeat"]) == ("trigger", None)
    assert "[U+202E]" in second["title"]  # text from outside can't turn the line around


async def test_skipped_routines_are_one_line_each_with_how_often(team: Team) -> None:
    await _routine(team, by=team.ali, skipped=3)

    report = await team.report()

    assert report["counts"] == QUIET | {"failed": 1}
    (item,) = report["failed"]
    assert (item["outcome"], item["title"], item["times"]) == ("skipped", "Digest", 3)
    assert item["reason"] == "The bot reached its budget."


async def test_what_waits_for_the_member_and_only_what_they_can_decide(team: Team) -> None:
    run = await team.run("Write to Sara", status="waiting_approval")
    mine = await team.approval(run, team.alis_chat)
    saras_account = Connection(
        id=uuid.uuid4(),
        org_id=team.org_id,
        connector_id="demo",
        owner_kind="member",
        owner_user_id=team.sara,
        auth_type="api_key",
        account_label="sara@acme.dev",
        account_ref="sara@acme.dev",
        created_by=team.sara,
    )
    await team.add(saras_account)
    await team.approval(run, team.alis_chat, connection_id=saras_account.id)
    asked_by_sara = await team.run("Make a bot", status="waiting_approval", by=team.sara, chat=team.alis_chat)
    await team.approval(asked_by_sara, team.alis_chat, "platform.create_bot")

    report = await team.report()

    assert [approval["id"] for approval in report["approvals"]] == [str(mine)]
    assert report["approvals"][0]["title"] == "Send an email"
    assert report["counts"] == QUIET | {"needsYou": 1}


async def test_a_run_that_may_have_half_run_a_tool_asks_the_member(team: Team) -> None:
    run = await team.run("Pay the invoice", status="needs_attention", error="The worker stopped while it was sending.")

    report = await team.report()

    assert [(check["runId"], check["reason"]) for check in report["checks"]] == [
        (str(run), "The worker stopped while it was sending.")
    ]
    assert report["counts"] == QUIET | {"needsYou": 1}


async def test_the_next_routines_are_the_members_own_for_today(team: Team) -> None:
    soon = timedelta(seconds=1)  # still today, except in the last second of it
    await _routine(team, by=team.ali, name="Digest", due=soon)
    await _routine(team, by=team.ali, name="Next week", due=timedelta(days=6))
    await _routine(team, by=team.ali, name="Off", due=soon, enabled=False)
    await _routine(team, by=team.sara, name="Sara's", due=soon)

    report = await team.report()

    assert [(next_["name"], next_["botId"]) for next_ in report["nextUp"]] in ([("Digest", str(team.bot))], [])


async def test_only_a_job_worth_repeating_can_become_a_routine(team: Team) -> None:
    await team.run("Check the\nstatus page and email me", tools=[SENT], ago=HOUR)
    await team.run("Thanks!", ago=2 * HOUR)
    await team.run("/research tomatoes", tools=[SENT], ago=3 * HOUR)

    offers = {item["title"]: item["repeat"] for item in (await team.report())["done"]}

    assert offers["Check the status page and email me"] == {
        "botId": str(team.bot),
        "name": "Check the status page and email me",
        "instructions": "Check the\nstatus page and email me",
    }
    assert offers["Thanks!"] is None
    assert offers["/research tomatoes"] is None


async def test_long_lists_are_cut_but_counted_in_full_with_a_fixed_number_of_queries(team: Team) -> None:
    for at in range(3):
        await team.run(f"Job {at}", tools=[SENT], ago=HOUR + timedelta(minutes=at))
    async with sql_statements(team.app) as few:
        await team.report()
    for at in range(3, 40):
        await team.run(f"Job {at}", tools=[SENT], ago=HOUR + timedelta(minutes=at))
    async with sql_statements(team.app) as many:
        report = await team.report()

    assert (report["counts"]["done"], len(report["done"]), report["more"]) == (40, 30, False)
    assert report["done"][0]["title"] == "Job 0"  # newest first
    assert len(many) == len(few)


# Since when


async def test_the_first_visit_covers_the_last_day(team: Team) -> None:
    await team.run("Yesterday's", tools=[SENT], ago=timedelta(hours=30))
    await team.run("Tonight's", tools=[SENT], ago=timedelta(hours=8))

    report = await team.report()

    assert (report["firstVisit"], [item["title"] for item in report["done"]]) == (True, ["Tonight's"])


async def test_a_reload_keeps_the_report_until_the_visit_is_over(team: Team) -> None:
    await team.run("Tonight's", tools=[SENT])
    first = await team.report()
    assert (await team.report())["since"][:16] == first["since"][:16]  # reading alone moves nothing

    await team.seen(first)
    again = await team.report()
    assert (again["counts"]["done"], again["firstVisit"]) == (1, False)
    await team.seen(again)  # seen again in the same visit

    await team.member(team.ali, last_seen_at=utcnow() - timedelta(minutes=61))
    later = await team.report()
    assert later["counts"]["done"] == 1  # it ended an hour ago: just after the last look
    await team.member(team.ali, last_seen_at=utcnow() - timedelta(minutes=59), previously_seen_at=None)
    assert (await team.report())["counts"] == QUIET


async def test_what_finished_after_the_report_was_made_is_in_the_next_one(team: Team) -> None:
    report = await team.report()
    await team.run("Just now", tools=[SENT], ago=timedelta())
    await team.seen(report, done=True)

    assert [item["title"] for item in (await team.report())["done"]] == ["Just now"]


async def test_got_it_puts_the_report_away_at_once_but_not_what_still_waits(team: Team) -> None:
    await team.run("Tonight's", tools=[SENT])
    waiting = await team.run("Write to Sara", status="waiting_approval")
    await team.approval(waiting, team.alis_chat)

    await team.seen(await team.report(), done=True)

    assert (await team.report())["counts"] == QUIET | {"needsYou": 1}


async def test_seen_never_reaches_into_the_future_or_moves_back(team: Team) -> None:
    tomorrow = {"until": (utcnow() + timedelta(days=1)).isoformat()}
    await team.seen(tomorrow, done=True)
    await team.run("Just now", tools=[SENT], ago=timedelta())
    assert (await team.report())["counts"]["done"] == 1

    await team.seen(await team.report(), done=True)
    await team.seen({"until": (utcnow() - timedelta(days=3)).isoformat()}, done=True)
    assert (await team.report())["counts"] == QUIET


def _task(team: Team, *, parent: uuid.UUID, child: uuid.UUID, to: uuid.UUID) -> Task:
    return Task(
        id=uuid.uuid4(),
        org_id=team.org_id,
        thread_id=team.alis_chat,
        parent_run_id=parent,
        child_run_id=child,
        tool_call_id="call-1",
        from_bot_id=team.bot,
        to_bot_id=to,
        to_bot_name="Writer",
        to_bot_handle="writer",
        task="Write the post",
        status="done",
        deadline_at=utcnow(),
    )


async def _routine(
    team: Team,
    *,
    by: uuid.UUID,
    name: str = "Digest",
    skipped: int = 0,
    due: timedelta | None = None,
    enabled: bool = True,
) -> None:
    now = utcnow()
    routine = Routine(
        id=uuid.uuid4(),
        org_id=team.org_id,
        bot_id=team.bot,
        created_by=by,
        name=name,
        instructions="Sum up the day.",
        cron="0 9 * * *",
        timezone="UTC",
        enabled=enabled,
        next_run_at=now + due if due else None,
    )
    slots = [
        RoutineRun(
            routine_id=routine.id,
            started_at=now - HOUR * (at + 1),
            status="skipped",
            reason="The bot reached its budget." if at == 0 else "Its last run was still going.",
        )
        for at in range(skipped)
    ]
    await team.add(routine, *slots)
