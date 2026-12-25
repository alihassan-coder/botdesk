"""Limits on every run (agents-and-plugins.md §4.2). A run stops with a clear message at any of them."""

from dataclasses import dataclass

# Web addresses found on the open web that a run may still open without asking once it has read outside text
# (ADR 0037). Which ones it opens, and in what order, can spell something out to whoever wrote them, so there
# are only so many; each one after that asks a person. Addresses a person wrote in the chat don't count.
GIVEN_ADDRESS_LIMIT = 20

# How often a run goes through its limits before somebody has to press Continue: once, and at most three more
# times by itself (ADR 0054, `services/round_service.py`).
ROUNDS = 4


@dataclass(frozen=True)
class RunLimits:
    max_steps: int
    max_seconds: int


def _duration(seconds: int) -> str:
    minutes = seconds // 60
    if minutes and seconds % 60 == 0:
        return f"{minutes} minute" + ("s" if minutes > 1 else "")
    return f"{seconds} seconds"


def time_limit_message(max_seconds: int) -> str:
    return f"This run reached its time limit of {_duration(max_seconds)}."


def wrap_up_seconds(max_seconds: int) -> float:
    """The end of a run's time that is kept for its last answer: a tenth, at most a minute."""
    return min(60.0, max_seconds / 10)


def limit_reached(limits: RunLimits, *, steps_used: int, elapsed_seconds: float) -> str | None:
    """Checked before each model call. Returns why the run must stop (it then answers with what it has,
    `graph/limit_stop.py`), or None to carry on."""
    if steps_used >= limits.max_steps:
        return f"This run reached its limit of {limits.max_steps} model steps."
    if elapsed_seconds > limits.max_seconds - wrap_up_seconds(limits.max_seconds):
        return time_limit_message(limits.max_seconds)
    return None
