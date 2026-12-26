"""How often people had to correct the bot, in its first month and in this one (`services.lesson_numbers`)."""

import uuid
from datetime import timedelta
from typing import Any

from src.core.database import utcnow
from src.models import Approval
from tests.lessons.conftest import School

SAVE: dict[str, Any] = {"tool": "files.save", "risk": "write-internal"}


async def did(
    school: School,
    how_many: int,
    *,
    days_ago: float,
    decided: str | None = None,
    tool: str = "demo.send_email",
    risk: str = "external-send",
    status: str = "succeeded",
    **call: Any,
) -> None:
    """The bot sent so many emails then: by itself, or after a person `decided`."""
    run_id = await school.team.run(ago=timedelta(days=days_ago))
    at = utcnow() - timedelta(days=days_ago)
    status = "denied" if decided in ("denied", "expired") else status
    for _ in range(how_many):
        row = school.team.call(run_id, tool, risk, status, at=at, **call)
        rows: list[Any] = [row]
        if decided:
            rows.append(
                Approval(
                    org_id=school.team.org_id,
                    run_id=run_id,
                    thread_id=school.team.alis_chat,
                    bot_id=school.team.bot,
                    tool_execution_id=row.id,
                    tool_name=row.tool_name,
                    risk=row.risk,
                    title="Send an email",
                    summary="Send an email",
                    reason="",
                    args={},
                    status=decided,
                    decided_by=None if decided == "expired" else school.team.ali,
                    decided_at=at,
                    expires_at=at,
                )
            )
        await school.team.add(*rows)


async def numbers(school: School) -> tuple[tuple[int, int] | None, tuple[int, int] | None]:
    page = await school.page()
    before, now = page["before"], page["now"]
    return (
        (before["corrected"], before["actions"]) if before else None,
        (now["corrected"], now["actions"]) if now else None,
    )


async def test_nothing_is_said_before_ten_actions(school: School) -> None:
    assert await numbers(school) == (None, None)
    await did(school, 7, days_ago=1)
    await did(school, 2, days_ago=1, decided="edited")
    # What only reads, can't be corrected, failed, was never answered, or was a computer's own step doesn't count.
    await did(school, 1, days_ago=1, tool="web.read", risk="read")
    await did(school, 1, days_ago=1, tool="team.handoff", risk="write-internal")
    await did(school, 1, days_ago=1, status="failed")
    await did(school, 1, days_ago=1, decided="expired")
    await did(school, 1, days_ago=1, tool="local.command", risk="destructive")
    assert await numbers(school) == (None, None)
    await did(school, 1, days_ago=1, decided="approved")
    assert await numbers(school) == (None, (2, 10))


async def test_what_only_read_something_doesnt_make_it_look_better(school: School) -> None:
    """Once a run has read outside text, opening a page is on record as sending something out (ADR 0004 \u00a75), and an
    MCP tool counts as that until an admin says what it does. Neither is a thing a person could have corrected."""
    await did(school, 40, days_ago=1, tool="web.read")
    await did(school, 40, days_ago=1, tool="mcp-crm.find")
    await did(school, 4, days_ago=1, result={"isError": True})  # it said that it didn't work
    assert await numbers(school) == (None, None)
    # What a person was asked about counts, whatever it was, and so does what surely changed something.
    await did(school, 3, days_ago=1, tool="web.read", decided="approved")
    await did(school, 2, days_ago=1, tool="mcp-crm.find", decided="denied")
    await did(school, 1, days_ago=1, tool="local.command", risk="destructive", decided="denied")
    await did(school, 2, days_ago=1, tool="mcp-crm.add", risk="write-external")
    await did(school, 2, days_ago=1)
    assert await numbers(school) == (None, (3, 10))


async def test_a_no_or_an_undo_counts_inside_botdesk_too(school: School) -> None:
    """A file somebody put back is a correction like any other, and one nobody minded an action like any other."""
    await did(school, 8, days_ago=1)
    await did(school, 1, days_ago=1, **SAVE, undo_state="undone", undo_by=school.team.ali)
    await did(school, 1, days_ago=1, **SAVE, decided="denied")
    await did(school, 5, days_ago=1, **SAVE)
    assert await numbers(school) == (None, (2, 15))


async def test_more_emails_dont_make_undone_files_look_like_fewer(school: School) -> None:
    """Ten saves of 210 were undone in both months. Counting only those ten, "10 of 10" became "10 of 50"."""
    for days_ago, emails in ((80, 0), (5, 40)):
        await did(school, 10, days_ago=days_ago, **SAVE, undo_state="undone", undo_by=school.team.ali)
        await did(school, 200, days_ago=days_ago, **SAVE)
        await did(school, emails, days_ago=days_ago)
    assert await numbers(school) == ((10, 210), (10, 250))


async def test_the_first_month_and_this_one(school: School) -> None:
    await did(school, 14, days_ago=100)
    await did(school, 3, days_ago=90, decided="edited")
    await did(school, 2, days_ago=85, decided="denied")
    await did(school, 1, days_ago=80, undo_state="undone", undo_by=school.team.sara)
    await did(school, 9, days_ago=50, decided="denied")  # in between: neither
    await did(school, 17, days_ago=5)
    await did(school, 1, days_ago=2, decided="edited")
    assert await numbers(school) == ((6, 20), (1, 18))


async def test_a_young_bot_has_only_this_month(school: School) -> None:
    await did(school, 12, days_ago=40, decided="edited")
    await did(school, 10, days_ago=3)
    assert await numbers(school) == (None, (0, 10))


async def test_another_bots_actions_arent_its_own(school: School) -> None:
    made = await school.team.client.post(f"{school.org}/bots", json={"name": "Other"})
    run_id = await school.team.run(bot_id=uuid.UUID(made.json()["id"]), ago=timedelta(days=1))
    at = utcnow() - timedelta(days=1)
    calls = [school.team.call(run_id, "demo.send_email", "external-send", "succeeded", at=at) for _ in range(12)]
    await school.team.add(*calls)
    assert await numbers(school) == (None, None)
