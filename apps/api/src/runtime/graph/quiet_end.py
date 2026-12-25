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


async def end_quietly(state: RunState, runtime: Runtime[RunDeps]) -> RunState:
    """Unless it changed something outside BotDesk since it said so: then it has to tell people after all."""
    deps = runtime.context
    async with deps.sessionmaker() as db:
        if await follow_up_tools.did_something(db, deps.run_id, deps.registry):
            note = message_to_dict(HumanMessage(content=ANSWER_AFTER_ALL))
            return {"quiet": False, "turns": [*state.get("turns", []), note]}
        gone = await follow_up_service.end_quietly(db, deps.run_id)
        deps.reporter.add(db, "run_quiet", {"messageId": str(gone) if gone else None})
        await db.commit()
    deps.reporter.announce()
    return {}
