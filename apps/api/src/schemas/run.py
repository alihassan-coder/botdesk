import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from src.models.run import RunStatus
from src.runtime.limits import ROUNDS
from src.schemas.common import ApiModel
from src.schemas.desktop import LocalTurnView


class RunOut(ApiModel):
    id: uuid.UUID
    bot_id: uuid.UUID
    thread_id: uuid.UUID
    trigger_message_id: uuid.UUID | None
    reply_message_id: uuid.UUID | None
    # ADR 0009: the run whose reply @mentioned this bot (null when a person's message started it),
    # and the hop: 0 for a person's message, one more than the parent's after that.
    parent_run_id: uuid.UUID | None
    hop: int
    # The person it works for: only they may continue it or try it again.
    requester_id: uuid.UUID | None = None
    status: RunStatus
    steps_used: int
    max_steps: int
    max_seconds: int
    # Built (ADR 0054): at a limit with its plan unfinished it goes on by itself, `round` of `rounds`.
    round: int = 1
    rounds: int = ROUNDS
    error: str | None
    # Why it failed, when the web offers a way on ("limit", "budget", "local_agent_unavailable"…). As the
    # `run_failed` event's `code`.
    error_code: str | None = None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    # ADR 0014: for a `waiting_handoff` run in a chat's run list, the open tasks it waits for
    # (so a chat opened mid-wait can say who it's waiting for). Empty otherwise.
    task_ids: list[uuid.UUID] = Field(default_factory=list)
    # Built (ADR 0033): for a `waiting_desktop` run in a chat's run list, its local turn as
    # `local_turn_updated` shows it (so a chat opened mid-wait can say which computer it waits for).
    local_turn: LocalTurnView | None = None
    # The receipt of its work (ADR 0041), as its reply's `receipt` part shows it. Null: nothing to say.
    receipt: dict[str, Any] | None = None


class ResolveIn(ApiModel):
    """A person's answer to a run that needs attention: was the call it stopped on done?"""

    outcome: Literal["done", "not_done"]


class SwitchModelIn(ApiModel):
    """The model to use instead, for a run whose local turn waits (ADR 0040)."""

    model_id: str = Field(min_length=1, max_length=200)


class ThreadRunsOut(ApiModel):
    """A chat's runs, and where its event stream should start: `after=lastEventId` so nothing
    that happens after this answer is missed, or `after=replayFrom` to also replay the events so
    far of the runs still streaming (queued or running): their words and tool lines. Paused runs
    don't move `replayFrom`; they're rebuilt from `runs` and the approvals list.

    `unanswered`: the chat's newest runs that failed or were stopped before their answer was saved, so a chat
    opened later still says so (and offers to try again)."""

    runs: list[RunOut]
    unanswered: list[RunOut] = Field(default_factory=list)
    last_event_id: int
    replay_from: int


class RunEventOut(ApiModel):
    """One live update, as sent over the event stream (the SSE `data:` line)."""

    id: int
    kind: str
    run_id: uuid.UUID | None
    thread_id: uuid.UUID
    created_at: datetime
    data: dict[str, Any]
