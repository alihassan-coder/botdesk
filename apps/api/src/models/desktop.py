"""Desktops and local turns (ADR 0033).

A **desktop** is a member's computer linked to BotDesk, by the desktop app or, on one that's always on, by the
`botdesk` command (ADR 0052): it reports which **local agents** (AI coding tools the member installed and
signed in to) are ready, and takes **local turns**.
A local turn is one turn of a run done by a local agent on the requester's desktop; meanwhile the run is
`waiting_desktop`.

A bot uses a local agent by choosing it as its model: `desktop:<agent>/<model>`, for example
`desktop:claude-code/sonnet` or `desktop:opencode/opencode/big-pickle` (split at the first `/`).
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, Uuid, false, text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

# The local agents BotDesk knows, by id, with the name people see.
LOCAL_AGENTS: dict[str, str] = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
    "copilot": "Copilot CLI",
}
LocalAgentStatus = Literal["ready", "signed_out", "not_installed", "error"]
# Model lists group local agents' models under this provider id. It isn't a `ProviderKind`: no adapter
# talks to it, and model ids that start with it are read before any provider lookup.
DESKTOP_PROVIDER = "desktop"
DESKTOP_PROVIDER_NAME = "On your computer"
# An agent's own model id (`default` means the tool's own default).
LOCAL_MODEL_PATTERN = r"^[A-Za-z0-9._:/@+-]{1,120}$"
_LOCAL_MODEL = re.compile(LOCAL_MODEL_PATTERN)

# A local agent's own steps and questions are saved as tools of this name ("local.claude-code.Bash");
# BotDesk's tools it calls (ADR 0036) keep theirs ("gmail.send_email").
LOCAL_TOOL_PREFIX = "local."

LocalTurnState = Literal[
    "queued", "working", "waiting_limit", "interrupted", "parked", "succeeded", "failed", "cancelled", "expired"
]
OPEN_TURN_STATES = ("queued", "working", "waiting_limit", "interrupted", "parked")
# Why an open turn waits (ADR 0040): the member's plan reached its limit (`ask`: too often to go on by itself),
# their desktop is away, or went quiet in the middle; a person has to decide, a teammate works, or BotDesk makes
# a call a person approved.
WaitingReason = Literal["limit", "ask", "offline", "lost", "approval", "teammate", "call"]


@dataclass(frozen=True)
class LocalAgentModel:
    """A bot's model when it is a local agent: which agent, and the agent's own model id."""

    agent: str
    model: str

    @property
    def id(self) -> str:
        return f"{DESKTOP_PROVIDER}:{self.agent}/{self.model}"

    @property
    def agent_name(self) -> str:
        return LOCAL_AGENTS[self.agent]


def is_local_agent_model(model_id: str) -> bool:
    """Whether a model id names a local agent (`desktop:…`), known or not."""
    return model_id.startswith(f"{DESKTOP_PROVIDER}:")


def parse_local_agent_model(model_id: str) -> LocalAgentModel | None:
    """`desktop:<agent>/<model>` → its agent and model. None for any other id, an agent BotDesk doesn't
    know, or a model id that doesn't fit `LOCAL_MODEL_PATTERN`."""
    if not is_local_agent_model(model_id):
        return None
    agent, _, model = model_id.removeprefix(f"{DESKTOP_PROVIDER}:").partition("/")
    if agent not in LOCAL_AGENTS or not _LOCAL_MODEL.fullmatch(model):
        return None
    return LocalAgentModel(agent=agent, model=model)


class Desktop(IdMixin, CreatedAtMixin, Base):
    """A member's computer linked by the BotDesk desktop app or the `botdesk` command. It belongs to a person,
    not an organization: it serves their runs in every organization they're in. Only its token's SHA-256 is
    kept; `token_hint` is its last 4 characters, to tell tokens apart. `agents` is the app's last report
    (`LocalAgentOut` items). Online = seen in the last `ONLINE_SECONDS` (`last_seen_at` moves on every call the
    app makes)."""

    __tablename__ = "desktops"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(60))
    platform: Mapped[str] = mapped_column(String(20))
    app_version: Mapped[str] = mapped_column(String(40))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_hint: Mapped[str] = mapped_column(String(8))
    agents: Mapped[list[dict[str, Any]]] = mapped_column(default=list, server_default=text("'[]'"))
    last_seen_at: Mapped[datetime | None]
    # Linked by the command, on a computer that never sleeps: new chats go there first (ADR 0052).
    always_on: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())


class DesktopLinkCode(CreatedAtMixin, Base):
    """The code with which a member links a computer that's always on (ADR 0052): one open code per person, good
    for one use until `expires_at`. Only its hash is kept, and using it deletes the row."""

    __tablename__ = "desktop_link_codes"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime]


class LocalTurn(IdMixin, CreatedAtMixin, Base):
    """One turn of a run done by a local agent on the requester's desktop (ADR 0033):

        queued ──→ working ──→ succeeded | failed | cancelled
           └──────────────────→ expired (never picked up) | cancelled

    and, waiting to carry on (ADR 0040):

        working ──→ waiting_limit ──→ queued     its plan reached its limit, until that resets
        working ──→ interrupted ──→ working      its desktop went quiet, and is back
        working ──→ parked ──→ queued            its agent was ended because it only waited for someone

    These five are open. A run has at most one turn (its id is the idempotency key). Only
    `services/local_turn_service.py` and `services/local_turn_waits.py` change these rows, under the run's
    row lock."""

    __tablename__ = "local_turns"
    __table_args__ = (
        # `next`: a desktop's oldest queued turn.
        Index("ix_local_turns_desktop_id_state_created_at", "desktop_id", "state", "created_at"),
        # The every-minute limits check: open turns by age.
        Index("ix_local_turns_state_created_at", "state", "created_at"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), unique=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"), index=True)
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id", ondelete="SET NULL"))
    # The desktop it was handed to (empty once that desktop is unlinked).
    desktop_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("desktops.id", ondelete="SET NULL"))
    # Copied from the run: always the desktop's owner.
    requester_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    agent: Mapped[str] = mapped_column(String(40))
    model: Mapped[str] = mapped_column(String(120))  # the agent's own model id
    state: Mapped[str] = mapped_column(String(20), default="queued")
    # What the agent is told first (`runtime.local_prompt.turn_instructions`), from when the turn was made.
    instructions: Mapped[str] = mapped_column(Text)
    prompt: Mapped[str] = mapped_column(Text)  # what the agent is asked (`runtime.local_prompt`)
    resume_session_id: Mapped[str | None] = mapped_column(String(200))  # the agent session it continues
    # The run's reply message, chosen when the turn is made: streamed text and the saved reply share it.
    reply_message_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    reply: Mapped[str | None] = mapped_column(Text)  # collected from `text` events; replaced by the finish's
    error: Mapped[str | None] = mapped_column(String(2000))
    agent_session_id: Mapped[str | None] = mapped_column(String(200))  # from the finish, to continue next time
    detail: Mapped[str | None] = mapped_column(String(200))  # the last `status` event ("Reading files…")
    # The agent's plan as last shown, in the words of `runtime.plans`: [{"step", "status"}].
    plan: Mapped[list[dict[str, Any]] | None]
    steps: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))  # recorded as tool calls
    # The agent has read something on the computer (a file, a command's output), in this turn or earlier in
    # the session it continues: from then on it asks before it opens a web address (ADR 0042).
    has_read: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    started_at: Mapped[datetime | None]  # when the stretch of work going on began
    finished_at: Mapped[datetime | None]
    # The last sign of life of its agent: every events call (empty heartbeats too), and every answer it got.
    last_event_at: Mapped[datetime | None]

    # Waiting and carrying on (ADR 0040).
    # The app that took it says which turns it still runs, so it can be handed this one again.
    can_resume: Mapped[bool] = mapped_column(Boolean, default=False, server_default=false())
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))  # how often it was taken
    cut_offs: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))  # … because its agent was gone
    # How many of the plan's windows it used up; past `LIMITS_BEFORE_ASKING` it asks before the next one.
    limits_used: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    # What its earlier stretches of work came to. The one going on began at `started_at`.
    worked_seconds: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    waiting_reason: Mapped[str | None] = mapped_column(String(20))
    waiting_since: Mapped[datetime | None]  # empty for a turn that waits since it was made
    resume_at: Mapped[datetime | None]  # `waiting_limit`: when it goes back in the queue
    resets_at: Mapped[datetime | None]  # when the agent said its limit resets; empty when it didn't say
    # When its desktop last took it: the agent working on it now was started then.
    taken_at: Mapped[datetime | None]
    # The whole chat as a prompt, when `prompt` holds less: for an agent that starts without the session.
    full_prompt: Mapped[str | None] = mapped_column(Text)
    switched_to: Mapped[str | None] = mapped_column(String(200))  # the API model its requester chose instead
    # Its waits that are over, for its reply to say once: [{"reason", "agent", "desktopName", "seconds"}].
    waited: Mapped[list[dict[str, Any]] | None]
    # What its agent asked again since it was taken and was answered from the record: {tool call id: the tool
    # execution that answered it}.
    reminded: Mapped[dict[str, Any] | None]
