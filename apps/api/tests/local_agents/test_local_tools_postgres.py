"""A local agent's calls to BotDesk's tools on real Postgres (ADR 0036), where asks really run side by side:
one call runs once however many ask, a waiting ask wakes on the decision, and a teammate works in the chat
while the agent waits for its answer."""

import asyncio
import json
import time
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models import Bot, LocalTurn, Run, RunEvent, Task, ToolExecution
from tests.conftest import Postgres, sign_up
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop
from tests.runs.test_runs_postgres import _send, _wait_for_status, use_model
from tests.support.models import PlannedModel

EMAIL = {"to": "ali@example.com", "subject": "Launch", "body": "We launch on Friday."}
HANDOFF = {"bot": "@sales", "task": "Draft the outreach email"}


class Turn:
    """@coder's turn on Ali's PC, taken and being worked on."""

    def __init__(self, pg: Postgres, org: str, token: str, turn_id: str, run_id: str) -> None:
        self.pg, self.org, self.token, self.id, self.run_id = pg, org, token, turn_id, run_id

    async def call(self, name: str, arguments: dict[str, Any], *, call_id: str = "c1", wait: int = 0) -> dict[str, Any]:
        response = await self.post("tool-calls", {"callId": call_id, "name": name, "arguments": arguments}, wait=wait)
        assert response.status_code == 200, response.text
        answer: dict[str, Any] = response.json()
        return answer

    async def post(self, path: str, body: dict[str, Any], **params: Any) -> Any:
        url = f"{DESKTOP}/turns/{self.id}/{path}"
        return await self.pg.client.post(url, json=body, params=params, headers=bearer(self.token))

    async def pending_approval(self) -> str:
        for _ in range(100):
            waiting = (await self.pg.client.get(f"{self.org}/approvals", params={"status": "pending"})).json()
            if waiting:
                return str(waiting[0]["id"])
            await asyncio.sleep(0.05)
        raise AssertionError("Nobody was asked")


async def _turn(pg: Postgres, *, level: str) -> Turn:
    use_model(pg, PlannedModel())  # Sales answers with it
    me = await sign_up(pg.client, name="Ali", email="ali@acme.dev")
    org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
    body = {"name": "Coder", "modelId": "desktop:claude-code/sonnet", "securityLevel": level}
    bot = (await pg.client.post(f"{org}/bots", json=body)).json()
    assert (await pg.client.post(f"{org}/bots", json={"name": "Sales", "role": "Outreach"})).status_code == 201
    async with pg.runs.sessionmaker() as db:  # not the desktop, which a bot with no model of its own gets too
        await db.execute(update(Bot).where(Bot.handle == "sales").values(model_id="openai:gpt-backup"))
        await db.commit()
    thread = (await pg.client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
    _, token = await ready_desktop(pg.client)
    run_id = await _send(pg.client, f"{org}/threads/{thread['id']}", "Tell people about the launch")
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    params = {"wait": 10, "running": ""}
    taken = await pg.client.get(f"{DESKTOP}/turns/next", params=params, headers=bearer(token))
    assert taken.status_code == 200, taken.text
    return Turn(pg, org, token, taken.json()["id"], run_id)


async def test_asks_at_the_same_moment_run_a_call_once(pg: Postgres) -> None:
    turn = await _turn(pg, level="autonomous")

    answers = await asyncio.gather(*(turn.call("demo__send_email", EMAIL, wait=20) for _ in range(5)))

    assert {answer["status"] for answer in answers} == {"done"}
    assert all(json.loads(answer["text"])["sent"] is True for answer in answers)
    async with pg.runs.sessionmaker() as db:
        assert [call.status for call in await db.scalars(select(ToolExecution))] == ["succeeded"]
        assert len(list(await db.scalars(select(RunEvent).where(RunEvent.kind == "tool_started")))) == 1


async def test_a_waiting_call_wakes_on_the_decision_and_runs_once(pg: Postgres) -> None:
    turn = await _turn(pg, level="ask-before-acting")
    waiting = [asyncio.create_task(turn.call("demo__send_email", EMAIL, wait=25)) for _ in range(2)]
    approval_id = await turn.pending_approval()

    decided = time.monotonic()
    body = {"decision": "approve"}
    assert (await pg.client.post(f"{turn.org}/approvals/{approval_id}/decide", json=body)).status_code == 200
    answers = await asyncio.wait_for(asyncio.gather(*waiting), 20)

    assert time.monotonic() - decided < 5  # woken, not found by the next look
    assert [answer["status"] for answer in answers] == ["done", "done"]
    assert json.loads(answers[0]["text"]) == json.loads(answers[1]["text"])  # JSONB keeps no order of keys
    async with pg.runs.sessionmaker() as db:
        [execution] = await db.scalars(select(ToolExecution))
        run = await db.get(Run, execution.run_id)
    assert execution.status == "succeeded"
    assert run is not None and run.status == "waiting_desktop"  # deciding never resumes the run


async def test_a_teammate_answers_while_the_agent_waits(pg: Postgres) -> None:
    turn = await _turn(pg, level="autonomous")

    answer = await turn.call("team__handoff", HANDOFF, wait=25)

    assert (answer["status"], answer["isError"]) == ("done", False), answer
    assert answer["text"].startswith("<task-results>")
    async with pg.runs.sessionmaker() as db:
        [task] = await db.scalars(select(Task))
    assert task.status == "done"
    finished = await turn.post("finish", {"status": "succeeded", "reply": "Sales drafted it."})
    assert finished.status_code == 204, finished.text
    await _wait_for_status(pg.client, turn.org, turn.run_id, "succeeded")


async def test_the_same_handoff_asked_twice_at_once_is_one_task(pg: Postgres) -> None:
    turn = await _turn(pg, level="autonomous")

    await asyncio.gather(*(turn.call("team__handoff", HANDOFF) for _ in range(4)))

    async with pg.runs.sessionmaker() as db:
        assert len(list(await db.scalars(select(Task)))) == 1
    await pg.runs.wait_until_idle()


async def test_a_call_racing_the_end_of_its_turn_never_starts_after_it(pg: Postgres) -> None:
    turn = await _turn(pg, level="autonomous")
    body = {"callId": "c1", "name": "demo__send_email", "arguments": EMAIL}

    asked, finished = await asyncio.gather(
        turn.post("tool-calls", body), turn.post("finish", {"status": "succeeded", "reply": "Bye."})
    )

    assert finished.status_code == 204, finished.text
    assert asked.status_code in (200, 409)
    assert (await turn.post("tool-calls", {**body, "callId": "c2"})).status_code == 409
    async with pg.runs.sessionmaker() as db:
        calls = list(await db.scalars(select(ToolExecution)))
    assert [call.status for call in calls] == ([] if asked.status_code == 409 else ["succeeded"])


@pytest.mark.parametrize("comes_back", ["the same agent", "an app that was closed"])
async def test_approved_as_the_computer_comes_back_the_call_is_made_once(pg: Postgres, comes_back: str) -> None:
    """The yes comes while the computer is quiet (ADR 0040), so a job makes the call. At that very moment the app
    is back: with the agent that asks for its answer, or without it, to go on with the turn."""
    turn = await _turn(pg, level="ask-before-acting")
    assert (await turn.post("events", {"events": [{"type": "session", "id": "session-1"}]})).status_code == 200
    assert (await turn.call("demo__send_email", EMAIL))["status"] == "pending"
    approval_id = await turn.pending_approval()
    async with pg.runs.sessionmaker() as db:
        heard = utcnow() - timedelta(minutes=10)
        quiet = {"state": "interrupted", "waiting_reason": "lost", "waiting_since": heard, "last_event_at": heard}
        await db.execute(update(LocalTurn).values(**quiet, taken_at=heard - timedelta(minutes=1)))
        await db.commit()

    async def back() -> None:
        if comes_back == "the same agent":
            await turn.call("demo__send_email", EMAIL, wait=20)
        else:
            url, params = f"{DESKTOP}/turns/next", {"wait": 20, "running": ""}
            taken = await pg.client.get(url, params=params, headers=bearer(turn.token))
            assert taken.status_code == 200, taken.text
            assert "demo.send_email" in taken.json()["prompt"] and ": done" in taken.json()["prompt"]

    decide = pg.client.post(f"{turn.org}/approvals/{approval_id}/decide", json={"decision": "approve"})
    decided, *_ = await asyncio.wait_for(
        asyncio.gather(decide, *(back() for _ in range(3 if "same" in comes_back else 1))), 40
    )
    await pg.runs.wait_until_idle()

    assert decided.status_code == 200, decided.text
    async with pg.runs.sessionmaker() as db:
        assert [call.status for call in await db.scalars(select(ToolExecution))] == ["succeeded"]
        assert len(list(await db.scalars(select(RunEvent).where(RunEvent.kind == "tool_started")))) == 1
