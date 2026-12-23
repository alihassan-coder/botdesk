"""Use another model, for a turn that waits (ADR 0040): the same agent with another model goes on in its session,
another agent or an API model hears what was done, and only whoever asked may choose."""

from datetime import UTC, datetime

import pytest

from tests.conftest import FakeProviders
from tests.local_agents.conftest import BACKUP, Desk
from tests.local_agents.desktops import agent, report
from tests.local_agents.test_local_tools import outbox
from tests.local_agents.waiting import (
    EDIT,
    HOUR,
    MINUTE,
    SEND,
    SESSION,
    answer,
    app_closed,
    cron,
    out_of_plan,
    view,
    working,
)

CODEX = agent("codex", name="Codex", models=[("default", "Default")])


async def _switch(desk: Desk, run_id: object, model_id: str) -> int:
    answered = await desk.client.post(f"{desk.org}/runs/{run_id}/local-turn/switch", json={"modelId": model_id})
    await desk.idle()
    return answered.status_code


async def test_an_api_model_does_the_rest_and_hears_what_was_done(desk: Desk, providers: FakeProviders) -> None:
    providers.answer("api.openai.com", {"data": [{"id": "gpt-backup", "object": "model"}]})
    await desk.bot(security_level="autonomous")
    thread, turn, run_id = await working(desk, SESSION, EDIT)
    await desk.post(turn["id"], "tool-calls", SEND)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    key = {"apiKey": "test-openai-key-not-real-1234"}
    connected = await desk.client.put(f"{desk.org}/providers/openai", json=key)
    assert connected.status_code < 300, connected.text

    assert await _switch(desk, run_id, BACKUP) == 200

    assert (await desk.run(run_id)).status == "succeeded"
    told = desk.backup.prompts[0][-1].text
    assert "- Edited app.py: done" in told and "demo.send_email" in told
    assert "another model was chosen" in told
    parts = (await desk.messages(thread))[-1]["parts"]
    assert [part["text"] for part in parts if part["type"] == "text"] == ["Done."]
    assert len(outbox(desk)) == 1
    await cron(desk, later=2 * HOUR)
    assert (await desk.take(running=[])).status_code == 204


async def test_a_model_without_a_key_is_refused_and_the_turn_goes_on_waiting(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, SESSION)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    assert await _switch(desk, run_id, "anthropic:claude-sonnet") == 400

    assert (await view(desk, thread))["waitingReason"] == "limit"


async def test_another_model_of_the_same_agent_goes_on_in_its_session(desk: Desk) -> None:
    _, turn, run_id = await working(desk, SESSION, EDIT)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)

    assert await _switch(desk, run_id, "desktop:claude-code/default") == 200

    again = await desk.take_turn(running=[])
    assert (again["model"], again["resumeSessionId"], again["continues"]) == ("default", "session-1", True)


async def test_another_agent_starts_anew_with_the_chat_and_what_was_done(desk: Desk) -> None:
    await desk.bot(security_level="autonomous")
    _, turn, run_id = await working(desk, SESSION, EDIT)
    await desk.post(turn["id"], "tool-calls", SEND)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    assert await _switch(desk, run_id, "desktop:codex/default") == 400  # none of his computers has it ready
    await report(desk.client, desk.token, agent(), CODEX)

    assert await _switch(desk, run_id, "desktop:codex/default") == 200

    again = await desk.take_turn(running=[])
    assert (again["agent"], again["resumeSessionId"], again["continues"]) == ("codex", None, False)
    assert "Fix the failing test" in again["prompt"]
    assert "- Edited app.py: done" in again["prompt"] and "Claude Code was waiting" in again["prompt"]
    # It makes the call its predecessor made: from the record.
    told = (await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c9"})).json()
    assert "it wasn't made again" in told["text"] and len(outbox(desk)) == 1


async def test_another_agent_hears_of_a_call_botdesk_still_makes(desk: Desk) -> None:
    """Approved while nobody was there to make it, and then given to another agent: it's made, once, and the new
    agent knows."""
    await report(desk.client, desk.token, agent(), CODEX)
    _, turn, run_id = await working(desk, SESSION)
    await desk.post(turn["id"], "tool-calls", SEND)
    await out_of_plan(desk, turn["id"], datetime.now(UTC) + HOUR)
    runs = desk.app.state.runs
    runs.enabled = False  # the job that makes it doesn't come through
    await answer(desk)
    runs.enabled = True
    assert outbox(desk) == []

    assert await _switch(desk, run_id, "desktop:codex/default") == 200

    again = await desk.take_turn(running=[])
    [line] = [line for line in again["prompt"].splitlines() if "demo.send_email" in line]
    assert line.endswith(": approved; BotDesk makes it, so don't make it yourself")
    told = (await desk.post(turn["id"], "tool-calls", {**SEND, "callId": "c9"})).json()
    assert "it wasn't made again" in told["text"] and len(outbox(desk)) == 1


@pytest.mark.parametrize("model_id", ["desktop:claude-code/default", "desktop:codex/default"])
async def test_what_a_cut_off_agent_may_have_read_isnt_forgotten(desk: Desk, model_id: str) -> None:
    """Its last steps may never have reached us (ADR 0042): what could carry them out asks first."""
    await desk.bot(security_level="autonomous")
    await report(desk.client, desk.token, agent(), CODEX)
    _, turn, run_id = await working(desk, SESSION)
    await app_closed(desk, run_id, ago=20 * MINUTE)
    await cron(desk)

    assert await _switch(desk, run_id, model_id) == 200

    await desk.take_turn(running=[])
    sent = (await desk.post(turn["id"], "tool-calls", SEND)).json()
    assert (sent["status"], sent["waitingFor"], outbox(desk)) == ("pending", "approval", [])
    assert (await desk.run(run_id)).has_read


async def test_a_turn_at_work_cant_be_given_away(desk: Desk) -> None:
    _, _, run_id = await working(desk, SESSION)

    assert await _switch(desk, run_id, "desktop:claude-code/default") == 409


async def test_someone_else_cant_choose(desk: Desk) -> None:
    group = await desk.client.post(f"{desk.org}/threads/groups", json={"title": "Launch", "botIds": [desk.bot_id]})
    run_id = await desk.send(f"{desk.org}/threads/{group.json()['id']}", "@coder fix it")
    members = (await desk.client.get(f"{desk.org}/members")).json()
    sara = next(member for member in members if member["email"] != "ali@acme.dev")
    path = f"{desk.org}/threads/{group.json()['id']}/participants"
    assert (await desk.client.post(path, json={"userIds": [sara["id"]], "botIds": []})).status_code == 200
    await desk.as_member(sara["email"])

    assert await _switch(desk, run_id, "desktop:claude-code/default") == 403
