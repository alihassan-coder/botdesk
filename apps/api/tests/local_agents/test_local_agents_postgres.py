"""Local agents on real Postgres (ADR 0033): the run pauses in `desktop_turn` with its checkpoint in Postgres,
the desktop app's waiting `next` call wakes when the turn is made, a question becomes an approval the owner
decides, and finishing the turn resumes the run through the job queue. Recovery and the expiry cron use the
same row locks."""

import asyncio
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.services import run_service
from tests.conftest import Postgres, sign_up
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop
from tests.runs.test_runs_postgres import _send, _wait_for_status


async def _setup(pg: Postgres) -> tuple[str, str, str]:
    """Ali, @coder on Claude Code, Ali's PC ready. Returns (org path, thread path, desktop token)."""
    me = await sign_up(pg.client, name="Ali", email="ali@acme.dev")
    org = f"/api/v1/orgs/{me['organizations'][0]['id']}"
    body = {"name": "Coder", "modelId": "desktop:claude-code/sonnet", "securityLevel": "ask-before-acting"}
    bot = (await pg.client.post(f"{org}/bots", json=body)).json()
    thread = (await pg.client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
    _, token = await ready_desktop(pg.client)
    return org, f"{org}/threads/{thread['id']}", token


async def _desktop(pg: Postgres, token: str, path: str, body: dict[str, Any] | None = None, **params: Any) -> Any:
    if body is None:
        return await pg.client.get(f"{DESKTOP}{path}", params=params, headers=bearer(token))
    return await pg.client.post(f"{DESKTOP}{path}", json=body, params=params, headers=bearer(token))


async def test_a_local_turn_end_to_end(pg: Postgres) -> None:
    org, thread, token = await _setup(pg)
    waiting = asyncio.create_task(_desktop(pg, token, "/turns/next", wait=25))  # the app waits for work
    await asyncio.sleep(0.2)

    started = time.monotonic()
    run_id = await _send(pg.client, thread, "Fix the failing test")
    await pg.runs.wait_until_idle()  # the run made its turn and paused
    made = time.monotonic()
    taken = await asyncio.wait_for(waiting, 30)

    assert time.monotonic() - made < 3, (made - started, time.monotonic() - made)  # woken, not polled

    assert taken.status_code == 200, taken.text
    turn = taken.json()
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    step = {"type": "step", "id": "toolu_01", "title": "Run npm test", "kind": "execute", "tool": "Bash"}
    events = {"events": [{"type": "text", "text": "Working on it. "}, {**step, "status": "running"}]}
    assert (await _desktop(pg, token, f"/turns/{turn['id']}/events", events)).json() == {"stop": False}
    ask = {"requestId": "r1", "tool": "Bash", "kind": "execute", "title": "Run a command", "input": {"command": "x"}}
    asked = (await _desktop(pg, token, f"/turns/{turn['id']}/permissions", ask)).json()
    assert asked["decision"] == "pending"
    decided = await pg.client.post(f"{org}/approvals/{asked['approvalId']}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    assert (await _desktop(pg, token, f"/turns/{turn['id']}/permissions", ask)).json()["decision"] == "allow"

    finished = await _desktop(pg, token, f"/turns/{turn['id']}/finish", {"status": "succeeded", "reply": "Fixed."})
    assert finished.status_code == 204, finished.text
    await pg.runs.wait_until_idle()
    await _wait_for_status(pg.client, org, run_id, "succeeded")
    reply = (await pg.client.get(f"{thread}/messages")).json()[-1]
    assert reply["parts"][-1]["text"] == "Fixed."


async def test_recovery_and_expiry_on_postgres(pg: Postgres) -> None:
    org, thread, _ = await _setup(pg)
    run_id = await _send(pg.client, thread, "Fix the failing test")
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    async with pg.runs.sessionmaker() as db:
        assert run_id not in {str(r) for r, _ in await run_service.runs_to_pick_up(db)}

    env = JobEnv(pg.runs, pg.runs.queue, pg.runs.sessionmaker, pg.runs.settings)
    for later in (timedelta(minutes=6), timedelta(hours=24, minutes=1)):  # it waits a day for the computer
        await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
        await expire_local_turns(env, int((datetime.now(UTC) + later).timestamp()))
        await pg.runs.wait_until_idle()

    await _wait_for_status(pg.client, org, run_id, "failed")
    run = (await pg.client.get(f"{org}/runs/{run_id}")).json()
    assert run["error"] == "Ali's PC didn't pick this up in 24 hours. Is the BotDesk app open?"


async def test_a_message_written_meanwhile_waits_and_starts_when_the_turn_ends(pg: Postgres) -> None:
    """ADR 0040: one turn per bot and chat, also with real workers and locks."""
    org, thread, token = await _setup(pg)
    first = await _send(pg.client, thread, "Fix the failing test")
    await _wait_for_status(pg.client, org, first, "waiting_desktop")
    turn = (await _desktop(pg, token, "/turns/next", wait=10)).json()

    second = await _send(pg.client, thread, "And run the linter")
    await pg.runs.wait_until_idle()
    await _wait_for_status(pg.client, org, second, "queued")
    assert (await _desktop(pg, token, "/turns/next")).status_code == 204

    finished = await _desktop(pg, token, f"/turns/{turn['id']}/finish", {"status": "succeeded", "reply": "Fixed."})
    assert finished.status_code == 204, finished.text
    await _wait_for_status(pg.client, org, first, "succeeded")
    taken = await _desktop(pg, token, "/turns/next", wait=20)
    assert (taken.status_code, taken.json()["runId"]) == (200, second)
