"""The end of a run that used up its steps or its time. It gets one more model call, to answer with
what it has (`model_step._last_answer`): the reply is saved and the run ends as succeeded, with `error_code`
"limit". Its graph waits here, so Continue goes on from this very point, every tool result still in
mind, and the rest joins the same message."""

from langchain_core.messages import HumanMessage, message_to_dict
from langgraph.types import interrupt

from src.runtime.graph.state import RunState

TOOLS_OFF = "Your tools are off now"

WRAP_UP_NOTE = (
    "[BotDesk] {reason} " + TOOLS_OFF + ". Answer the people in this chat with what you have: what you did and "
    "found, and what isn't done yet. Don't present unfinished work as finished, and don't promise to go on by "
    "yourself: they can press Continue. (A follow-up you set is a promise BotDesk keeps: say when it is.)"
)

STILL_CALLING_NOTE = (
    "[BotDesk] " + TOOLS_OFF + ", so that call wasn't made. Write your answer in words, from what you have."
)

CONTINUE_NOTE = (
    "[BotDesk] Someone pressed Continue: your tools work again. Go on from where you stopped. What you've written "
    "is already in the chat and your next words join it, so don't repeat it."
)


def stopped_at_limit(state: RunState) -> RunState:
    """Pause until someone presses Continue (perhaps never). RULE: nothing else happens here, like
    `approval_gate`."""
    interrupt({"limit": state.get("limit_stop")})
    return {
        "turns": [*state.get("turns", []), message_to_dict(HumanMessage(content=CONTINUE_NOTE))],
        "limit_stop": None,
        "continued": True,
        "reminded": False,
    }
