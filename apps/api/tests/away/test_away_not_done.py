"""What didn't happen: the report never says "done" for a call that failed, was turned down or that nobody
approved, and what failed stays in sight until the member puts it away."""

import uuid
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import update

from src.core.database import utcnow
from src.models import Approval, File, Organization, ToolExecution
from src.models.run import really_succeeded
from src.services import away_service
from tests.away.conftest import HOUR, Team

SENT = ("gmail.send", "external-send", "succeeded")
QUIET = {"done": 0, "answered": 0, "needsYou": 0, "failed": 0}


def _texts(item: dict[str, Any]) -> list[str]:
    return [action["text"] for action in item["actions"]]


@pytest.mark.parametrize(
    ("status", "result", "did_it"),
    [
        ("succeeded", {"id": "m1"}, True),
        ("succeeded", None, True),
        ("succeeded", {"text": "No such project", "isError": True}, False),
        ("succeeded", {"text": "ok", "isError": False}, True),
        ("succeeded", {"exitCode": 0, "output": ""}, True),
        ("succeeded", {"exitCode": 127, "output": "not found"}, False),
        ("succeeded", {"exitCode": None, "output": ""}, True),
        ("failed", None, False),
        ("denied", None, False),
        ("started", None, False),
    ],
)
def test_a_call_that_answered_with_a_failure_did_not_succeed(
    status: str, result: dict[str, Any] | None, did_it: bool
) -> None:
    assert really_succeeded(status, result) is did_it


async def test_a_tool_that_answered_with_a_failure_is_not_done(team: Team) -> None:
    run = await team.run("Deploy the site")
    await team.add(
        team.call(run, "computer.run", "write-external", "succeeded", at=utcnow(), result={"exitCode": 1}),
        team.call(run, "computer.run", "write-external", "succeeded", at=utcnow(), result={"exitCode": 127}),
        team.call(run, "gmail.send", "external-send", "succeeded", at=utcnow(), result={"isError": True, "text": "no"}),
    )

    report = await team.report()

    assert report["counts"] == QUIET | {"failed": 1}
    (item,) = report["failed"]
    assert (item["outcome"], item["actions"], item["reason"]) == ("failed", [], None)
    assert item["problems"] == ["2 commands on its computer failed", "1 email wasn't sent"]


async def test_an_mcp_tool_nobody_set_a_risk_for_is_no_proof_of_work(team: Team) -> None:
    await team.run("Any open issues?", tools=[("mcp-x.list_issues", "external-send", "succeeded")])
    await team.run("File it", tools=[("mcp-x.create_issue", "write-external", "succeeded")])

    report = await team.report()

    assert report["counts"] == QUIET | {"done": 1, "answered": 1}
    lines = {item["title"]: item["actions"][0] for item in report["done"]}
    assert (lines["Any open issues?"]["text"], lines["Any open issues?"]["looked"]) == ("Used “List issues”", True)
    assert lines["File it"]["looked"] is False


async def test_work_that_partly_failed_says_both(team: Team) -> None:
    run = await team.run("Send the invoices", tools=[SENT, SENT])
    to_omar = {"args_hash": "b" * 64}
    await team.add(team.call(run, "gmail.send", "external-send", "failed", at=utcnow(), **to_omar))

    (item,) = (await team.report())["done"]

    assert (item["outcome"], _texts(item), item["problems"]) == ("done", ["Sent 2 emails"], ["1 email wasn't sent"])


async def test_a_send_that_failed_then_went_through_is_not_a_problem(team: Team) -> None:
    run = await team.run("Send the invoice", tools=[SENT])
    earlier = utcnow() - 2 * HOUR
    await team.add(team.call(run, "gmail.send", "external-send", "failed", at=earlier))  # the same arguments

    (item,) = (await team.report())["done"]

    assert (_texts(item), item["problems"]) == (["Sent an email"], [])


async def test_what_nobody_approved_is_said_even_when_the_chat_was_read(team: Team) -> None:
    run = await team.run("Write to Sara")
    approval = await team.approval(run, team.alis_chat)
    await _settle(team, approval, "expired")
    await team.read_chat(team.ali, team.alis_chat, utcnow())

    report = await team.report()

    assert report["counts"] == QUIET | {"failed": 1}
    assert report["failed"][0]["problems"] == ["Nobody approved: Send an email"]


async def test_what_somebody_turned_down_is_said_but_not_as_a_failure_to_who_did(team: Team) -> None:
    mine = await team.run("Write to Sara")
    await _settle(team, await team.approval(mine, team.alis_chat), "denied", by=team.ali)
    theirs = await team.run("Write to Omar")
    await _settle(team, await team.approval(theirs, team.alis_chat), "denied", by=team.sara)

    report = await team.report()

    assert [(i["title"], i["outcome"], i["problems"]) for i in report["done"]] == [
        ("Write to Sara", "answered", ["Turned down: Send an email"])
    ]
    assert [(i["title"], i["problems"]) for i in report["failed"]] == [
        ("Write to Omar", ["Turned down: Send an email"])
    ]


async def test_a_page_that_did_not_open_is_said_without_calling_the_answer_a_failure(team: Team) -> None:
    await team.run("What's new?", tools=[("browser.open", "read", "failed")])

    (item,) = (await team.report())["done"]

    assert (item["outcome"], item["problems"]) == ("answered", ["A web page didn't open"])


async def test_a_failed_job_says_what_it_already_did(team: Team) -> None:
    await team.run("Send the invoices", tools=[SENT, SENT], status="failed", error="The provider is down.")

    (item,) = (await team.report())["failed"]

    assert (item["reason"], _texts(item)) == ("The provider is down.", ["Sent 2 emails"])


async def test_what_failed_stays_until_it_is_put_away(team: Team) -> None:
    await team.run("Send the invoices", tools=[SENT], ago=2 * HOUR)
    await team.run("Post the update", status="failed", error="Down.", ago=2 * HOUR)
    await team.seen(await team.report())
    await team.member(team.ali, last_seen_at=utcnow() - timedelta(minutes=61), previously_seen_at=utcnow() - 3 * HOUR)

    later = await team.report()

    assert later["counts"] == QUIET | {"failed": 1}  # the rest was on screen once: that's enough for it
    await team.seen(later, done=True)
    assert (await team.report())["counts"] == QUIET


async def test_what_failed_stays_for_a_day_at_most(team: Team) -> None:
    await team.run("Post the update", status="failed", error="Down.", ago=timedelta(hours=25))
    await team.member(team.ali, last_seen_at=utcnow() - 2 * HOUR)
    assert (await team.report())["counts"] == QUIET
    await team.member(team.ali, last_seen_at=utcnow() - timedelta(hours=30))  # away for longer: it's all news
    assert (await team.report())["counts"] == QUIET | {"failed": 1}


async def test_a_check_counts_from_when_the_action_started_not_the_run(team: Team) -> None:
    """A run can work for hours before it needs a person: that's when it became news."""
    run = await team.run("Pay the invoice", status="needs_attention", ago=5 * HOUR)
    started = utcnow() - timedelta(minutes=5)
    await team.add(team.call(run, "gmail.send", "external-send", "started", at=started, started_at=started))

    async with team.db() as db:
        (check,) = await away_service._checks(db, org_id=team.org_id, user_id=team.ali)
    assert check.asked_at == started


async def test_a_file_is_only_listed_in_its_own_organization(team: Team) -> None:
    run = await team.run("Write the report", tools=[("files.save", "write-internal", "succeeded")])
    other = Organization(id=uuid.uuid4(), name="Other", slug="other")
    await team.add(
        other,
        File(
            id=uuid.uuid4(),
            org_id=other.id,
            run_id=run,
            path="theirs.md",
            storage_key="k",
            storage="local",
            content_type="text/markdown",
            size_bytes=1,
            sha256="0" * 64,
        ),
    )

    (item,) = (await team.report())["done"]

    assert (item["files"], _texts(item)) == ([], ["Saved a file"])


async def _settle(team: Team, approval_id: uuid.UUID, status: str, *, by: uuid.UUID | None = None) -> None:
    """As `approval_service._settle` leaves it: the approval decided, its call denied."""
    async with team.db() as db:
        approval = await db.get_one(Approval, approval_id)
        approval.status, approval.decided_by = status, by  # type: ignore[assignment]
        await db.execute(
            update(ToolExecution)
            .where(ToolExecution.id == approval.tool_execution_id)
            .values(status="denied", error="Not approved.", finished_at=utcnow())
        )
        await db.commit()
