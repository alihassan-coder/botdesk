"""Who may check this run's work: the rule of `choose`, for what the work holds.

Work with something a local agent read on its member's computer goes to nobody new before the member says yes
(ADR 0042). The run's own mark isn't enough to know that: the bot's answers stay in the chat, so what an earlier
run read goes along with "make that shorter". So the whole chat counts, back to its latest /new.
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models import LocalTurn, Run
from src.models.desktop import parse_local_agent_model
from src.runtime.checking.choose import CheckerChoice, Chosen
from src.services.run_service import fresh_start

if TYPE_CHECKING:  # the graph imports this file
    from src.runtime.graph.deps import RunDeps


@dataclass(frozen=True)
class MayCheck:
    chosen: Chosen
    kept_from: CheckerChoice | None = None  # who isn't asked, only because of what was read on a member's computer


async def who_may_check(deps: "RunDeps", worker_model_id: str) -> MayCheck:
    """`worker_model_id`: the model the run works with now."""
    if deps.checkers is None:
        return MayCheck(Chosen())
    async with deps.sessionmaker() as db:
        local_agent = await db.scalar(select(LocalTurn.agent).where(LocalTurn.run_id == deps.run_id))
        private = deps.has_read or await _chat_has_read(db, deps)
    worker = parse_local_agent_model(worker_model_id)
    # A backup that took over from a local agent never saw all the agent did, so its company hasn't read it.
    did_it_all = local_agent is None or (worker is not None and worker.agent == local_agent)
    chosen = await deps.checkers(worker_model_id, did_it_all)
    if not private:
        return MayCheck(chosen)
    kept = chosen.who_has_read_it()
    return MayCheck(kept, None if kept.ready else next(iter(chosen.ready), None))


async def _chat_has_read(db: AsyncSession, deps: "RunDeps") -> bool:
    """Whether any run here whose words this one may read did, as far as we know now."""
    run = await db.get(Run, deps.run_id)
    fresh = await fresh_start(db, deps.thread_id, up_to=(run.created_at, run.id)) if run else None
    read = exists().where(Run.thread_id == deps.thread_id, Run.has_read.is_(True))
    if fresh is not None:  # one still going on at the /new answered after it
        read = read.where(or_(Run.finished_at.is_(None), Run.finished_at > fresh[0]))
    return bool(await db.scalar(select(read)))
