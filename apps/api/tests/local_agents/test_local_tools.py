"""A local agent uses BotDesk's own tools (ADR 0036): it's offered the bot's tools, and its calls meet the
same policy, approvals and record as any bot's. A call runs at most once however often the app asks, never
after the turn ended, and never for another computer's turn."""

import uuid
from datetime import timedelta
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import Egress, NoArgs, PluginManifest, RiskClass, ToolContext, ToolSpec
from sqlalchemy import delete, select, update

from src.core.database import utcnow
from src.models import Approval, Bot, BotSkill, BotTool, Membership, Organization, Run, Skill, Task, ToolExecution
from src.runtime.checking.receipt import MAYBE
from src.services.approval_service import NOT_YOUR_COMPUTER
from tests.local_agents.conftest import BACKUP, CODER_MODEL, Desk
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop

EMAIL = {"to": "ali@example.com", "subject": "Launch", "body": "It's Thursday."}
NOTE = {"title": "Launch", "body": "Thursday"}


async def working(desk: Desk, text: str = "Send the launch email") -> tuple[str, str, uuid.UUID]:
    """A turn Ali's PC works on: its chat, its id and its run."""
    thread = await desk.dm()
    run_id = await desk.send(thread, text)
    return thread, (await desk.take_turn())["id"], run_id


async def call(
    desk: Desk, turn_id: str, name: str, arguments: dict[str, Any] | None = None, *, call_id: str = "c1", **params: Any
) -> dict[str, Any]:
    body = {"callId": call_id, "name": name, "arguments": arguments or {}}
    answer = await desk.post(turn_id, "tool-calls", body, **params)
    assert answer.status_code == 200, answer.text
    out: dict[str, Any] = answer.json()
    return out


async def the_approval(desk: Desk) -> dict[str, Any]:
    listed = (await desk.client.get(f"{desk.org}/approvals")).json()
    assert len(listed) == 1
    found: dict[str, Any] = listed[0]
    return found


async def decide(desk: Desk, approval_id: str, decision: str = "approve", **more: Any) -> httpx.Response:
    return await desk.client.post(f"{desk.org}/approvals/{approval_id}/decide", json={"decision": decision, **more})


async def calls(desk: Desk, run_id: uuid.UUID) -> list[ToolExecution]:
    async with desk.db() as db:
        return list(await db.scalars(select(ToolExecution).where(ToolExecution.run_id == run_id)))


def outbox(desk: Desk) -> list[dict[str, str]]:
    """What the demo plugin's email tool really sent."""
    tool = desk.app.state.runs.registry.get("demo.send_email")
    state = next(c.cell_contents for c in tool.spec.handler.__closure__ if hasattr(c.cell_contents, "sent"))
    sent: list[dict[str, str]] = state.sent
    return sent


# The list


async def test_the_agent_is_offered_the_bots_tools_and_told_how_they_work(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    listed = await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))

    assert listed.status_code == 200, listed.text
    tools = {tool["name"]: tool for tool in listed.json()["tools"]}
    email = tools["demo__send_email"]
    assert (email["title"], email["readOnly"]) == ("Send an email", False)
    assert email["inputSchema"]["type"] == "object"
    assert set(email["inputSchema"]["required"]) == {"to", "subject"}
    assert tools["demo__read_inbox"]["readOnly"] is True
    assert "files__read" in tools
    assert "update_plan" not in tools
    assert tools["read_result"]["readOnly"] is True
    told = listed.json()["instructions"]
    assert "MCP server named botdesk" in told
    assert "<untrusted-content>" in told
    assert "not on this computer's disk" in told
    assert "cloud computer" not in told  # it has none


async def test_a_bot_with_no_tools_gets_none_and_no_words_about_them(desk: Desk) -> None:
    async with desk.db() as db:
        await db.execute(delete(BotTool))
        await db.commit()
    _, turn, _ = await working(desk)

    listed = await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))

    # `browserHolds`: the app's own one (ADR 0064), which is no tool of BotDesk's.
    nothing: dict[str, Any] = {
        "tools": [],
        "instructions": "",
        "fileTools": None,
        "browser": False,
        "browserHolds": False,
    }
    assert listed.json() == nothing


async def test_browser_tools_are_left_out_when_the_worker_is_another_process(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    names = await _names(desk, turn)
    assert "browser__open" in names

    settings = desk.app.state.runs.settings
    desk.app.state.runs.settings = settings.model_copy(update={"worker_mode": "separate"})
    names = await _names(desk, turn)
    refused = await call(desk, turn, "browser__open", {"url": "https://example.com"})

    assert not {name for name in names if name.startswith("browser__")}
    assert "demo__send_email" in names
    assert (refused["status"], refused["isError"]) == ("done", True)


async def test_helpers_arent_offered_because_the_agent_has_its_own(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    names = await _names(desk, turn)
    refused = await call(desk, turn, "web__helpers", {"helpers": []})

    assert "web__read" in names and "web__helpers" not in names
    assert (refused["status"], refused["isError"]) == ("done", True)


async def _names(desk: Desk, turn_id: str) -> set[str]:
    listed = await desk.client.get(f"{DESKTOP}/turns/{turn_id}/tools", headers=bearer(desk.token))
    return {tool["name"] for tool in listed.json()["tools"]}


# Calls


async def test_a_call_that_needs_no_approval_runs_and_shows_in_the_chat(desk: Desk) -> None:
    thread, turn, run_id = await working(desk)

    answer = await call(desk, turn, "demo__create_note", NOTE)

    assert (answer["status"], answer["isError"], answer["waitingFor"]) == ("done", False, None)
    assert '"saved": true' in answer["text"]
    events = await desk.events(run_id, "tool_started", "tool_finished")
    assert [(kind, data["tool"]) for kind, data in events] == [
        ("tool_started", "demo.create_note"),
        ("tool_finished", "demo.create_note"),
    ]
    await desk.finish(turn, reply="Noted.")
    reply = (await desk.messages(thread))[-1]
    assert [(part["type"], part.get("tool")) for part in reply["parts"]] == [
        ("tool-call", "demo.create_note"),
        ("text", None),
        ("receipt", None),
    ]


async def test_asking_again_with_the_same_call_id_reads_the_answer_and_runs_nothing(desk: Desk) -> None:
    _, turn, run_id = await working(desk)

    first = await call(desk, turn, "demo__create_note", NOTE)
    again = await call(desk, turn, "demo__create_note", NOTE)
    other = await call(desk, turn, "demo__create_note", NOTE, call_id="c2")

    assert again == first
    assert '"notesInOrganization": 2' in other["text"]  # only the new id made a second note
    assert len(await calls(desk, run_id)) == 2


@pytest.mark.parametrize(
    ("name", "arguments", "words"),
    [
        ("demo__send_email", {"to": "nobody"}, "The arguments for demo.send_email are wrong"),
        ("demo__send_emails", EMAIL, "Did you mean demo__send_email"),
        ("team__handoffs", {}, "There is no tool called team__handoffs"),
    ],
)
async def test_a_call_that_makes_no_sense_says_what_is_wrong(
    desk: Desk, name: str, arguments: dict[str, Any], words: str
) -> None:
    _, turn, run_id = await working(desk)

    answer = await call(desk, turn, name, arguments)

    assert (answer["status"], answer["isError"]) == ("done", True)
    assert words in answer["text"]
    assert [data["status"] for _, data in await desk.events(run_id, "tool_finished")] == ["failed"]


async def test_a_read_only_bots_agent_is_refused_and_told_why(desk: Desk) -> None:
    await desk.bot(security_level="read-only")
    _, turn, _ = await working(desk)

    answer = await call(desk, turn, "demo__send_email", EMAIL)

    assert (answer["status"], answer["isError"]) == ("done", True)
    assert "Not allowed: this bot's security level (Read only)" in answer["text"]
    assert outbox(desk) == []


async def test_a_tool_the_bot_isnt_allowed_to_use_doesnt_run(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    async with desk.db() as db:  # someone switches the Demo app off for this bot, mid-turn
        await db.execute(update(BotTool).where(BotTool.plugin_id == "demo").values(enabled=False))
        await db.commit()

    answer = await call(desk, turn, "demo__create_note", NOTE)

    assert answer["isError"] is True
    assert "There is no tool called demo__create_note" in answer["text"]
    assert "demo__create_note" not in await _names(desk, turn)


async def test_a_risky_call_waits_for_a_person_then_runs_once(desk: Desk) -> None:
    thread, turn, run_id = await working(desk)

    asked = await call(desk, turn, "demo__send_email", EMAIL)
    waiting = await call(desk, turn, "demo__send_email", EMAIL)

    pending = {"status": "pending", "text": "", "isError": False, "waitingFor": "approval", "park": False}
    assert asked == waiting == pending
    assert outbox(desk) == []
    approval = await the_approval(desk)
    assert (approval["tool"], approval["summary"]) == ("demo.send_email", "Send an email to ali@example.com: Launch")
    assert approval["desktop"]["name"] == "Ali's PC"
    [(_, requested)] = await desk.events(run_id, "approval_requested")
    assert requested["approval"]["id"] == approval["id"]

    assert (await decide(desk, approval["id"])).status_code == 200
    await desk.idle()
    assert outbox(desk) == []  # deciding runs nothing by itself, and never resumes the run
    assert (await desk.run(run_id)).status == "waiting_desktop"
    answer = await call(desk, turn, "demo__send_email", EMAIL)
    again = await call(desk, turn, "demo__send_email", EMAIL)

    assert (answer["status"], answer["isError"]) == ("done", False)
    assert again == answer
    assert len(outbox(desk)) == 1
    await desk.finish(turn, reply="Sent.")
    reply = (await desk.messages(thread))[-1]
    assert [part["type"] for part in reply["parts"]] == ["approval", "tool-call", "text", "receipt"]


# A call that waits and is woken by the decision: test_local_tools_postgres.py, where each has its own connection.


async def test_a_denied_call_tells_the_agent_a_person_said_no(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)

    await decide(desk, (await the_approval(desk))["id"], "deny")
    answer = await call(desk, turn, "demo__send_email", EMAIL)

    assert (answer["status"], answer["isError"]) == ("done", True)
    assert answer["text"] == "A person denied this action, so it wasn't done. Don't try it again without asking."
    assert outbox(desk) == []


async def test_an_approved_call_is_refused_when_the_ceiling_dropped_meanwhile(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    await decide(desk, (await the_approval(desk))["id"])
    async with desk.db() as db:
        await db.execute(update(Organization).values(max_security_level="read-only"))
        await db.commit()

    answer = await call(desk, turn, "demo__send_email", EMAIL)

    assert answer["isError"] is True
    assert "your organization's highest security level was lowered to Read only" in answer["text"]
    assert outbox(desk) == []


async def test_outside_text_taints_the_run_so_the_next_risky_call_asks(desk: Desk) -> None:
    await desk.bot(security_level="autonomous")
    _, turn, run_id = await working(desk)
    before = await call(desk, turn, "demo__send_email", EMAIL)

    inbox = await call(desk, turn, "demo__read_inbox", call_id="c2")
    after = await call(desk, turn, "demo__send_email", EMAIL, call_id="c3")
    inbox_again = await call(desk, turn, "demo__read_inbox", call_id="c2")

    assert before["status"] == "done"
    assert inbox["text"].startswith('<untrusted-content source="demo.read_inbox">')
    assert inbox_again == inbox
    assert (await desk.run(run_id)).tainted is True
    assert (after["status"], after["waitingFor"]) == ("pending", "approval")
    assert (await the_approval(desk))["tainted"] is True


async def test_the_agent_looks_through_a_result_it_was_given_and_no_other_runs(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__read_inbox")
    (made,) = await calls(desk, run_id)

    found = await call(desk, turn, "read_result", {"result": made.tool_call_id, "find": "a"}, call_id="c2")
    nothing = await call(
        desk, turn, "read_result", {"result": made.tool_call_id, "find": "zebra crossing"}, call_id="c3"
    )
    await desk.finish(turn, reply="Read it.")
    _, later, _ = await working(desk, "And now?")
    other_run = await call(desk, later, "read_result", {"result": made.tool_call_id})

    assert found["isError"] is False
    assert '<untrusted-content source="demo.read_inbox">' in found["text"]
    assert nothing["text"].startswith('"zebra crossing" isn\'t in the result')
    assert other_run["isError"] is True and "no such result in this task" in other_run["text"]
    assert len(await calls(desk, run_id)) == 1  # reading on is no call of its own


async def test_a_call_still_running_is_waited_for_then_nobody_knows(desk: Desk) -> None:
    """The request that ran it died: it's never run again, and its agent hears that nobody knows."""
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__create_note", NOTE)
    async with desk.db() as db:  # as if it had started just now, and not finished
        values = {"status": "started", "result": None, "finished_at": None, "started_at": utcnow()}
        await db.execute(update(ToolExecution).values(**values))
        await db.commit()

    running = await call(desk, turn, "demo__create_note", NOTE)
    async with desk.db() as db:
        await db.execute(update(ToolExecution).values(started_at=utcnow() - timedelta(minutes=2)))
        await db.commit()
    unknown = await call(desk, turn, "demo__create_note", NOTE)
    again = await call(desk, turn, "demo__create_note", NOTE)

    assert (running["status"], running["waitingFor"]) == ("pending", "running")
    assert (unknown["status"], unknown["isError"]) == ("done", True)
    assert unknown["text"] == "It isn't known whether this was done. Check before you try again."
    assert again == unknown
    assert (await desk.events(run_id, "tool_finished"))[-1][1]["status"] == "unknown"
    await desk.finish(turn, reply="I couldn't check.")
    assert [c.status for c in await calls(desk, run_id)] == ["unknown"]  # nobody has to answer for it
    assert (await desk.run(run_id)).status == "succeeded"


async def test_a_failing_tool_says_why_and_the_turn_goes_on(desk: Desk) -> None:
    _, turn, run_id = await working(desk)

    first = await call(desk, turn, "files__read", {"path": "nowhere.md"})
    again = await call(desk, turn, "files__read", {"path": "nowhere.md"})

    assert (first["status"], first["isError"]) == ("done", True)
    assert first["text"].startswith("The tool failed: ")
    assert "[BotDesk] Only other arguments can help" in first["text"].splitlines()[-1]
    # Asked for again (its answer got lost, say): the same failure as saved, without the advice.
    assert (again["status"], again["isError"]) == ("done", True)
    assert again["text"] == "\n".join(first["text"].splitlines()[:-1])
    assert (await desk.run(run_id)).status == "waiting_desktop"


async def test_arguments_too_big_to_be_a_mistake_are_refused(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    body = {"callId": "c1", "name": "demo__create_note", "arguments": {"title": "x", "body": "y" * 210_000}}

    assert (await desk.post(turn, "tool-calls", body)).status_code == 422


# Withdrawing


async def test_an_agent_that_stops_waiting_takes_its_question_back(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL, call_id="toolu/1")
    approval = await the_approval(desk)

    first = await desk.post(turn, "tool-calls/toolu%2F1/withdraw", {})
    repeated = await desk.post(turn, "tool-calls/toolu%2F1/withdraw", {})
    unknown = await desk.post(turn, "tool-calls/never-made/withdraw", {})

    assert [r.status_code for r in (first, repeated, unknown)] == [204, 204, 204]
    assert (await decide(desk, approval["id"])).status_code == 409
    [(_, decided)] = await desk.events(run_id, "approval_decided")
    assert decided["approval"]["status"] == "expired"
    answer = await call(desk, turn, "demo__send_email", EMAIL, call_id="toolu/1")
    assert answer["text"] == "Nobody approved this action in time, so it wasn't done."


async def test_withdrawing_a_finished_call_changes_nothing(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    done = await call(desk, turn, "demo__create_note", NOTE)

    assert (await desk.post(turn, "tool-calls/c1/withdraw", {})).status_code == 204

    assert await call(desk, turn, "demo__create_note", NOTE) == done


# Who may call, and until when


async def test_another_computers_token_cant_see_or_touch_the_turn(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    await desk.as_member("sara@acme.dev")  # a colleague with her own computer
    _, saras = await ready_desktop(desk.client, "Sara's PC")
    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
    base = f"{DESKTOP}/turns/{turn}"

    refused = [
        await desk.client.get(f"{base}/tools", headers=bearer(saras)),
        await desk.client.post(f"{base}/tool-calls", json=body, headers=bearer(saras)),
        await desk.client.post(f"{base}/tool-calls/c1/withdraw", headers=bearer(saras)),
    ]

    assert [r.status_code for r in refused] == [404, 404, 404]
    assert len(await calls(desk, run_id)) == 1
    assert [c.status for c in await calls(desk, run_id)] == ["waiting_approval"]


async def test_a_session_is_no_way_in(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    body = {"callId": "c1", "name": "demo__create_note", "arguments": NOTE}

    assert (await desk.client.get(f"{DESKTOP}/turns/{turn}/tools")).status_code == 401
    assert (await desk.client.post(f"{DESKTOP}/turns/{turn}/tool-calls", json=body)).status_code == 401


@pytest.mark.parametrize("how", ["finished", "stopped"])
async def test_nothing_runs_once_the_turn_is_over(desk: Desk, how: str) -> None:
    """Approved a moment before the turn ended: it wasn't done, and it never will be."""
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    await decide(desk, (await the_approval(desk))["id"])
    if how == "finished":
        await desk.finish(turn, reply="Done without it.")
    else:
        assert (await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")).status_code == 200
        await desk.idle()

    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}
    approved = await desk.post(turn, "tool-calls", body)
    new = await desk.post(turn, "tool-calls", {**body, "callId": "c2"})
    listed = await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))

    assert [r.status_code for r in (approved, new, listed)] == [409, 409, 409]
    assert outbox(desk) == []
    [row] = await calls(desk, run_id)
    assert (row.status, row.error) == ("failed", "The turn ended before this was done, so it wasn't done.")


async def test_an_approval_nobody_answered_ends_with_the_turn(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    approval = await the_approval(desk)

    await desk.finish(turn, reply="Never mind.")

    assert (await decide(desk, approval["id"])).status_code == 409
    async with desk.db() as db:
        assert await db.scalar(select(Approval.status)) == "expired"


async def test_a_turn_not_taken_yet_has_no_tools(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Hello")
    turn = await desk.turn(run_id)

    listed = await desk.client.get(f"{DESKTOP}/turns/{turn.id}/tools", headers=bearer(desk.token))

    assert listed.status_code == 409


async def test_someone_who_left_the_organization_loses_its_tools_mid_turn(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    async with desk.db() as db:
        requester = await db.scalar(select(Run.requester_id).where(Run.id == run_id))
        await db.execute(delete(Membership).where(Membership.user_id == requester))
        await db.commit()
    body = {"callId": "c1", "name": "demo__create_note", "arguments": NOTE}

    refused = await desk.post(turn, "tool-calls", body)

    assert refused.status_code == 409
    assert refused.json()["detail"].startswith("You aren't in this chat any more")
    assert await calls(desk, run_id) == []


# Deciding: BotDesk's tools are approved as any bot's (the agent's own questions stay yes or no)


async def test_a_person_edits_the_call_and_the_edited_one_runs(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    approval = await the_approval(desk)
    assert set(approval["argsSchema"]["required"]) == {"to", "subject"}

    edited = await decide(desk, approval["id"], editedArgs={**EMAIL, "subject": "Launch, moved"})
    await desk.idle()
    answer = await call(desk, turn, "demo__send_email", EMAIL)

    assert edited.status_code == 200, edited.text
    assert edited.json()["status"] == "edited"
    assert '"subject": "Launch, moved"' in answer["text"]
    assert [email["subject"] for email in outbox(desk)] == ["Launch, moved"]
    assert (await desk.run(run_id)).status == "waiting_desktop"


async def test_always_allow_covers_the_agents_next_call(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await call(desk, turn, "demo__draft_email", EMAIL)
    approval = await the_approval(desk)
    assert approval["alwaysAllow"] is not None

    allowed = await decide(desk, approval["id"], remember={})
    first = await call(desk, turn, "demo__draft_email", EMAIL)
    second = await call(desk, turn, "demo__draft_email", {**EMAIL, "subject": "Another"}, call_id="c2")

    assert allowed.status_code == 200, allowed.text
    assert (first["status"], second["status"]) == ("done", "done")  # the second asked nobody


async def test_anyone_in_the_chat_may_decide_a_call_to_botdesks_tools(desk: Desk) -> None:
    members = (await desk.client.get(f"{desk.org}/members")).json()
    sara_id = next(m["id"] for m in members if m["name"] == "Sara")
    group = await desk.client.post(
        f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id], "userIds": [sara_id]}
    )
    await desk.send(f"{desk.org}/threads/{group.json()['id']}", "@coder send the launch email")
    turn = (await desk.take_turn())["id"]
    await call(desk, turn, "demo__send_email", EMAIL)

    await desk.as_member("sara@acme.dev")
    approved = await decide(desk, (await the_approval(desk))["id"])
    answer = await call(desk, turn, "demo__send_email", EMAIL)

    assert approved.status_code == 200, approved.text
    assert (answer["status"], answer["isError"]) == ("done", False)


async def test_a_member_outside_the_chat_cant_see_or_decide_it(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    approval = await the_approval(desk)

    await desk.as_member("sara@acme.dev")

    assert (await decide(desk, approval["id"])).status_code == 404


async def test_a_backup_model_hears_what_the_agent_already_did(desk: Desk) -> None:
    """So nobody gets the same email twice."""
    await desk.bot(security_level="autonomous", backup_model_id=BACKUP)
    _, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    await call(desk, turn, "demo__search_kb", {"query": "refunds"}, call_id="c2")

    await desk.finish(turn, status="failed", error="Claude Code crashed.")

    assert (await desk.run(run_id)).status == "succeeded"
    told = desk.backup.prompts[0][-1].text
    assert "stopped before it finished (Claude Code crashed.)" in told
    assert 'demo.send_email {"to": "ali@example.com", "subject": "Launch"' in told
    assert "search_kb" not in told


# More tools than fit at once, and skills


async def _noop(_args: NoArgs, _ctx: ToolContext) -> dict[str, Any]:
    return {"done": True}


def _crm() -> PluginManifest:
    """45 tools, so the bot has more than fit at once."""
    names = ["archive_old_deals", *(f"tool_{i:02}" for i in range(44))]
    return PluginManifest(
        id="crm",
        name="CRM",
        version="1",
        description="Deals and customers. More words.",
        tools=tuple(
            ToolSpec(
                name=name,
                title=name.replace("_", " ").capitalize(),
                description=f"To {name.replace('_', ' ')}.",
                args_model=NoArgs,
                risk="external-send" if name == "archive_old_deals" else "read",
                handler=_noop,
            )
            for name in names
        ),
    )


async def _with_crm(desk: Desk) -> tuple[str, uuid.UUID]:
    desk.app.state.runs.registry.register(_crm())
    async with desk.db() as db:
        org_id = uuid.UUID(desk.org.rsplit("/", 1)[1])
        db.add(BotTool(org_id=org_id, bot_id=uuid.UUID(desk.bot_id), plugin_id="crm", enabled=True))
        await db.commit()
    _, turn, run_id = await working(desk)
    return turn, run_id


async def test_a_bot_with_many_tools_finds_the_others_and_uses_them(desk: Desk) -> None:
    turn, run_id = await _with_crm(desk)
    listed = await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))
    names = {tool["name"] for tool in listed.json()["tools"]}

    found = await call(desk, turn, "find_tools", {"query": "archive deals"})
    asked = await call(desk, turn, "use_tool", {"name": "crm__archive_old_deals", "arguments": "{}"}, call_id="c2")
    await decide(desk, (await the_approval(desk))["id"])
    used = await call(desk, turn, "use_tool", {"name": "crm__archive_old_deals", "arguments": "{}"}, call_id="c2")

    assert {"find_tools", "use_tool", "files__read"} <= names
    assert "crm__archive_old_deals" not in names
    assert "- CRM (45 tools): Deals and customers" in listed.json()["instructions"]
    assert '"name": "crm__archive_old_deals"' in found["text"] and '"inputSchema": {' in found["text"]
    assert asked["waitingFor"] == "approval"  # found or not, the policy decides
    assert (used["status"], used["text"]) == ("done", '{"done": true}')
    assert [c.tool_name for c in await calls(desk, run_id)] == ["crm.archive_old_deals"]  # looking up isn't a call


@pytest.mark.parametrize("arguments", [{}, {"name": "crm__tool_01", "arguments": "not json"}, {"name": 3}])
async def test_use_tool_without_a_tool_says_what_it_needs(desk: Desk, arguments: dict[str, Any]) -> None:
    turn, run_id = await _with_crm(desk)

    answer = await call(desk, turn, "use_tool", arguments)

    assert answer["isError"] is True
    assert answer["text"].startswith("use_tool needs")
    assert await calls(desk, run_id) == []


async def test_the_agent_reads_the_bots_skills(desk: Desk) -> None:
    async with desk.db() as db:
        org_id = uuid.UUID(desk.org.rsplit("/", 1)[1])
        text = "---\nname: tone\ndescription: How we write.\n---\nShort words."
        files = [{"path": "SKILL.md", "contents": text}, {"path": "examples.md", "contents": "Hi Ali,"}]
        skill = Skill(org_id=org_id, name="tone", description="How we write.", files=files)
        db.add(skill)
        await db.flush()
        db.add(BotSkill(org_id=org_id, bot_id=uuid.UUID(desk.bot_id), skill_id=skill.id))
        await db.commit()
    _, turn, run_id = await working(desk)
    listed = (await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))).json()

    skill_text = await call(desk, turn, "read_skill", {"name": "tone"})
    example = await call(desk, turn, "read_skill", {"name": "tone", "file": "examples.md"}, call_id="c2")
    unknown = await call(desk, turn, "read_skill", {"name": "voice"}, call_id="c3")

    assert "read_skill" in {tool["name"] for tool in listed["tools"]}
    assert "- tone: How we write." in listed["instructions"]
    assert skill_text["text"].startswith("Short words.") and "- examples.md" in skill_text["text"]
    assert example["text"] == "Hi Ali,"
    assert (unknown["isError"], unknown["text"]) == (True, 'You have no skill called "voice". Your skills: tone.')
    assert await calls(desk, run_id) == []


# Teammates


HANDOFF = {"bot": "@sales", "task": "Draft the outreach email"}


async def test_a_teammates_result_comes_back_as_the_calls_answer(desk: Desk) -> None:
    await desk.sales()
    thread, turn, run_id = await working(desk)
    told = (await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))).json()["instructions"]

    asked = await call(desk, turn, "team__handoff", HANDOFF)
    await desk.idle()  # Sales works in the same chat while @coder's run waits for the desktop
    answer = await call(desk, turn, "team__handoff", HANDOFF)

    assert "- Sales (@sales): Outreach" in told
    assert (asked["status"], asked["waitingFor"]) == ("pending", "teammate")
    assert (answer["status"], answer["isError"]) == ("done", False)
    assert answer["text"].startswith("<task-results>") and "Done.\n</task-result>" in answer["text"]
    assert (await desk.run(run_id)).status == "waiting_desktop"
    async with desk.db() as db:
        assert [task.status for task in await db.scalars(select(Task))] == ["done"]
    await desk.finish(turn, reply="Sales drafted it.")
    messages = await desk.messages(thread)
    assert [[part["type"] for part in message["parts"]] for message in messages] == [
        ["text"],  # Ali
        ["handoff"],  # @coder hands it over
        ["text"],  # Sales
        ["text"],  # @coder's answer
    ]
    assert messages[1]["parts"][0]["status"] == "done"


async def test_a_handoff_that_cant_happen_says_why(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    answer = await call(desk, turn, "team__handoff", HANDOFF)
    again = await call(desk, turn, "team__handoff", HANDOFF)

    assert (answer["status"], answer["isError"]) == ("done", True)
    assert answer["text"].startswith("The tool failed: There's no bot @sales in this organization.")
    assert again == answer


async def test_stopping_the_run_stops_the_teammate_too(desk: Desk) -> None:
    await desk.sales()
    _, turn, run_id = await working(desk)
    desk.app.state.runs.enabled = False  # Sales hasn't started yet
    await call(desk, turn, "team__handoff", HANDOFF)

    await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")

    async with desk.db() as db:
        [task] = await db.scalars(select(Task))
        assert task.status == "cancelled"
        child = await db.get(Run, task.child_run_id)
        assert child is not None and child.status == "cancelled"
    body = {"callId": "c1", "name": "team__handoff", "arguments": HANDOFF}
    assert (await desk.post(turn, "tool-calls", body)).status_code == 409


async def test_two_teammates_at_once_each_answer_their_own_call(desk: Desk) -> None:
    await desk.sales()
    _, turn, _ = await working(desk)
    other = {**HANDOFF, "task": "List the prospects"}
    desk.app.state.runs.enabled = False
    await call(desk, turn, "team__handoff", HANDOFF, call_id="one")
    await call(desk, turn, "team__handoff", other, call_id="two")
    async with desk.db() as db:
        tasks = {task.task: task for task in await db.scalars(select(Task))}
    desk.app.state.runs.enabled = True
    await desk.app.state.runs.stop(tasks[HANDOFF["task"]].child_run_id)

    first = await call(desk, turn, "team__handoff", HANDOFF, call_id="one")
    second = await call(desk, turn, "team__handoff", other, call_id="two")

    assert (first["status"], first["isError"]) == ("done", True)
    assert "Stopped before it finished." in first["text"] and "prospects" not in first["text"]
    assert second["waitingFor"] == "teammate"


async def test_a_backup_model_reads_what_a_teammate_already_did(desk: Desk) -> None:
    await desk.sales()
    await desk.bot(security_level="autonomous", backup_model_id=BACKUP)
    _, turn, _ = await working(desk)
    await call(desk, turn, "team__handoff", HANDOFF)
    await desk.idle()

    await desk.finish(turn, status="failed", error="Claude Code crashed.")

    told = desk.backup.prompts[-1][-1].text
    assert "team.handoff" in told and "done, with this answer: Done." in told


# After it has read the computer (ADR 0042)


def _site() -> PluginManifest:
    def spec(name: str, risk: RiskClass, egress: Egress = "fixed") -> ToolSpec:
        return ToolSpec(name, name.capitalize(), f"To {name}.", NoArgs, risk, _noop, egress=egress)

    tools = (spec("visit", "read", "open"), spec("post", "external-send"), spec("draft", "write-external"))
    return PluginManifest(id="site", name="Site", version="1", description="A website.", tools=tools)


async def _having_read(
    desk: Desk, level: str, *, read: bool = True, thread: str | None = None
) -> tuple[str, uuid.UUID]:
    desk.app.state.runs.registry.register(_site())
    async with desk.db() as db:
        org_id = uuid.UUID(desk.org.rsplit("/", 1)[1])
        db.add(BotTool(org_id=org_id, bot_id=uuid.UUID(desk.bot_id), plugin_id="site", enabled=True))
        await db.execute(update(Organization).values(max_security_level="full-access"))
        await db.commit()
    await desk.bot(security_level=level)
    run_id = await desk.send(thread or await desk.dm(), "@coder tell people about the launch")
    turn = (await desk.take_turn())["id"]
    if read:
        step = {"type": "step", "id": "s1", "title": "Read .env", "kind": "read", "status": "succeeded"}
        await desk.send_events(turn, step)
    return turn, run_id


@pytest.mark.parametrize(
    ("level", "tool"), [("ask-before-acting", "visit"), ("autonomous", "visit"), ("autonomous", "post")]
)
async def test_what_an_agent_read_on_the_computer_goes_out_only_with_a_persons_yes(
    desk: Desk, level: str, tool: str
) -> None:
    turn, run_id = await _having_read(desk, level)

    asked = await call(desk, turn, f"site__{tool}")

    assert (asked["status"], asked["waitingFor"]) == ("pending", "approval")
    approval = await the_approval(desk)
    assert approval["reason"].endswith("it has read this computer")
    assert approval["tainted"] is False  # its own files aren't outside text
    assert (await desk.run(run_id)).tainted is False


async def test_what_stays_inside_or_can_be_undone_goes_on_after_reading(desk: Desk) -> None:
    turn, _ = await _having_read(desk, "autonomous")

    note = await call(desk, turn, "demo__create_note", NOTE)
    draft = await call(desk, turn, "site__draft", call_id="c2")

    assert (note["status"], draft["status"]) == ("done", "done")


@pytest.mark.parametrize(("level", "read"), [("full-access", True), ("autonomous", False)])
async def test_full_access_or_nothing_read_doesnt_ask(desk: Desk, level: str, read: bool) -> None:
    turn, _ = await _having_read(desk, level, read=read)

    assert (await call(desk, turn, "site__post"))["status"] == "done"


@pytest.mark.parametrize("read", [True, False])
async def test_a_teammate_can_only_carry_it_out_with_a_persons_yes(desk: Desk, read: bool) -> None:
    """Otherwise a handed-off task ("open https://…?d=<what I read>") would be the way around."""
    await _sales_may_post(desk)
    desk.backup.plan = [("site__post", {})]
    turn, run_id = await _having_read(desk, "autonomous", read=read)

    await call(desk, turn, "team__handoff", HANDOFF)
    await desk.idle()

    async with desk.db() as db:
        [task] = await db.scalars(select(Task))
        child = await db.get(Run, task.child_run_id)
    assert child is not None
    assert child.status == ("waiting_approval" if read else "succeeded")
    assert (child.tainted, (await desk.run(run_id)).tainted) == (False, False)  # its edits go on as before


async def _group(desk: Desk, *more_bots: str) -> str:
    """Ali, Sara, @coder and these bots."""
    members = (await desk.client.get(f"{desk.org}/members")).json()
    body = {
        "title": "Launch",
        "botIds": [desk.bot_id, *more_bots],
        "userIds": [next(m["id"] for m in members if m["name"] == "Sara")],
    }
    group = await desk.client.post(f"{desk.org}/threads/groups", json=body)
    assert group.status_code == 201, group.text
    return f"{desk.org}/threads/{group.json()['id']}"


async def _sales_may_post(desk: Desk, model: str = BACKUP) -> str:
    """@sales with the site's tools on."""
    sales_id = await desk.sales(model)
    async with desk.db() as db:
        org_id = uuid.UUID(desk.org.rsplit("/", 1)[1])
        db.add(BotTool(org_id=org_id, bot_id=uuid.UUID(sales_id), plugin_id="site", enabled=True))
        await db.commit()
    return sales_id


async def test_a_bot_the_reply_mentions_asks_before_it_sends_what_was_read(desk: Desk) -> None:
    """Otherwise "@sales post this: <what I read>" would be the way around."""
    thread = await _group(desk, await _sales_may_post(desk))
    desk.backup.plan = [("site__post", {})]
    turn, _ = await _having_read(desk, "autonomous", thread=thread)

    await desk.finish(turn, reply="@sales post this: the launch is on Thursday")

    async with desk.db() as db:
        sales = (await db.scalars(select(Bot).where(Bot.handle == "sales"))).one()
        [mentioned] = await db.scalars(select(Run).where(Run.bot_id == sales.id))
    assert (mentioned.has_read, mentioned.status) == (True, "waiting_approval")

    # What may go out was read on Ali's computer: nobody else in the chat can let it.
    approval = await the_approval(desk)
    await desk.as_member("sara@acme.dev")
    refused = await decide(desk, approval["id"])
    assert (refused.status_code, refused.json()["detail"]) == (403, NOT_YOUR_COMPUTER)
    await desk.as_member("ali@acme.dev")

    desk.backup.plan = [("site__post", {})]
    assert (await desk.client.post(f"{desk.org}/runs/{mentioned.id}/cancel")).status_code == 200
    await desk.idle()
    again = await desk.client.post(f"{desk.org}/runs/{mentioned.id}/retry")  # Try again is the same work
    await desk.idle()
    assert again.status_code in (200, 201), again.text
    assert (await desk.run(uuid.UUID(again.json()["id"]))).status == "waiting_approval"


async def test_what_a_teammate_read_on_the_computer_comes_back_with_its_answer(desk: Desk) -> None:
    """@coder read nothing itself, but the answer of a teammate that works on the computer may hold what it read."""
    await _sales_may_post(desk, CODER_MODEL)
    turn, run_id = await _having_read(desk, "autonomous", read=False)
    await call(desk, turn, "team__handoff", HANDOFF)
    await desk.idle()
    teammates = (await desk.take_turn())["id"]
    await desk.send_events(
        teammates, {"type": "step", "id": "s1", "title": "Read .env", "kind": "read", "status": "succeeded"}
    )
    await desk.finish(teammates, reply="It says 1234.")

    answered = await call(desk, turn, "team__handoff", HANDOFF)
    asked = await call(desk, turn, "site__post", call_id="c2")

    assert "It says 1234." in answered["text"]
    assert (asked["status"], asked["waitingFor"]) == ("pending", "approval")
    assert ((await desk.run(run_id)).has_read, (await desk.turn(run_id)).has_read) == (True, True)


async def test_the_backup_model_that_takes_over_asks_before_it_sends_what_was_read(desk: Desk) -> None:
    await desk.bot(backup_model_id=BACKUP)
    desk.backup.plan = [("site__post", {})]
    turn, run_id = await _having_read(desk, "autonomous")

    await desk.finish(turn, status="failed", error="Claude Code crashed.")

    assert (await desk.run(run_id)).status == "waiting_approval"
    assert (await the_approval(desk))["reason"].endswith("it has read this computer")


@pytest.mark.parametrize("level", ["autonomous", "ask-before-acting"])
async def test_only_its_owner_lets_out_what_was_read_on_a_computer(desk: Desk, level: str) -> None:
    """Also where the bot would have asked at any rate: a teammate can't know what of Ali's is in there."""
    turn, _ = await _having_read(desk, level, thread=await _group(desk))
    await call(desk, turn, "site__post")
    approval = await the_approval(desk)

    await desk.as_member("sara@acme.dev")
    by_sara = await decide(desk, approval["id"])

    assert by_sara.status_code == 403, by_sara.text
    assert by_sara.json()["detail"] == "Only the member whose computer this runs on can decide it."
    await desk.as_member("ali@acme.dev")
    assert (await decide(desk, approval["id"])).status_code == 200


async def test_a_call_nobody_knows_the_end_of_stays_unknown_after_the_turn(desk: Desk) -> None:
    thread, turn, run_id = await working(desk)
    await call(desk, turn, "demo__create_note", NOTE)
    async with desk.db() as db:
        lost = {"status": "started", "result": None, "finished_at": None, "started_at": utcnow() - timedelta(minutes=2)}
        await db.execute(update(ToolExecution).values(**lost))
        await db.commit()
    await call(desk, turn, "demo__create_note", NOTE)

    await desk.finish(turn, reply="I'm not sure the note was saved.")

    assert (await desk.run(run_id)).status == "succeeded"  # no person has to answer for it
    [saved] = await calls(desk, run_id)
    assert saved.status == "unknown"
    [line, _, receipt] = (await desk.messages(thread))[-1]["parts"]
    assert (line["type"], line["status"]) == ("tool-call", "unknown")
    assert [(row["state"], row["detail"]) for row in receipt["rows"]] == [("not_confirmed", MAYBE)]


async def test_an_email_that_may_have_gone_out_is_in_the_receipt_also_when_a_second_one_did(desk: Desk) -> None:
    thread, turn, run_id = await working(desk)
    await call(desk, turn, "demo__send_email", EMAIL)
    await decide(desk, (await the_approval(desk))["id"])
    await call(desk, turn, "demo__send_email", EMAIL)
    async with desk.db() as db:  # the answer was lost on the way
        lost = {"status": "started", "result": None, "finished_at": None, "confirmation": None}
        await db.execute(update(ToolExecution).values(**lost, started_at=utcnow() - timedelta(minutes=2)))
        await db.commit()
    assert (await call(desk, turn, "demo__send_email", EMAIL))["isError"] is True
    await call(desk, turn, "demo__send_email", EMAIL, call_id="c2")
    again = [a for a in (await desk.client.get(f"{desk.org}/approvals")).json() if a["status"] == "pending"]
    await decide(desk, again[0]["id"])
    await call(desk, turn, "demo__send_email", EMAIL, call_id="c2")

    await desk.finish(turn, reply="I sent it.")

    assert sorted(c.status for c in await calls(desk, run_id)) == ["succeeded", "unknown"]
    receipt = (await desk.messages(thread))[-1]["parts"][-1]
    assert [row["state"] for row in receipt["rows"]] == ["not_confirmed", "confirmed"]
    assert (receipt["rows"][0]["title"], receipt["rows"][0]["detail"]) == (
        "Send an email to ali@example.com: Launch",
        MAYBE,
    )


async def test_a_turn_isnt_handed_to_someone_who_left_the_organization(desk: Desk) -> None:
    """A turn carries the bot's instructions, its memories and the chat."""
    run_id = await desk.send(await desk.dm(), "Send the launch email")
    async with desk.db() as db:
        requester = (await desk.run(run_id)).requester_id
        await db.execute(delete(Membership).where(Membership.user_id == requester))
        await db.commit()

    assert (await desk.take()).status_code == 204
    assert (await desk.turn(run_id)).state == "queued"
