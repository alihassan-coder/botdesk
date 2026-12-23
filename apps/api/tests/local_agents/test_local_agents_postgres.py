"""Local agents on real Postgres (ADR 0033): the run pauses in `desktop_turn` with its checkpoint in Postgres,
the desktop app's waiting `next` call wakes when the turn is made, a question becomes an approval the owner
decides, and finishing the turn resumes the run through the job queue. Recovery and the expiry cron use the
same row locks."""

import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from src.core.database import utcnow
from src.jobs.queue import JobEnv
from src.jobs.tasks import expire_local_turns
from src.models import Run
from src.services import local_turn_core, local_turn_service, local_turn_waits, run_service
from tests.conftest import Postgres, sign_up
from tests.local_agents.desktops import DESKTOP, bearer, ready_desktop
from tests.runs.test_runs_postgres import _send, _wait_for_status
from tests.support.messages import text_of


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
    assert text_of(reply) == "Fixed."


async def test_recovery_and_expiry_on_postgres(pg: Postgres) -> None:
    org, thread, _ = await _setup(pg)
    run_id = await _send(pg.client, thread, "Fix the failing test")
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    async with pg.runs.sessionmaker() as db:
        assert run_id not in {str(r) for r, _ in await run_service.runs_to_pick_up(db)}

    later = datetime.now(UTC) + timedelta(hours=24, minutes=1)
    await expire_local_turns(
        JobEnv(pg.runs, pg.runs.queue, pg.runs.sessionmaker, pg.runs.settings), int(later.timestamp())
    )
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


async def test_a_turn_waits_for_its_limit_and_an_approval_and_goes_on_with_real_workers(pg: Postgres) -> None:
    """ADR 0040: the whole way round. The plan's limit is reached with a question open; the answer sets a job off
    that makes the call; the cron queues the turn at the reset; and the app's waiting `next` call wakes."""
    org, thread, token = await _setup(pg)
    run_id = await _send(pg.client, thread, "Tell the team we launch")
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    turn = (await _desktop(pg, token, "/turns/next", wait=10, running="")).json()
    session = {"events": [{"type": "session", "id": "session-1"}]}
    await _desktop(pg, token, f"/turns/{turn['id']}/events", session)
    email = {"to": "team@acme.dev", "subject": "Launch", "body": "Friday."}
    asked = await _desktop(
        pg, token, f"/turns/{turn['id']}/tool-calls", {"callId": "c1", "name": "demo__send_email", "arguments": email}
    )
    assert asked.json()["waitingFor"] == "approval"
    resets = datetime.now(UTC) + timedelta(hours=1)
    limit = {"status": "failed", "error": "Limit reached.", "limit": {"resetsAt": resets.isoformat()}}
    assert (await _desktop(pg, token, f"/turns/{turn['id']}/finish", limit)).status_code == 204

    [approval] = (await pg.client.get(f"{org}/approvals", params={"status": "pending"})).json()
    decided = await pg.client.post(f"{org}/approvals/{approval['id']}/decide", json={"decision": "approve"})
    assert decided.status_code == 200, decided.text
    await pg.runs.wait_until_idle()
    waiting = asyncio.create_task(_desktop(pg, token, "/turns/next", wait=25, running=""))
    await asyncio.sleep(0.2)
    assert not waiting.done()  # it waits for the reset, not only for the answer
    later = int((resets + timedelta(minutes=2)).timestamp())
    await expire_local_turns(JobEnv(pg.runs, pg.runs.queue, pg.runs.sessionmaker, pg.runs.settings), later)

    again = (await asyncio.wait_for(waiting, 30)).json()
    assert (again["id"], again["continues"], again["resumeSessionId"]) == (turn["id"], True, "session-1")
    assert "demo.send_email" in again["prompt"] and ": done" in again["prompt"]
    await _desktop(pg, token, f"/turns/{turn['id']}/finish", {"status": "succeeded", "reply": "Told them."})
    await _wait_for_status(pg.client, org, run_id, "succeeded")


async def test_a_turn_goes_to_one_of_the_calls_that_wait_for_it(pg: Postgres) -> None:
    """The app asks again and drops its last call, which the server may still be answering."""
    org, thread, token = await _setup(pg)
    calls = [asyncio.create_task(_desktop(pg, token, "/turns/next", wait=5, running="")) for _ in range(5)]
    await asyncio.sleep(0.5)

    run_id = await _send(pg.client, thread, "Fix the failing test")

    answers = await asyncio.gather(*calls)
    assert sorted(answer.status_code for answer in answers) == [200, 204, 204, 204, 204]
    [taken] = [answer.json() for answer in answers if answer.status_code == 200]
    # A call from after that still doesn't have it: the app never got the answer, so it's handed out as new.
    again = (await _desktop(pg, token, "/turns/next", running="")).json()
    assert (again["id"], again["continues"]) == (taken["id"], False)
    assert (await _desktop(pg, token, "/turns/next", running=again["id"])).status_code == 204
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")


async def test_a_turn_given_to_another_computer_meanwhile_isnt_taken_by_the_first(pg: Postgres) -> None:
    """The first computer's look found it, and waits for its lock while its requester chooses the other one."""
    org, thread, token = await _setup(pg)
    first = (await _desktop(pg, token, "")).json()
    run_id = await _send(pg.client, thread, "Fix the failing test")
    await _wait_for_status(pg.client, org, run_id, "waiting_desktop")
    laptop, _ = await ready_desktop(pg.client, "Ali's laptop")

    async def look() -> local_turn_waits.Taken | None:
        async with pg.runs.sessionmaker() as db:
            return await local_turn_waits.take_next(db, uuid.UUID(first["id"]), running=[], asked_at=utcnow())

    async with pg.runs.sessionmaker() as db:
        turn = await local_turn_service.turn_of_run(db, uuid.UUID(run_id))
        assert turn is not None and str(turn.desktop_id) == first["id"]
        found = await local_turn_core.locked(db, turn.id)
        assert found is not None
        looking = asyncio.create_task(look())
        await asyncio.sleep(0.5)
        assert not looking.done()
        found[0].desktop_id = uuid.UUID(laptop["id"])
        await db.commit()

    assert await asyncio.wait_for(looking, 10) is None


async def test_a_message_stopped_as_the_turn_ends_leaves_the_earlier_one_its_answer(pg: Postgres) -> None:
    """Both were to be answered together by the newest: stopped at that very moment, it reads nothing."""
    org, thread, token = await _setup(pg)
    first = await _send(pg.client, thread, "Fix the failing test")
    await _wait_for_status(pg.client, org, first, "waiting_desktop")
    await _desktop(pg, token, "/turns/next", wait=10, running="")
    second, third = [await _send(pg.client, thread, text) for text in ("And run the linter", "Quickly")]

    async def ends() -> list[uuid.UUID]:
        async with pg.runs.sessionmaker() as db:
            run = await db.get(Run, uuid.UUID(first))
            assert run is not None
            read = await run_service.read_together(db, await run_service.queued_behind(db, run))
            await db.commit()
            return [ended.id for ended, _, _ in read]

    async with pg.runs.sessionmaker() as db:
        newest = await db.get(Run, uuid.UUID(third))
        assert newest is not None and await run_service.request_stop(db, newest) == "ended"
        ending = asyncio.create_task(ends())
        await asyncio.sleep(0.5)
        await db.commit()

    assert await asyncio.wait_for(ending, 10) == []
    await _wait_for_status(pg.client, org, second, "queued")
