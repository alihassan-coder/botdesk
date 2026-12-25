"""At its limit with its plan unfinished, a run goes on by itself (ADR 0054 §2). Its graph pauses here for a
moment, so the runner can give it the next round's steps and time (`RunManager._execute`); nobody has to press
anything. What it may do and when it stops: `services/round_service.py`."""

import time
from typing import Literal

from langchain_core.messages import HumanMessage, message_to_dict
from langgraph.types import interrupt

from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.limits import ROUNDS
from src.services import round_service

NEXT_ROUND: Literal["next_round"] = "next_round"  # the node, and the key of what it pauses with

ROUND_NOTE = (
    "[BotDesk] You've used a whole round of steps or time and your plan still has open steps, so you go on by "
    "yourself. This is round {number} of {rounds}. Go on from where you stopped, and tick off your plan as you "
    "finish steps: after a round in which nothing got done, you stop. What you've written is in the chat already "
    "and your next words join it, so don't repeat it."
)


async def may_go_on(deps: RunDeps, state: RunState) -> int | None:
    """The round the run goes on with from here, or None: it stops at its limit."""
    async with deps.sessionmaker() as db:
        return await round_service.next_round(
            db,
            deps.run_id,
            deps.registry,
            plan=state.get("plan", []),
            failures=state.get("failures_in_a_row", 0),
            working_for=time.monotonic() - deps.started_at,
        )


def next_round(state: RunState) -> RunState:
    """Pause until the runner has given the next round. RULE: nothing else happens here, like `approval_gate`."""
    number = state["next_round"]
    interrupt({NEXT_ROUND: number})
    note = ROUND_NOTE.format(number=number, rounds=ROUNDS)
    return {
        "turns": [*state.get("turns", []), message_to_dict(HumanMessage(content=note))],
        "next_round": None,
        "reminded": False,
    }
