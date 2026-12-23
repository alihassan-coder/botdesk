"""A run whose bot works through a local agent (ADR 0033): its model step becomes a local turn on the
requester's desktop, the run waits (`waiting_desktop`) while the desktop app works on it, the agent's words
and steps stream to the chat, and finishing the turn saves the reply. No desktop that can: the backup model
answers, or the run fails saying why."""

import uuid
from datetime import UTC, datetime
from typing import Any

from src.runtime.memory import MemoryScope, NoMemory
from src.runtime.prompt import MEMORIES_INTRO
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.desktops import agent, report

CLOSING = (
    "You are @coder, a bot in BotDesk, working in this folder on the member's computer. Answer the last "
    "message. Your final message is posted in the chat as your reply."
)


async def test_a_run_hands_its_model_step_to_the_requesters_desktop_and_waits(desk: Desk) -> None:
    thread = await desk.dm()

    run_id = await desk.send(thread, "Fix the failing test")

    assert (await desk.run(run_id)).status == "waiting_desktop"
    turn = await desk.take_turn()
    assert {k: turn[k] for k in ("runId", "agent", "model", "resumeSessionId", "securityLevel")} == {
        "runId": str(run_id),
        "agent": "claude-code",
        "model": "sonnet",
        "resumeSessionId": None,
        "securityLevel": "ask-before-acting",
    }
    assert "\n\nYou fix bugs.\n\n" in turn["instructions"]
    assert turn["bot"]["handle"] == "coder" and turn["maxSeconds"] == 3600
    assert turn["prompt"] == "[Ali] Fix the failing test\n\n" + CLOSING
    assert (await desk.take()).status_code == 204  # nothing else waits
    updates = await desk.events(run_id, "local_turn_updated", "run_waiting_desktop")
    assert [(kind, data.get("turn", {}).get("state")) for kind, data in updates] == [
        ("local_turn_updated", "queued"),
        ("run_waiting_desktop", None),
        ("local_turn_updated", "working"),
    ]
    shown = updates[0][1]["turn"]
    assert (shown["desktopName"], shown["agentName"], shown["model"]) == ("Ali's PC", "Claude Code", "sonnet")
    assert (shown["startedAt"], updates[2][1]["turn"]["startedAt"] is not None) == (None, True)
    # A chat opened now sees what the run waits for.
    [waiting] = (await desk.client.get(f"{thread}/runs", params={"active": "true"})).json()["runs"]
    assert set(waiting["localTurn"]) == {
        "id",
        "state",
        "desktopId",
        "desktopName",
        "agent",
        "agentName",
        "model",
        "detail",
        "startedAt",
        "plan",
        "requesterId",
        "waitingReason",
        "waitingSince",
        "resumeAt",
        "limitsUsed",
    }
    assert (waiting["status"], waiting["localTurn"]["state"], waiting["localTurn"]["desktopName"]) == (
        "waiting_desktop",
        "working",
        "Ali's PC",
    )
    assert waiting["localTurn"]["startedAt"] is not None


async def test_the_agents_words_and_steps_stream_to_the_chat_and_finishing_saves_the_reply(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    step = {"type": "step", "id": "toolu_01", "title": "Run npm test", "kind": "execute", "tool": "Bash"}

    streamed = await desk.send_events(
        turn["id"],
        {"type": "status", "text": "Reading files…"},
        {"type": "text", "text": "I found "},
        {"type": "text", "text": "the bug."},
        {**step, "status": "running"},
        {**step, "status": "succeeded", "detail": "3 passed"},
    )
    assert streamed.status_code == 200, streamed.text
    assert streamed.json() == {"stop": False}
    assert (await desk.send_events(turn["id"])).json() == {"stop": False}  # a heartbeat
    reply_id = str((await desk.turn(run_id)).reply_message_id)
    deltas = await desk.events(run_id, "message_delta")
    assert [data for _, data in deltas] == [{"messageId": reply_id, "botId": desk.bot_id, "text": "I found the bug."}]
    tools = await desk.events(run_id, "tool_started", "tool_finished")
    assert [(kind, data["tool"]) for kind, data in tools] == [
        ("tool_started", "local.claude-code.Bash"),
        ("tool_finished", "local.claude-code.Bash"),
    ]
    assert tools[1][1]["status"] == "succeeded"
    details = [data["turn"]["detail"] for _, data in await desk.events(run_id, "local_turn_updated")]
    assert "Reading files…" in details

    usage = {"inputTokens": 1200, "outputTokens": 300}
    finished = await desk.finish(turn["id"], reply="Fixed it: the test had a typo.", sessionId="sess-1", usage=usage)

    assert finished.status_code == 204, finished.text
    assert (await desk.run(run_id)).status == "succeeded"
    reply = (await desk.messages(thread))[-1]
    assert reply["id"] == reply_id
    assert reply["parts"][-1] == {"type": "text", "text": "Fixed it: the test had a typo."}
    assert any(p.get("tool") == "local.claude-code.Bash" for p in reply["parts"])  # the step's line
    [used] = await desk.usage()
    assert (used.provider, used.model_id, used.input_tokens, used.output_tokens) == (
        "desktop",
        "desktop:claude-code/sonnet",
        1200,
        300,
    )
    assert (float(used.cost_usd or 0), used.estimated) == (0.0, True)
    assert (await desk.finish(turn["id"], reply="Again")).status_code == 204  # a repeat changes nothing
    assert (await desk.send_events(turn["id"], {"type": "text", "text": "late"})).status_code == 409


async def test_the_next_message_continues_the_agents_session_with_only_what_is_new(desk: Desk) -> None:
    thread = await desk.dm()
    await desk.send(thread, "Fix the login bug")
    first = await desk.take_turn()
    await desk.finish(first["id"], reply="Fixed it in auth.ts.", sessionId="sess-1")

    await desk.send(thread, "Thanks. Now add a test.")
    second = await desk.take_turn()

    assert second["resumeSessionId"] == "sess-1"
    assert second["prompt"] == "[@coder] Fixed it in auth.ts.\n\n[Ali] Thanks. Now add a test.\n\n" + CLOSING


async def test_without_a_ready_desktop_the_backup_answers_or_the_run_fails_saying_why(desk: Desk) -> None:
    await report(desk.client, desk.token, agent(status="signed_out"))  # Claude Code isn't ready on Ali's PC
    thread = await desk.dm()

    run_id = await desk.send(thread, "Fix the failing test")

    failed = await desk.run(run_id)
    assert (failed.status, failed.error_code) == ("failed", "local_agent_unavailable")
    assert failed.error == (
        "@coder works through Claude Code on the computer of whoever asks, and Ali has no BotDesk desktop app "
        "with Claude Code ready. Set a backup model in the bot's settings to cover this."
    )
    assert await desk.turns() == []

    await desk.bot(backup_model_id=BACKUP)
    answered = await desk.send(thread, "Fix the failing test")
    assert (await desk.run(answered)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Done."


async def test_a_backup_without_a_key_is_answered_by_the_stand_in_model(desk: Desk) -> None:
    """The backup is an ordinary model: with no key for its provider, the server's stand-in answers."""
    desk.app.state.runs.model_for = desk.real_models
    await desk.bot(backup_model_id="groq:llama-3.3-70b-versatile")
    await report(desk.client, desk.token, agent(status="not_installed"))
    thread = await desk.dm()

    run_id = await desk.send(thread, "Hello")

    assert (await desk.run(run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"]


async def test_a_failed_turn_hands_the_run_to_the_backup_or_fails_it(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()

    await desk.finish(turn["id"], status="failed", reply="", error="Claude Code crashed.")

    assert ((await desk.run(run_id)).status, (await desk.run(run_id)).error) == ("failed", "Claude Code crashed.")

    await desk.bot(backup_model_id=BACKUP)
    again = await desk.send(thread, "Try once more")
    retry = await desk.take_turn()
    await desk.finish(retry["id"], status="failed", reply="", error="Claude Code crashed.")
    assert (await desk.run(again)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "Done."


async def test_stopping_the_run_cancels_its_turn_and_the_app_is_told_to_stop(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()

    stopped = await desk.client.post(f"{desk.org}/runs/{run_id}/cancel")
    await desk.idle()

    assert stopped.status_code == 200, stopped.text
    assert (await desk.run(run_id)).status == "cancelled"
    assert (await desk.turn(run_id)).state == "cancelled"
    assert (await desk.send_events(turn["id"], {"type": "text", "text": "more"})).json() == {"stop": True}
    assert (await desk.send_events(turn["id"])).status_code == 409  # told once; then it isn't working any more
    assert (await desk.finish(turn["id"], status="cancelled")).status_code == 204


async def test_a_turn_of_another_desktop_or_not_taken_yet_is_refused(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn_id = str((await desk.turn(run_id)).id)
    _, others = await _other_desktop(desk)

    assert (await desk.send_events(turn_id)).status_code == 409  # queued: not taken yet
    assert (await desk.take(others)).status_code == 204  # not its turn
    elsewhere = await desk.client.post(
        f"/api/v1/desktop/turns/{turn_id}/events", json={"events": []}, headers=_auth(others)
    )
    assert elsewhere.status_code == 404
    unknown = await desk.post(str(uuid.uuid4()), "finish", {"status": "succeeded"})
    assert unknown.status_code == 404


async def test_someone_elses_run_never_goes_to_alis_desktop(desk: Desk) -> None:
    await desk.as_member("sara@acme.dev")
    thread = await desk.dm()

    run_id = await desk.send(thread, "Fix the failing test")

    failed = await desk.run(run_id)
    assert (failed.status, failed.error_code) == ("failed", "local_agent_unavailable")
    assert failed.error is not None and "Sara has no BotDesk desktop app with Claude Code ready" in failed.error
    assert (await desk.take()).status_code == 204


async def test_unlinking_the_desktop_fails_the_turn_it_was_working_on(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    await desk.take_turn()

    assert (await desk.client.delete(f"/api/v1/desktops/{desk.desktop['id']}")).status_code == 204
    await desk.idle()

    assert (await desk.turn(run_id)).state == "failed"
    failed = await desk.run(run_id)
    assert (failed.status, failed.error) == ("failed", "Ali's PC was unlinked.")


async def _other_desktop(desk: Desk) -> tuple[dict[str, object], str]:
    from tests.local_agents.desktops import ready_desktop

    return await ready_desktop(desk.client, "Work laptop")


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_a_turn_keeps_its_first_200_steps_and_only_announces_the_rest(desk: Desk) -> None:
    from sqlalchemy import func, select

    from src.models import ToolExecution

    thread = await desk.dm()
    run_id = await desk.send(thread, "Refactor everything")
    turn = await desk.take_turn()

    def step(n: int) -> dict[str, str]:
        return {"type": "step", "id": f"s{n}", "title": f"Read file {n}", "kind": "read", "status": "running"}

    assert (await desk.send_events(turn["id"], *(step(n) for n in range(200)))).status_code == 200
    assert (await desk.send_events(turn["id"], step(200), {**step(200), "status": "succeeded"})).status_code == 200

    async with desk.db() as db:
        kept = await db.scalar(select(func.count()).where(ToolExecution.run_id == run_id))
    assert kept == 200
    assert len(await desk.events(run_id, "tool_started")) == 201
    assert len(await desk.events(run_id, "tool_finished")) == 1


class _Remembers(NoMemory):
    async def recall(self, scope: MemoryScope, query: str) -> list[str]:
        return [f"Ali likes short answers (asked: {query})"]


async def test_the_agent_knows_what_the_bot_remembers_and_what_day_it_is(desk: Desk) -> None:
    desk.app.state.runs.memory = _Remembers()

    await desk.send(await desk.dm(), "Fix the failing test")
    told = (await desk.take_turn())["instructions"]

    assert told.startswith("You are Coder (@coder), a bot on a team in BotDesk, working for Ali.")
    assert f"{MEMORIES_INTRO}\n- Ali likes short answers (asked: Fix the failing test)" in told
    assert f"{datetime.now(UTC).year}" in told.splitlines()[-1]


def _plan(*steps: tuple[str, str]) -> dict[str, Any]:
    return {"type": "plan", "steps": [{"text": text, "status": status} for text, status in steps]}


async def test_the_agents_plan_shows_live_and_stays_in_the_reply(desk: Desk) -> None:
    thread = await desk.dm()
    run_id = await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()
    first = _plan(("Read the  test", "in_progress"), ("Fix it", "pending"))
    last = _plan(("Read the test", "completed"), ("Fix it", "in_progress"), (" ", "pending"))

    for event in (first, first, last):  # the app may send the same plan again
        assert (await desk.send_events(turn["id"], event)).status_code == 200
    await desk.finish(turn["id"], reply="Fixed.")

    shown = [data for _, data in await desk.events(run_id, "plan_updated")]
    assert [[item["label"] for item in data["part"]["items"]] for data in shown] == [["Read the test", "Fix it"]] * 2
    reply = (await desk.messages(thread))[-1]
    assert shown[0]["messageId"] == reply["id"]
    checklist = {
        "type": "work-log",
        "title": "Plan",
        "items": [
            {"label": "Read the test", "done": True, "active": False},
            {"label": "Fix it", "done": False, "active": True},
        ],
    }
    assert shown[1]["part"] == checklist
    assert [part["type"] for part in reply["parts"]] == ["work-log", "text"]
    assert reply["parts"][0] == checklist


async def test_a_plan_with_no_steps_clears_it(desk: Desk) -> None:
    thread = await desk.dm()
    await desk.send(thread, "Fix the failing test")
    turn = await desk.take_turn()

    await desk.send_events(turn["id"], _plan(("Read the test", "pending")), _plan())
    await desk.finish(turn["id"], reply="Fixed.")

    assert [part["type"] for part in (await desk.messages(thread))[-1]["parts"]] == ["text"]


async def test_an_agents_session_is_refused_from_an_app_that_never_gets_a_turn_back(desk: Desk) -> None:
    """An app whose `session` event was accepted closes without ending its turn, counting on getting it back
    (ADR 0040). One that doesn't say which turns it has gets each once, so it must end its turn itself."""
    await desk.send(await desk.dm(), "Fix the failing test")
    turn = await desk.take_turn()

    said = await desk.send_events(turn["id"], {"type": "session", "id": "sess-1"})

    assert said.status_code == 422
