"""A bot came back by itself, looked, and found nothing new (ADR 0054): its run ends without a message, and the
line that started it goes too. Only its follow-up's card says that it looked, and when it looks again."""

from langchain_core.messages import HumanMessage, message_to_dict
from langgraph.runtime import Runtime

from src.runtime.graph.deps import RunDeps
from src.runtime.graph.state import RunState
from src.runtime.prompt import OWN_NOTE
from src.services import follow_up_service, follow_up_tools

ANSWER_AFTER_ALL = (
    f"{OWN_NOTE} You did something after that which people should know about. Answer now: say what you did and why."
)
SOMEBODY_WROTE = f"{OWN_NOTE} Somebody wrote to you while you were looking. Answer them now."


async def end_quietly(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Unless it changed something outside BotDesk since it said so, or somebody wrote to it: then it has to
    answer after all."""
    deps = runtime.context
    async with deps.sessionmaker() as db:
        why = None
        if await follow_up_tools.somebody_wrote(db, deps.run_id):
            why = SOMEBODY_WROTE
        elif await follow_up_tools.did_something(db, deps.run_id, deps.registry):
            why = ANSWER_AFTER_ALL
        if why:
            return {"quiet": False, "turns": [*state.get("turns", []), message_to_dict(HumanMessage(content=why))]}
        gone = await follow_up_service.end_quietly(db, deps.run_id)
        deps.reporter.add(db, "run_quiet", {"messageId": str(gone) if gone else None})
        await db.commit()
    deps.reporter.announce()
    return {}
