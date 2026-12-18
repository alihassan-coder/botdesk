"""A local agent asks before acting (ADR 0033): BotDesk's policy answers at the bot's security level from
the kind of action, or makes an approval that only the member whose computer it is decides, by approving or
denying it. Deciding it lets the agent carry on; the run itself keeps waiting for the desktop."""

from typing import Any

import pytest
from sqlalchemy import update

from src.models import Approval, Organization, Run
from tests.local_agents.conftest import Desk


def _ask(request_id: str = "req-1", kind: str = "execute", **more: Any) -> dict[str, Any]:
    return {
        "requestId": request_id,
        "tool": "Bash",
        "kind": kind,
        "title": "Run a command",
        "summary": "npm test",
        "input": {"command": "npm test"},
        **more,
    }


async def _working(desk: Desk, level: str = "ask-before-acting") -> tuple[str, dict[str, Any], str]:
    if level == "full-access":  # only an owner's choice allows it (ADR 0030)
        async with desk.db() as db:
            await db.execute(update(Organization).values(max_security_level="full-access"))
            await db.commit()
    await desk.bot(security_level=level)
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    return thread, await desk.take_turn(), level


@pytest.mark.parametrize(
    ("level", "kind", "decision"),
    [
        ("read-only", "read", "allow"),
        ("read-only", "edit", "deny"),
        ("read-only", "execute", "deny"),
        ("ask-before-acting", "search", "allow"),
        ("ask-before-acting", "edit", "pending"),
        ("ask-before-acting", "delete", "pending"),
        ("autonomous", "move", "allow"),
        ("autonomous", "execute", "pending"),
        ("autonomous", "other", "pending"),
        ("full-access", "execute", "allow"),
    ],
)
async def test_the_bots_level_decides_from_the_kind_of_action(desk: Desk, level: str, kind: str, decision: str) -> None:
    _, turn, _ = await _working(desk, level)

    answer = await desk.post(turn["id"], "permissions", _ask(kind=kind))

    assert answer.status_code == 200, answer.text
    assert answer.json()["decision"] == decision
    if decision == "deny":
        assert answer.json()["message"] == "Not allowed at Read only."


async def test_a_question_becomes_an_approval_only_the_computers_owner_decides(desk: Desk) -> None:
    thread, turn, _ = await _working(desk)

    asked = (await desk.post(turn["id"], "permissions", _ask())).json()

    assert asked["decision"] == "pending"
    approval = (await desk.client.get(f"{desk.org}/approvals/{asked['approvalId']}")).json()
    assert (approval["tool"], approval["title"], approval["summary"], approval["args"]) == (
        "local.claude-code.Bash",
        "Run a command",
        "npm test",
        {"command": "npm test"},
    )
    assert approval["desktop"] == {
        "id": desk.desktop["id"],
        "name": "Ali's PC",
        "agent": "claude-code",
        "agentName": "Claude Code",
    }
    assert "risk=destructive" in approval["reason"]
    decide = f"{desk.org}/approvals/{asked['approvalId']}/decide"
    edited = await desk.client.post(decide, json={"decision": "approve", "editedArgs": {"command": "ls"}})
    assert edited.status_code == 400
    assert edited.json()["detail"] == "Questions from a local agent can only be approved or denied."
    always = await desk.client.post(decide, json={"decision": "approve", "remember": {}})
    assert always.status_code == 400

    approved = await desk.client.post(decide, json={"decision": "approve"})
    await desk.idle()

    assert approved.status_code == 200, approved.text
    answer = (await desk.post(turn["id"], "permissions", _ask())).json()  # the app asks again
    assert (answer["decision"], answer["approvalId"]) == ("allow", asked["approvalId"])
    async with desk.db() as db:
        run = await db.get(Run, (await desk.turns())[0].run_id)
        assert run is not None and run.status == "waiting_desktop"  # the run still waits for the desktop
    assert thread


async def test_a_denied_question_tells_the_agent_who_said_no(desk: Desk) -> None:
    _, turn, _ = await _working(desk)
    asked = (await desk.post(turn["id"], "permissions", _ask())).json()

    await desk.client.post(f"{desk.org}/approvals/{asked['approvalId']}/decide", json={"decision": "deny"})

    answer = (await desk.post(turn["id"], "permissions", _ask())).json()
    assert (answer["decision"], answer["message"]) == ("deny", "Denied by Ali.")


async def test_someone_else_in_the_chat_cant_decide_for_alis_computer(desk: Desk) -> None:
    members = (await desk.client.get(f"{desk.org}/members")).json()
    sara_id = next(m["id"] for m in members if m["name"] == "Sara")
    group = await desk.client.post(
        f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id], "userIds": [sara_id]}
    )
    assert group.status_code == 201, group.text
    thread = f"{desk.org}/threads/{group.json()['id']}"
    await desk.send(thread, "@coder fix the failing test")
    turn = await desk.take_turn()
    asked = (await desk.post(turn["id"], "permissions", _ask())).json()

    await desk.as_member("sara@acme.dev")
    refused = await desk.client.post(f"{desk.org}/approvals/{asked['approvalId']}/decide", json={"decision": "approve"})

    assert refused.status_code == 403
    assert refused.json()["detail"] == "Only the member whose computer this runs on can decide it."


async def test_an_allowed_fetch_marks_the_run_as_having_read_outside_content(desk: Desk) -> None:
    _, turn, _ = await _working(desk)

    fetched = await desk.post(turn["id"], "permissions", _ask("req-2", kind="fetch", title="Fetch a page"))
    after = await desk.post(turn["id"], "permissions", _ask("req-3", kind="edit", title="Edit a file"))

    assert fetched.json()["decision"] == "allow"
    assert after.json()["decision"] == "pending"
    async with desk.db() as db:
        run = await db.get(Run, (await desk.turns())[0].run_id)
        assert run is not None and run.tainted


async def test_a_turn_that_ends_expires_its_open_questions(desk: Desk) -> None:
    _, turn, _ = await _working(desk)
    asked = (await desk.post(turn["id"], "permissions", _ask())).json()

    await desk.finish(turn["id"], status="cancelled")

    approval = (await desk.client.get(f"{desk.org}/approvals/{asked['approvalId']}")).json()
    assert approval["status"] == "expired"
    assert (await desk.post(turn["id"], "permissions", _ask())).status_code == 409


async def test_a_long_wait_returns_as_soon_as_the_owner_decides(desk: Desk) -> None:
    import asyncio

    _, turn, _ = await _working(desk)
    asked = (await desk.post(turn["id"], "permissions", _ask())).json()

    async def decide_soon() -> None:
        await asyncio.sleep(0.2)
        await desk.client.post(f"{desk.org}/approvals/{asked['approvalId']}/decide", json={"decision": "approve"})

    waiting = asyncio.create_task(desk.post(turn["id"], "permissions", _ask(), wait=10))
    await decide_soon()
    answer = await asyncio.wait_for(waiting, 5)

    assert answer.json()["decision"] == "allow"


async def test_a_question_nobody_answers_expires_and_the_run_keeps_waiting_for_its_desktop(desk: Desk) -> None:
    from datetime import UTC, datetime, timedelta

    from src.jobs.queue import JobEnv
    from src.jobs.tasks import expire_approvals

    _, turn, _ = await _working(desk)
    asked = (await desk.post(turn["id"], "permissions", _ask())).json()
    await desk.send_events(turn["id"])  # still working
    runs = desk.app.state.runs
    async with desk.db() as db:  # an hour on: the question was asked for as long as a turn may last
        await db.execute(update(Approval).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        await db.commit()

    await expire_approvals(
        JobEnv(runs, runs.queue, runs.sessionmaker, runs.settings), int(datetime.now(UTC).timestamp())
    )
    await desk.idle()

    answer = (await desk.post(turn["id"], "permissions", _ask())).json()
    assert (answer["decision"], answer["message"]) == ("deny", "Nobody answered in time.")
    approval = (await desk.client.get(f"{desk.org}/approvals/{asked['approvalId']}")).json()
    assert approval["status"] == "expired"
    async with desk.db() as db:
        run = await db.get(Run, (await desk.turns())[0].run_id)
        assert run is not None and run.status == "waiting_desktop"
