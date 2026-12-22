"""Earned trust (ADR 0041 §3) when two people act at the same moment, on real Postgres: the bot asks
once, a question is answered once, and a yes never survives a denial that crossed it.
"""

import asyncio
import uuid
from datetime import timedelta
from typing import Any

import httpx
from fastapi import FastAPI
from sqlalchemy import select, update

from src.core.database import utcnow
from src.models import Approval, ApprovalRule, Promotion
from src.services.tool_execution_service import Recorded, RunRef
from tests.conftest import Postgres
from tests.runs.test_runs_postgres import _send
from tests.tools.test_approval_rules import Desk
from tests.tools.test_approvals_postgres import _chat
from tests.tools.test_promotions import DRAFT, answer, approve, ask, earn


async def _desk(pg: Postgres) -> Desk:
    org, thread = await _chat(pg.client)
    return await _in_chat(pg, org, thread)


async def _in_chat(pg: Postgres, org: str, thread: str) -> Desk:
    """A desk whose calls come from this chat, in a run that already finished."""
    run_id = await _send(pg.client, thread, "Hi")
    await pg.runs.wait_until_idle()
    run = (await pg.client.get(f"{org}/runs/{run_id}")).json()
    app = FastAPI()
    app.state.runs = pg.runs
    ref = RunRef(
        run_id=uuid.UUID(run_id),
        org_id=uuid.UUID(org.rsplit("/", 1)[1]),
        thread_id=uuid.UUID(thread.rsplit("/", 1)[1]),
        bot_id=uuid.UUID(run["botId"]),
    )
    return Desk(app=app, client=pg.client, org=org, run=ref)


async def _saved(desk: Desk) -> tuple[list[ApprovalRule], list[Promotion]]:
    async with desk.runs.sessionmaker() as db:
        rules = list(await db.scalars(select(ApprovalRule)))
        chapters = list(await db.scalars(select(Promotion).order_by(Promotion.created_at)))
    return rules, chapters


async def _decide_all(desk: Desk, asked: list[Recorded], body: dict[str, Any]) -> list[httpx.Response]:
    return list(await asyncio.gather(*(desk.decide(each, body) for each in asked)))


async def test_two_approvals_reaching_the_streak_together_make_one_question(pg: Postgres) -> None:
    desk = await _desk(pg)
    for _ in range(5):
        await approve(desk, days_ago=1)
    asked = [await ask(desk) for _ in range(4)]

    decided = await _decide_all(desk, asked, {"decision": "approve"})

    assert [response.status_code for response in decided] == [200] * 4
    _, chapters = await _saved(desk)
    assert [chapter.status for chapter in chapters] == ["offered"]


async def test_two_answers_at_the_same_moment_count_once(pg: Postgres) -> None:
    desk = await _desk(pg)
    question = (await earn(desk))["promotion"]

    yes, never = await asyncio.gather(answer(desk, question, "yes"), answer(desk, question, "never"))

    assert sorted((yes.status_code, never.status_code)) == [200, 409]
    rules, (chapter,) = await _saved(desk)
    assert (chapter.status, len(rules)) == (("accepted", 1) if yes.status_code == 200 else ("never", 0))


async def test_two_yeses_save_one_rule(pg: Postgres) -> None:
    desk = await _desk(pg)
    question = (await earn(desk))["promotion"]

    answers = await asyncio.gather(*(answer(desk, question, "yes") for _ in range(3)))

    assert sorted(response.status_code for response in answers) == [200, 409, 409]
    rules, _ = await _saved(desk)
    assert len(rules) == 1


async def test_a_yes_and_a_denial_that_cross_leave_the_bot_asking(pg: Postgres) -> None:
    """Whichever comes first, one of these was just wrong: nothing lets the bot do it by itself after.
    The denial is in another chat, so the chat's own lock doesn't put the two in a line."""
    desk = await _desk(pg)
    body = {"title": "Launch", "botIds": [str(desk.run.bot_id)]}
    group = (await pg.client.post(f"{desk.org}/threads/groups", json=body)).json()
    elsewhere = await _in_chat(pg, desk.org, f"{desk.org}/threads/{group['id']}")
    for _ in range(3):
        async with desk.runs.sessionmaker() as db:  # an earlier round's denial is long ago
            await db.execute(update(Approval).values(decided_at=utcnow() - timedelta(days=30)))
            await db.execute(update(Promotion).values(settled_at=utcnow() - timedelta(days=20)))
            await db.commit()
        question = (await earn(desk))["promotion"]
        asked = await ask(elsewhere)

        yes, denied = await asyncio.gather(answer(desk, question, "yes"), elsewhere.decide(asked, {"decision": "deny"}))

        assert denied.status_code == 200, denied.text
        assert yes.status_code in (200, 409), yes.text
        rules, _ = await _saved(desk)
        assert rules == []
        assert (await desk.next_call(DRAFT, {"to": "sara@acme.dev", "subject": "Launch"})).decision == "ask"
