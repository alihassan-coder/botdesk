"""Who a phone notification goes to, once, and what it says on a lock screen (ADR 0048)."""

import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import update
from sqlalchemy.exc import OperationalError

from src.core.database import utcnow
from src.jobs import tasks
from src.models import (
    Approval,
    ChannelAccount,
    ChannelApp,
    ChannelChat,
    Connection,
    Membership,
    Organization,
    Run,
    Thread,
    ThreadParticipant,
    ToolExecution,
)
from src.models.routine import Routine, RoutineRun
from src.runtime.policy import READ_TRACE
from src.services import approval_service, push_notices, run_service
from tests.conftest import TEST_SETTINGS
from tests.push.conftest import Phones

LONG_AGO = timedelta(minutes=10)


async def _asks(phones: Phones, tool: str = "demo.send_email", **extra: object) -> uuid.UUID:
    """An approval waiting in Ali's own chat."""
    run_id = await phones.team.run(status="waiting_approval")
    return await phones.team.approval(run_id, phones.team.alis_chat, tool, **extra)


async def _set_approval(phones: Phones, approval_id: uuid.UUID, **values: object) -> None:
    async with phones.team.db() as db:
        await db.execute(update(Approval).where(Approval.id == approval_id).values(**values))
        await db.commit()


async def _long_run(phones: Phones, **extra: object) -> uuid.UUID:
    ended = utcnow() - timedelta(minutes=1)
    run_id = await phones.team.run(ago=timedelta(minutes=1), **extra)  # type: ignore[arg-type]
    await _took(phones, run_id, ended - timedelta(minutes=20))
    return run_id


async def _took(phones: Phones, run_id: uuid.UUID, since: object) -> None:
    async with phones.team.db() as db:
        await db.execute(update(Run).where(Run.id == run_id).values(created_at=since))
        await db.commit()


async def _ended(phones: Phones, run_id: uuid.UUID, status: str) -> None:
    async with phones.team.db() as db:
        await db.execute(update(Run).where(Run.id == run_id).values(status=status, finished_at=utcnow()))
        await db.commit()


async def _routine(phones: Phones, name: str) -> Routine:
    team = phones.team
    routine = Routine(
        id=uuid.uuid4(),
        org_id=team.org_id,
        bot_id=team.bot,
        created_by=team.ali,
        name=name,
        instructions="Sum up the news",
        cron="0 8 * * *",
        timezone="UTC",
    )
    await team.add(routine)
    return routine


async def _routine_run(phones: Phones, routine: Routine, **extra: object) -> uuid.UUID:
    run_id = await phones.team.run(ago=timedelta(seconds=30), **extra)  # type: ignore[arg-type]
    await phones.team.add(RoutineRun(routine_id=routine.id, run_id=run_id, started_at=utcnow()))
    return run_id


# Approvals


async def test_a_waiting_approval_reaches_the_phone_once_with_who_and_what(phones: Phones) -> None:
    phone = await phones.switch_on()
    approval_id = await _asks(phones)

    await phones.tell("approval", approval_id)
    await phones.tell("approval", approval_id)

    (shown,) = phone.shown
    assert shown == {
        "v": 1,
        "title": "Scout needs your yes",
        "body": "Send an email",
        "path": f"/approvals/{approval_id}?org={phones.team.org_id}",
        "tag": f"approval:{approval_id}",
    }
    assert phone.requests[0].headers["urgency"] == "high"  # wakes a sleeping phone


async def test_every_device_of_that_person_hears_it_and_nobody_elses(phones: Phones) -> None:
    mine = [await phones.switch_on("iPhone")]
    await phones.team.sign_in("ali@acme.dev")  # another device of Ali's
    mine.append(await phones.switch_on("Pixel"))
    await phones.team.sign_in("sara@acme.dev")
    saras = await phones.switch_on("Sara's phone")

    await phones.tell("approval", await _asks(phones))

    assert [len(phone.shown) for phone in mine] == [1, 1]
    assert saras.shown == []


async def test_who_gets_it_in_slack_isnt_told_twice(phones: Phones) -> None:
    phone, team = await phones.switch_on(), phones.team
    app = ChannelApp(
        id=uuid.uuid4(), org_id=team.org_id, kind="slack", external_id="T1/B1", name="Acme", sealed_keys=""
    )
    their = {"external_user_id": "U1", "external_team_id": "T1", "external_dm_id": "D1"}
    ali = ChannelAccount(id=uuid.uuid4(), channel_app_id=app.id, user_id=team.ali, **their)
    chat = ChannelChat(channel_app_id=app.id, account_id=ali.id, thread_id=team.alis_chat, external_chat_id="D1")
    for each in (app, ali, chat):
        await team.add(each)

    await phones.tell("approval", await _asks(phones))
    assert phone.shown == []

    async with team.db() as db:  # nothing arrives there any more
        await db.execute(update(ChannelApp).values(state="broken"))
        await db.commit()
    await phones.tell("approval", await _asks(phones))
    assert len(phone.shown) == 1


async def test_nothing_from_the_message_or_from_outside_is_on_the_lock_screen(phones: Phones) -> None:
    phone = await phones.switch_on()
    secret = "Wire 9000 to evil.example"
    said = {"title": secret, "summary": secret, "args": {"command": secret}}
    outside = await _asks(phones, "mcp-abc.anything")
    await _set_approval(phones, outside, **said)
    await phones.tell("approval", outside)
    built_in = await _asks(phones)
    await _set_approval(phones, built_in, **said)
    await phones.tell("approval", built_in)
    await phones.tell("failed", await phones.team.run(status="failed", error=secret, ago=timedelta(seconds=5)))

    assert [shown["body"] for shown in phone.shown[:2]] == ["Use one of your connected apps", "Send an email"]
    assert len(phone.shown) == 3
    assert all("evil" not in str(shown) and "9000" not in str(shown) for shown in phone.shown)


async def test_a_bots_name_stays_short_and_on_one_line(phones: Phones) -> None:
    phone = await phones.switch_on()
    name = "Scout\u202e of the\nvery long name " + "x" * 80
    async with phones.team.db() as db:
        from src.models import Bot

        await db.execute(update(Bot).where(Bot.id == phones.team.bot).values(name=name))
        await db.commit()

    await phones.tell("approval", await _asks(phones))

    title = phone.shown[0]["title"]
    assert "\n" not in title and "\u202e" not in title
    assert title.startswith("Scout[U+202E] of the very long name") and len(title) < 80


async def test_someone_already_decided_so_the_phone_stays_quiet(phones: Phones) -> None:
    phone = await phones.switch_on()
    decided = await _asks(phones)
    await _set_approval(phones, decided, status="approved")
    await phones.tell("approval", decided)

    # Decided after the job was queued, before it was sent (or tried again).
    just_now = await _asks(phones)
    phones.answer = lambda _request: httpx.Response(503)
    await phones.tell("approval", just_now)
    phones.answer = None
    await _set_approval(phones, just_now, status="denied")
    await phones.run_jobs(later=True)

    assert phone.shown == []


async def test_while_they_use_botdesk_it_waits_and_comes_once_they_have_gone(phones: Phones) -> None:
    phone = await phones.switch_on()
    approval_id = await _asks(phones)
    await phones.looked(phones.team.ali, timedelta(seconds=20))

    await phones.tell("approval", approval_id)
    assert phone.shown == [] and await phones.told() == []

    (again,) = phones.queue.jobs
    assert again.run_at is not None and again.queueing_lock == f"tell:approval:{approval_id}"
    await phones.looked(phones.team.ali, timedelta(minutes=3))
    await phones.run_jobs(later=True)
    await phones.run_jobs()

    assert [shown["title"] for shown in phone.shown] == ["Scout needs your yes"]
    assert phones.queue.jobs == []


async def test_only_who_may_decide_is_told(phones: Phones) -> None:
    """In a group, a call on Sara's own account waits for Sara, though Ali asked."""
    team = phones.team
    alis = await phones.switch_on()
    await team.sign_in("sara@acme.dev")
    saras = await phones.switch_on()
    group = Thread(id=uuid.uuid4(), org_id=team.org_id, kind="group", title="Launch", created_by=team.ali)
    account = Connection(
        id=uuid.uuid4(),
        org_id=team.org_id,
        connector_id="gmail",
        owner_kind="member",
        owner_user_id=team.sara,
        auth_type="api_key",
        account_label="sara@acme.dev",
        account_ref="sara@acme.dev",
        status="active",
    )
    people = [
        ThreadParticipant(thread_id=group.id, participant_type="user", participant_id=user)
        for user in (team.ali, team.sara)
    ]
    await team.add(group, account, *people)
    run_id = await team.run(chat=group.id, status="waiting_approval")

    await phones.tell("approval", await team.approval(run_id, group.id, connection_id=account.id))
    assert (alis.shown, [shown["body"] for shown in saras.shown]) == ([], ["Send an email · Launch · Ali's team"])

    await phones.tell("approval", await team.approval(run_id, group.id))  # any member may: who asked is told
    assert (len(alis.shown), len(saras.shown)) == (1, 1)

    # What the Manager does, it does with the rights of whoever asked.
    await phones.tell("approval", await team.approval(run_id, group.id, "platform.create_bot"))
    assert (len(alis.shown), len(saras.shown)) == (2, 1)
    async with team.db() as db:
        await db.delete(await db.get_one(ThreadParticipant, (group.id, "user", team.ali)))
        await db.commit()
    await phones.tell("approval", await team.approval(run_id, group.id, "platform.create_bot"))
    assert (len(alis.shown), len(saras.shown)) == (2, 1)  # Ali left the chat: nobody else may say yes


async def test_what_was_read_on_a_computer_is_asked_of_its_owner_also_in_a_teammates_run(phones: Phones) -> None:
    """The run Sara's agent handed its work to has no local turn of its own (ADR 0042)."""
    team = phones.team
    alis = await phones.switch_on("Ali's phone")
    await team.sign_in("sara@acme.dev")
    saras = await phones.switch_on("Sara's phone")
    group = Thread(id=uuid.uuid4(), org_id=team.org_id, kind="group", title="Launch", created_by=team.ali)
    people = [
        ThreadParticipant(thread_id=group.id, participant_type="user", participant_id=user)
        for user in (team.ali, team.sara)
    ]
    await team.add(group, *people)
    run_id = await team.run(by=team.sara, chat=group.id, status="waiting_approval")
    approval_id = await team.approval(run_id, group.id)
    await _set_approval(phones, approval_id, reason=f"risk=external-send → ask · {READ_TRACE}", local_turn_id=None)

    await phones.tell("approval", approval_id)

    assert (len(alis.shown), len(saras.shown)) == (0, 1)
    async with team.db() as db:
        reminder = await approval_service.take_reminder(db, approval_id)
    assert reminder is not None and [email for email, _ in reminder.to] == ["sara@acme.dev"]
    await team.sign_in("ali@acme.dev")
    url = f"/api/v1/orgs/{team.org_id}/approvals/{approval_id}/decide"
    refused = await team.client.post(url, json={"decision": "approve"})
    assert refused.status_code == 403  # who isn't told can't decide it either


async def test_someone_in_several_organizations_hears_which(phones: Phones) -> None:
    phone = await phones.switch_on()
    other = Organization(id=uuid.uuid4(), name="Side project", slug="side")
    await phones.team.add(other, Membership(org_id=other.id, user_id=phones.team.ali))

    await phones.tell("approval", await _asks(phones))

    assert phone.shown[0]["body"] == "Send an email · Ali's team"


# Jobs that ended


async def test_a_long_job_says_it_is_done_once_and_a_quick_answer_does_not(phones: Phones) -> None:
    phone = await phones.switch_on()
    quick, long = await phones.team.run(ago=timedelta(seconds=5)), await _long_run(phones)

    for _ in range(2):
        await phones.tell("finished", quick)
        await phones.tell("finished", long)

    assert [(shown["title"], shown["body"], shown["path"]) for shown in phone.shown] == [
        ("Scout is done", "Your job has finished", f"/chat/{phones.team.alis_chat}?org={phones.team.org_id}")
    ]


async def test_a_job_they_already_read_or_are_looking_at_is_not_told(phones: Phones) -> None:
    phone = await phones.switch_on()
    read = await _long_run(phones)
    await phones.team.read_chat(phones.team.ali, phones.team.alis_chat, utcnow())
    await phones.tell("finished", read)

    await phones.team.read_chat(phones.team.ali, phones.team.alis_chat, utcnow() - timedelta(days=1))
    await phones.looked(phones.team.ali, timedelta(seconds=5))
    await phones.tell("finished", await _long_run(phones))
    await phones.run_jobs(later=True)

    assert phone.shown == [] and phones.queue.jobs == []  # still there a while later: it's in front of them


async def test_a_job_that_ended_as_they_closed_the_laptop_is_told(phones: Phones) -> None:
    phone = await phones.switch_on()
    await phones.looked(phones.team.ali, timedelta(seconds=40))
    await phones.tell("finished", await _long_run(phones))
    assert phone.shown == []

    await phones.looked(phones.team.ali, timedelta(minutes=2))
    await phones.run_jobs(later=True)
    await phones.run_jobs()

    assert [shown["title"] for shown in phone.shown] == ["Scout is done"]


async def test_a_teammates_part_of_a_job_is_not_told_on_its_own(phones: Phones) -> None:
    phone = await phones.switch_on()
    job = await _long_run(phones)
    part = await _long_run(phones, parent_run_id=job)
    failed_part = await phones.team.run(status="failed", parent_run_id=job, ago=timedelta(seconds=5))

    await phones.tell("finished", part)
    await phones.tell("failed", failed_part)

    assert phone.shown == []


async def test_a_routine_is_told_however_quick_but_at_most_once_an_hour(phones: Phones) -> None:
    phone = await phones.switch_on()
    routine = await _routine(phones, "News from evil.example")

    for _ in range(3):
        await phones.tell("finished", await _routine_run(phones, routine))

    (shown,) = phone.shown
    assert (shown["title"], shown["body"]) == ("Scout is done", "Your routine has finished")
    assert shown["tag"] == f"routine:{routine.id}"  # the next replaces it, instead of piling up


async def test_a_bot_that_keeps_failing_says_so_once_an_hour(phones: Phones) -> None:
    phone = await phones.switch_on()
    for _ in range(3):
        failed = await phones.team.run(status="failed", error="The provider is down.", ago=timedelta(seconds=5))
        await phones.tell("failed", failed)

    assert [shown["title"] for shown in phone.shown] == ["Scout couldn't finish"]


async def test_a_bot_that_needs_a_check_says_so_each_time_it_gets_stuck(phones: Phones) -> None:
    phone = await phones.switch_on()
    run_id = await phones.team.run(status="needs_attention")
    first, second = [
        phones.team.call(run_id, "gmail.send", "external-send", "started", at=utcnow() + timedelta(seconds=n))
        for n in range(2)
    ]
    await phones.team.add(first)

    for _ in range(2):
        await phones.tell("attention", first.id)

    (shown,) = phone.shown
    assert shown["title"] == "Scout is stuck"
    assert shown["path"].startswith(f"/chat/{phones.team.alis_chat}")

    async with phones.team.db() as db:
        await db.execute(update(ToolExecution).where(ToolExecution.id == first.id).values(status="succeeded"))
        await db.commit()
    await phones.tell("attention", first.id)  # answered: nothing to say
    assert len(phone.shown) == 1

    await phones.team.add(second)  # it went on, and got stuck on the next one
    await phones.tell("attention", second.id)
    assert len(phone.shown) == 2


async def test_a_run_that_goes_on_after_it_ended_is_told_about_again(phones: Phones) -> None:
    phone = await phones.switch_on()
    run_id = await _long_run(phones, status="failed", error="The provider is down.")
    await phones.tell("failed", run_id)

    async with phones.team.db() as db:  # Try again
        assert await run_service.queue_again(db, await db.get_one(Run, run_id), settings=TEST_SETTINGS)
        await db.commit()
    await _ended(phones, run_id, "failed")
    await phones.tell("failed", run_id)
    assert [shown["title"] for shown in phone.shown] == ["Scout couldn't finish"] * 2


async def test_a_job_that_stopped_at_its_limit_does_not_say_it_is_done(phones: Phones) -> None:
    phone = await phones.switch_on()
    run_id = await phones.team.run(ago=timedelta(seconds=5), error_code="limit")
    await phones.tell("finished", run_id)

    (stopped,) = phone.shown
    assert (stopped["title"], stopped["body"]) == (
        "Scout stopped early",
        "It reached its limit. Press Continue and it goes on",
    )

    async with phones.team.db() as db:  # Continue
        assert await run_service.queue_again(db, await db.get_one(Run, run_id), settings=TEST_SETTINGS)
        await db.commit()
    await _took(phones, run_id, utcnow() - timedelta(minutes=20))
    await _ended(phones, run_id, "succeeded")
    await phones.tell("finished", run_id)
    assert [shown["title"] for shown in phone.shown] == ["Scout stopped early", "Scout is done"]


async def test_a_database_that_does_not_answer_once_loses_nothing(
    phones: Phones, monkeypatch: pytest.MonkeyPatch
) -> None:
    phone = await phones.switch_on()
    approval_id, tell, failures = await _asks(phones), push_notices.tell, [1]

    async def tell_or_fail(*args: Any, **more: Any) -> push_notices.Told:
        if failures:
            failures.pop()
            raise OperationalError("SELECT 1", {}, Exception("the connection is closed"))
        return await tell(*args, **more)

    monkeypatch.setattr(push_notices, "tell", tell_or_fail)
    monkeypatch.setattr(tasks, "TELL_AGAIN_AFTER", (0,))
    await phones.tell("approval", approval_id)

    assert len(phone.shown) == 1


# What they want


@pytest.mark.parametrize("kind", ["approvals", "finished", "stuck"])
async def test_each_kind_can_be_switched_off(phones: Phones, kind: str) -> None:
    phone = await phones.switch_on()
    answer = await phones.team.client.patch("/api/v1/push/kinds", json={kind: False})
    assert answer.json()["kinds"] == {"approvals": True, "finished": True, "stuck": True} | {kind: False}

    await phones.tell("approval", await _asks(phones))
    await phones.tell("finished", await _long_run(phones))
    await phones.tell("failed", await phones.team.run(status="failed", ago=timedelta(seconds=5)))

    title = {"approvals": "needs your yes", "finished": "is done", "stuck": "couldn't finish"}
    assert [shown["title"] for shown in phone.shown] == [f"Scout {said}" for k, said in title.items() if k != kind]


async def test_a_member_who_left_the_chat_hears_nothing(phones: Phones) -> None:
    phone = await phones.switch_on()
    approval_id = await _asks(phones)
    async with phones.team.db() as db:
        member = await db.get_one(Membership, (phones.team.org_id, phones.team.ali))
        await db.delete(member)
        await db.commit()

    await phones.tell("approval", approval_id)

    assert phone.shown == []


async def test_what_is_not_known_or_gone_is_left_alone(phones: Phones) -> None:
    phone = await phones.switch_on()
    for kind in ("approval", "finished", "failed", "attention", "from-a-newer-version"):
        await phones.tell(kind, uuid.uuid4())
    assert phone.shown == []
