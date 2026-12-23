"""How a tool that failed says it changed nothing (ADR 0004 §2), and whether another try can help.

A tool that isn't `idempotent` and changes something outside BotDesk (an email, a payment) must
never run twice. When such a call fails, BotDesk has to know whether it may still have happened:

- A plugin that declares `egress` reaches other apps only through `ctx.http`, so BotDesk sees
  every request it makes. If none that could change something (anything but GET, HEAD or
  OPTIONS) may have reached the other app, the call failed cleanly. A 4xx answer is a refusal,
  and a request that never connected never left; a 5xx, a dropped connection or a timeout after
  the request was sent may have been acted on.
- Anything else (a plugin with no `egress`, or a timeout BotDesk can't place) counts as "may have
  happened" unless the tool raised `NotDone`.

A call that may have happened isn't reported to the model as failed (it would try again): the run
stops, and a person checks.

Every other failure can carry a `Retry`: BotDesk turns it into one sentence of its own for the model,
after the message, so the model neither gives up on a service that was busy for a moment nor asks a
hundred times for what will always be refused.
"""

from dataclasses import dataclass
from typing import Literal, Self


@dataclass(frozen=True)
class Retry:
    """Whether calling a tool again can help after it failed. Make one with `later`, `never`,
    `other_arguments` or `after_checking`; `for_status` reads it off an HTTP status."""

    kind: Literal["later", "never", "other_arguments", "after_checking"]
    after_seconds: int | None = None  # "later": how long the other side asked to wait
    arguments: tuple[str, ...] = ()  # "other_arguments": the names of the wrong ones

    @classmethod
    def later(cls, after_seconds: int | None = None) -> Self:
        """Busy, over a limit, down or too slow for the moment: the same call can work later."""
        return cls("later", after_seconds=after_seconds)

    @classmethod
    def never(cls) -> Self:
        """Refused for good: the same call fails again until a person changes something. The message
        says what."""
        return cls("never")

    @classmethod
    def other_arguments(cls, *names: str) -> Self:
        """The call itself is wrong: `names` are the arguments to correct, when you know them."""
        return cls("other_arguments", arguments=names)

    @classmethod
    def after_checking(cls) -> Self:
        """Things aren't as the call expected, or it got partway: look first, then decide."""
        return cls("after_checking")

    @classmethod
    def for_status(cls, status: int, *, after_seconds: int | None = None) -> Self | None:
        """What an HTTP error status means for another try. None: it isn't an error, or says nothing."""
        if status in (408, 425, 429) or status >= 500:
            return cls.never() if status == 501 else cls.later(after_seconds)
        if status in (400, 404, 413, 414, 422):
            return cls.other_arguments()
        if status in (409, 412):
            return cls.after_checking()
        return cls.never() if status >= 400 else None


class ToolError(Exception):
    """A tool failed, with a message for the model and for people. On its own it doesn't say that nothing
    was changed: that's `NotDone`. `retry`: whether calling it again can help, when you know."""

    retry: Retry | None = None

    def __init__(self, *args: object, retry: Retry | None = None) -> None:
        super().__init__(*args)
        if retry is not None:  # else the class's own, if it has one
            self.retry = retry


class NotDone(ToolError):
    """Raise this (or a subclass) from a tool when it stopped before changing anything: a check
    failed, the other app refused, nothing was sent. The message is shown to the model and to
    people. BotDesk then marks the call failed and the model may try again; any other exception
    from a tool that isn't idempotent stops the run for a person, because it may have half
    happened. `ctx.http` raises `HostNotAllowed` and `NotConnected` (both `NotDone`) before a
    request leaves."""
