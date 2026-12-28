"""Desktops, local agents and local turns as JSON (camelCase), for people (session cookie) and for the
desktop app and the `botdesk` command (their desktop token). Shapes follow
docs/architecture/local-agents-contract.md."""

import json
import re
import uuid
from datetime import datetime
from typing import Annotated, Any, Literal, Self

from pydantic import Base64Bytes, Field, TypeAdapter, field_validator, model_validator

from src.models.bot import SecurityLevel
from src.models.desktop import LOCAL_MODEL_PATTERN, LocalAgentStatus, LocalTurnState, WaitingReason
from src.schemas.approval import PAGE_WORDS, HeldRequest, PreviewLine, RefusedBefore
from src.schemas.common import ApiModel

Platform = Literal["win32", "darwin", "linux"]
INPUT_MAX_BYTES = 20 * 1024  # a permission question's tool input, as JSON
PICTURE_MAX_BYTES = 1_500_000  # of the bot's browser window, with a question (ADR 0064)
_FILLED = TypeAdapter(list[PreviewLine])
_SENDS = TypeAdapter(Annotated[list[HeldRequest], Field(min_length=1, max_length=100)])
_PAGE_WORDS = TypeAdapter(str)
_REFUSED_BEFORE: TypeAdapter[RefusedBefore | None] = TypeAdapter(RefusedBefore | None)
ARGUMENTS_MAX_BYTES = 200 * 1024  # a tool call's arguments, as JSON
_MODEL_ID = re.compile(LOCAL_MODEL_PATTERN)
_SESSION_ID = re.compile(r"^[A-Za-z0-9._:-]{1,200}$")  # what the app accepts as `resumeSessionId`


def resumable_session(session_id: str | None) -> str | None:
    """The agent's session id, if the app could pass it back to the agent later; else None."""
    return session_id if session_id and _SESSION_ID.fullmatch(session_id) else None


class LocalModelOut(ApiModel):
    id: str = Field(max_length=120)  # the agent's own model id ("sonnet"; "default" = the tool's own default)
    name: str = Field(max_length=120)


class LocalAgentOut(ApiModel):
    """One AI tool on a desktop, as the app reports it (the server keeps and returns these)."""

    id: str = Field(max_length=40)  # one of the five agent ids; unknown ids are dropped
    name: str = Field(max_length=60)
    version: str | None = Field(default=None, max_length=60)  # null when not installed
    status: LocalAgentStatus
    detail: str | None = Field(default=None, max_length=200)
    sign_in_command: str | None = Field(default=None, max_length=200)  # what to run in a terminal to sign in
    uses_api_key: bool = False  # an API key in the environment bills instead of the plan
    models: list[LocalModelOut] = Field(default_factory=list)  # ≤ 100; [] unless ready

    @field_validator("models", mode="before")
    @classmethod
    def usable_models(cls, models: Any) -> Any:
        """Models whose id an agent can't be asked for are dropped, then repeats, then past the first 100:
        one odd entry in a tool's list never fails the whole report."""
        if not isinstance(models, list):
            return models
        kept: dict[str, Any] = {}
        for model in models:
            model_id = model.get("id") if isinstance(model, dict) else None
            if isinstance(model_id, str) and _MODEL_ID.fullmatch(model_id) and model_id not in kept:
                kept[model_id] = model
        return list(kept.values())[:100]


class DesktopIn(ApiModel):
    name: str = Field(min_length=1, max_length=60)
    platform: Platform
    app_version: str = Field(min_length=1, max_length=40)

    @field_validator("name")
    @classmethod
    def strip_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Give this computer a name.")
        return name.strip()


class DesktopLinkIn(DesktopIn):
    """A computer that's always on links itself with the code its owner made (ADR 0052)."""

    code: str = Field(max_length=200)  # one that can't be right is answered like a wrong one


class LinkCodeOut(ApiModel):
    code: str  # in this answer only
    expires_at: datetime


class DesktopRename(ApiModel):
    name: str = Field(min_length=1, max_length=60)

    @field_validator("name")
    @classmethod
    def strip_name(cls, name: str) -> str:
        return DesktopIn.strip_name(name)


class DesktopOut(ApiModel):
    id: uuid.UUID
    name: str
    platform: str
    app_version: str
    online: bool  # seen in the last 90 seconds
    last_seen_at: datetime | None  # null until the app first calls in
    created_at: datetime
    token_hint: str
    always_on: bool  # linked by the `botdesk` command, not the desktop app
    runs_browser: bool  # its version is new enough for the browser a bot has there (ADR 0064)
    agents: list[LocalAgentOut]


class DesktopCreatedOut(ApiModel):
    """The new desktop and its token: the token is in this answer only."""

    desktop: DesktopOut
    token: str


class DesktopListOut(ApiModel):
    desktops: list[DesktopOut]


class AgentsReportIn(ApiModel):
    app_version: str = Field(min_length=1, max_length=40)
    agents: list[LocalAgentOut] = Field(max_length=10)


# Local turns, for the desktop app


class TurnBotOut(ApiModel):
    id: uuid.UUID | None
    name: str
    handle: str


class LocalTurnOut(ApiModel):
    """A turn the desktop takes: who asks, which agent and model, and what to do."""

    id: uuid.UUID
    run_id: uuid.UUID
    org_id: uuid.UUID
    thread_id: uuid.UUID
    bot: TurnBotOut
    agent: str
    model: str
    instructions: str  # who the bot is, its instructions, its memories, today's date (ADR 0036)
    prompt: str  # the chat and the request (`runtime.local_prompt`)
    resume_session_id: str | None  # the agent session to continue, or null
    # This same turn was worked on before, and goes on in its own session (ADR 0040): if that's gone, the app
    # fails the turn instead of starting over.
    continues: bool = False
    security_level: SecurityLevel  # the run's effective level
    max_seconds: int  # the app stops the agent after this long
    created_at: datetime


class TextEvent(ApiModel):
    type: Literal["text"]
    text: str = Field(max_length=20_000)  # reply text to append


class StepEvent(ApiModel):
    type: Literal["step"]
    id: str = Field(min_length=1, max_length=120)
    title: str = Field(max_length=200)
    kind: str = Field(max_length=20)  # read | edit | delete | move | search | execute | think | fetch | other
    status: Literal["running", "succeeded", "failed"]
    detail: str | None = Field(default=None, max_length=2000)
    # Built: the agent's own tool name, when it has one ("Bash"); the step's tool is `local.<agent>.<tool or kind>`.
    tool: str | None = Field(default=None, max_length=80)


class StatusEvent(ApiModel):
    type: Literal["status"]
    text: str = Field(max_length=200)


class PlanStepIn(ApiModel):
    text: str = Field(max_length=200)
    status: Literal["pending", "in_progress", "completed"]


class PlanEvent(ApiModel):
    """The agent's whole plan as it is now; no steps clears it (ADR 0036)."""

    type: Literal["plan"]
    steps: list[PlanStepIn] = Field(max_length=30)


class SessionEvent(ApiModel):
    """The agent's session, as soon as it has one: a turn that is cut off goes on by continuing it (ADR 0040)."""

    type: Literal["session"]
    id: str = Field(max_length=200)


class ParkedEvent(ApiModel):
    """The turn's last event: its agent was ended because it only waited for a person or a teammate. It goes on
    once that's decided (ADR 0040)."""

    type: Literal["parked"]


TurnEvent = Annotated[
    TextEvent | StepEvent | StatusEvent | PlanEvent | SessionEvent | ParkedEvent, Field(discriminator="type")
]


class EventsIn(ApiModel):
    events: list[TurnEvent] = Field(default_factory=list, max_length=200)  # [] is a heartbeat


class EventsOut(ApiModel):
    stop: bool  # the run was stopped or the turn cancelled: cancel the agent, then finish as cancelled


# The last ones only the app itself asks, for the bot's browser on this computer (ADR 0064): an address the agent
# wrote or a search; what's there by itself, or a press; typing; keeping a file; opening what does something by being
# opened; and what a page wants to send, which waits in the browser until this is answered. The `browse` ones are
# those of an app from before that (ADR 0058), and always refused.
PermissionKind = Literal[
    "read",
    "edit",
    "delete",
    "move",
    "search",
    "execute",
    "think",
    "fetch",
    "other",
    "browse",
    "browse-read",
    "browse-use",
    "browse-final",
    "site-open",
    "site-read",
    "site-type",
    "site-save",
    "site-final",
    "site-send",
]


class PermissionAsk(ApiModel):
    request_id: str = Field(min_length=1, max_length=120)  # unique per turn; repeats are the same question
    tool: str = Field(min_length=1, max_length=80)  # the agent's own tool name
    kind: PermissionKind
    title: str = Field(min_length=1, max_length=200)
    summary: str = Field(default="", max_length=2000)
    input: dict[str, Any] = Field(default_factory=dict)
    # The bot's browser window as it was when something was pressed, in base64: only whoever may decide sees it. It
    # stands beside the question: the same question without it, or with another one, is still the same.
    picture: Base64Bytes | None = Field(default=None, max_length=PICTURE_MAX_BYTES)

    @field_validator("input")
    @classmethod
    def small_input(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False).encode()) > INPUT_MAX_BYTES:
            raise ValueError("The tool's input can be at most 20 KB.")
        return value

    @model_validator(mode="after")
    def readable_fields(self) -> Self:
        """What a bot fills in on a page, and what a page wants to send, is shown to a person whole (ADR 0064), so it
        has to be in a shape the card can show."""
        if self.kind.startswith("site-"):
            _FILLED.validate_python(self.input.get("filled", []))
            for name in PAGE_WORDS:
                _PAGE_WORDS.validate_python(self.input.get(name, ""))
        if self.kind == "site-send":
            _SENDS.validate_python(self.input.get("sends"))
            _REFUSED_BEFORE.validate_python(self.input.get("refused_before"))
        return self


class PermissionWithdraw(ApiModel):
    """`why`: `person-acted` when a person did something in the bot's browser window while its question waited there,
    so what a yes would have sent is dropped (ADR 0064). None: the agent stopped waiting."""

    why: Literal["person-acted"] | None = None


class PermissionAnswer(ApiModel):
    decision: Literal["allow", "deny", "pending"]
    approval_id: uuid.UUID | None = None
    message: str | None = None
    # While pending: this takes long, so better end the agent and go on once it's decided (ADR 0040).
    park: bool = False
    # With "allow", in the bot's browser (ADR 0058): the step may lead to other sites. Not when nobody was asked about
    # this very step and the run has read outside text: a page chose where it leads.
    may_leave_site: bool = False


# BotDesk's tools in a local turn (ADR 0036, docs/architecture/local-agents-tools-contract.md)


class TurnToolOut(ApiModel):
    """One of the bot's tools, as the local agent is offered it."""

    name: str  # what models call it: "gmail__send_email"
    title: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool


class TurnFileToolsOut(ApiModel):
    """The tools the app on the computer does itself (ADR 0057): it reads the file there, or writes it there."""

    tools: list[TurnToolOut]
    instructions: str
    max_bytes: int  # of one file


class TurnToolsOut(ApiModel):
    tools: list[TurnToolOut]
    instructions: str  # what the agent is told about them; "" with no tools
    # Apart from `tools`, as an app from before them can't do them. Null: the bot has no Files.
    file_tools: TurnFileToolsOut | None = None
    # Always false: for an app that asks before a press and can't hold what comes of it (ADR 0058).
    browser: bool = False
    # The bot has a browser on this computer, for an app that holds what pages want to send (ADR 0064).
    browser_holds: bool = False


class FileFetchIn(ApiModel):
    path: str = Field(min_length=1, max_length=300)
    shared: bool = False


class ToolCallIn(ApiModel):
    call_id: str = Field(min_length=1, max_length=120)  # unique per turn; repeats are the same call
    name: str = Field(min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)

    @field_validator("arguments")
    @classmethod
    def small_arguments(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False).encode()) > ARGUMENTS_MAX_BYTES:
            raise ValueError("A tool's arguments can be at most 200 KB.")
        return value


class ToolCallAnswer(ApiModel):
    """`done` with what the agent reads, or `pending`: ask again with the same `callId`."""

    status: Literal["done", "pending"]
    text: str = ""
    is_error: bool = False  # it failed, was refused or was denied
    waiting_for: Literal["approval", "teammate", "running"] | None = None  # while pending
    park: bool = False  # as `PermissionAnswer.park`


class TurnUsage(ApiModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)


class TurnLimit(ApiModel):
    """The member's own plan reached its limit (ADR 0040)."""

    resets_at: datetime | None = None  # null: the agent didn't say
    name: str | None = Field(default=None, max_length=80)  # which one: "session", "weekly", or "plan" (not said)


class TurnFinish(ApiModel):
    status: Literal["succeeded", "failed", "cancelled"]
    reply: str = Field(default="", max_length=200_000)  # the final answer ("" allowed when failed)
    error: str | None = Field(default=None, max_length=2000)
    session_id: str | None = Field(default=None, max_length=200)  # the agent's session, to continue next time
    usage: TurnUsage | None = None
    limit: TurnLimit | None = None  # only with `failed`: the turn waits for the reset, then goes on

    @field_validator("session_id")
    @classmethod
    def resumable(cls, session_id: str | None) -> str | None:
        """A session id the app couldn't pass back to the agent later isn't kept (the next turn starts fresh)."""
        return resumable_session(session_id)


# What people see of a turn (SSE `local_turn_updated`, a waiting run in a chat's run list)


class LocalTurnView(ApiModel):
    id: uuid.UUID
    state: LocalTurnState
    desktop_id: uuid.UUID | None
    desktop_name: str
    agent: str
    agent_name: str
    model: str
    detail: str | None
    started_at: datetime | None  # Built: when its desktop took it (null while queued)
    # Waiting (ADR 0040): what for, since when, and when it goes on if its plan said when the limit resets.
    waiting_reason: WaitingReason | None = None
    waiting_since: datetime | None = None
    resume_at: datetime | None = None
    limits_used: int = 0  # how many of the plan's windows it has used up
    requester_id: uuid.UUID | None = None  # whose computer and plan it uses: only they may change how it goes on
    # The agent's plan as last shown ([{"step", "status"}]), in a chat's run list only.
    plan: list[dict[str, Any]] | None = None
