"""A bot that works through Claude Code on someone's computer sets a follow-up with BotDesk's tools (ADR 0054).
When it's due it becomes a waiting local turn like any other (ADR 0040), also while the computer is off."""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select

from src.core.database import utcnow
from src.jobs.queue import JobEnv
from src.jobs.tasks import fire_follow_ups
from src.models import FollowUp
from tests.local_agents.conftest import Desk
from tests.local_agents.test_local_tools import call, working
from tests.local_agents.waiting import HOUR, cron, view

SET = "follow-ups__set"
IN_3_DAYS = {"title": "Check the deploy", "what": "See whether the deploy went through.", "in_days": 3}


async def _follow_up(desk: Desk) -> FollowUp:
    async with desk.db() as db:
        found: FollowUp | None = await db.scalar(select(FollowUp))
    assert found is not None
    return found


async def _comes_due(desk: Desk) -> datetime:
    runs = desk.app.state.runs
    now = utcnow() + timedelta(days=3, minutes=1)
    env = JobEnv(runs=runs, queue=runs.queue, sessionmaker=runs.sessionmaker, settings=runs.settings)
    await fire_follow_ups(env, timestamp=int(now.timestamp()))
    await desk.idle()
    return now


async def _set_one(desk: Desk, **more: Any) -> tuple[str, uuid.UUID]:
    thread, turn, run_id = await working(desk, "Check the deploy in 3 days")
    answer = await call(desk, turn, SET, {**IN_3_DAYS, **more})
    assert "you_come_back" in str(answer), answer
    await desk.finish(turn, reply="I'll look on Thursday.")
    assert (await desk.run(run_id)).status == "succeeded"
    return thread, run_id


async def test_it_sets_one_and_comes_back_when_the_computer_is_on_again(desk: Desk) -> None:
    thread, _ = await _set_one(desk)
    one = await _follow_up(desk)
    assert {"type": "follow-up", "followUpId": str(one.id)} in (await desk.messages(thread))[-1]["parts"]

    await _comes_due(desk)  # its computer is off: nobody takes the turn
    back = await _follow_up(desk)
    assert back.status == "came_back" and back.run_id is not None
    assert (await desk.run(back.run_id)).status == "waiting_desktop"
    await cron(desk, later=6 * HOUR)
    assert (await view(desk, thread))["waitingReason"] == "offline"

    turn = await desk.take_turn(running=[])
    assert "[BotDesk] The follow-up you set is due" in turn["prompt"]
    assert "[Someone] [BotDesk]" not in turn["prompt"]
    assert "See whether the deploy went through." in turn["prompt"]
    await desk.finish(turn["id"], reply="It went through.")
    assert (await desk.run(back.run_id)).status == "succeeded"
    assert (await desk.messages(thread))[-1]["parts"][-1]["text"] == "It went through."


async def test_nothing_new_posts_nothing_whatever_the_agent_says_after_it(desk: Desk) -> None:
    thread, _ = await _set_one(desk, until=(utcnow() + timedelta(days=30)).strftime("%Y-%m-%d"))
    before = len(await desk.messages(thread))
    await _comes_due(desk)
    turn = await desk.take_turn(running=[])
    answer = await call(desk, turn["id"], SET, {**IN_3_DAYS, "nothing_new": True})
    assert "No message is posted" in str(answer)
    await desk.finish(turn["id"], reply="Nothing new, I've set the next check.")

    one = await _follow_up(desk)
    assert (one.status, one.quiet_times) == ("waiting", 1)
    assert len(await desk.messages(thread)) == before
