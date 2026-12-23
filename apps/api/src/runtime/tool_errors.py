"""What BotDesk adds to a tool's failure for the model: whether calling it again can help, in one sentence
of its own. The kind comes from the failure (`Retry`, in the plugin SDK); the words are always these, so
nothing outside BotDesk can write them. A call that may already have happened never gets here: the run
stops for a person instead (`tool_pipeline.OutcomeUnknown`)."""

import math

from botdesk_plugin_sdk import NotDone, Retry

from src.plugins.registry import RegisteredTool
from src.runtime.policy import STAYS_INSIDE
from src.runtime.prompt import OWN_NOTE

# A run lasts minutes: past this there's no "later" inside it.
WITHIN_THE_JOB_SECONDS = 5 * 60

_BUSY = "It's busy, over a limit or not answering for the moment."
_LATER = (
    f"{_BUSY} {{wait}}Do the rest of the job first, then try once more. If it still fails, say in your answer "
    "what's missing."
)
_MUCH_LATER = (
    f"{_BUSY} It asks to wait about {{time}}, longer than this job: don't call it again now. Do the rest, and say "
    "in your answer what's missing and when it can work again."
)
_NEVER = (
    "The same call will be refused again, so don't repeat it. Go another way, or tell the people in the chat what "
    "has to change first."
)
_OTHER_ARGUMENTS = "Only other arguments can help: correct {names} and call it again, or go another way."
_AFTER_CHECKING = (
    "It may be done already, in full or in part, or things changed meanwhile. Look at how they stand now, and only "
    "then decide whether to call it again."
)
_NOT_DONE = "It stopped before doing anything, and the same call most likely stops again: change what it names first."
_CANT_TELL = (
    "It isn't clear whether another try can help: try once more at most, then go another way or say what's missing."
)

# A call that BotDesk itself never got to the end of, twice (`tool_pipeline.MAX_ATTEMPTS`).
UNFINISHED_NOTE = (
    f"{OWN_NOTE} Don't make the same call again: ask for less at a time, go another way, or say in your answer "
    "what's missing."
)


def retry_note(error: Exception | None, tool: RegisteredTool) -> str:
    """The sentence for a call that failed with `error` (None: its answer couldn't be used)."""
    return f"{OWN_NOTE} {_sentence(_retry_of(error, tool), error, tool)}"


def _retry_of(error: Exception | None, tool: RegisteredTool) -> Retry | None:
    if isinstance(error, TimeoutError):
        found: Retry | None = Retry.later()
    else:
        found = getattr(error, "retry", None)
    if not isinstance(found, Retry):
        found = None
    if not isinstance(error, NotDone) and _may_be_half_done(tool) and (found is None or found.kind == "later"):
        return Retry.after_checking()
    return found


def _may_be_half_done(tool: RegisteredTool) -> bool:
    """It changes something inside BotDesk, and twice isn't the same as once. (For what changes something
    outside, a failure that gets here is certain to have changed nothing.)"""
    return tool.spec.risk in STAYS_INSIDE and tool.spec.risk != "read" and not tool.spec.idempotent


def _sentence(retry: Retry | None, error: Exception | None, tool: RegisteredTool) -> str:
    if retry is None:
        return _NOT_DONE if isinstance(error, NotDone) else _CANT_TELL
    if retry.kind == "never":
        return _NEVER
    if retry.kind == "after_checking":
        return _AFTER_CHECKING
    if retry.kind == "other_arguments":
        # Only names the tool itself has: what an exception carries may have come from outside.
        names = [name for name in retry.arguments if name in tool.spec.args_model.model_fields]
        return _OTHER_ARGUMENTS.format(names=" and ".join(f"`{name}`" for name in names) or "what the message names")
    seconds = retry.after_seconds or 0
    if seconds > WITHIN_THE_JOB_SECONDS:
        return _MUCH_LATER.format(time=_about(seconds))
    return _LATER.format(wait=f"It asks to wait {_about(seconds)}. " if seconds else "")


def _about(seconds: int) -> str:
    for size, name in ((86_400, "day"), (3_600, "hour"), (60, "minute"), (1, "second")):
        if seconds >= size:
            count = math.ceil(seconds / size)
            return f"{count} {name}{'' if count == 1 else 's'}"
    return "a moment"
