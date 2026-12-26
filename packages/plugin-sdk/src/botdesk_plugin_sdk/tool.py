"""Tools: one thing a bot can do, and what its handler is given when it runs."""

import logging
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from pydantic import BaseModel

from botdesk_plugin_sdk.auth import ConnectionInfo
from botdesk_plugin_sdk.http import HttpClient, NoHttp
from botdesk_plugin_sdk.risk import RISK_CLASSES, Egress, RiskClass

ToolResult = dict[str, Any]
"""What a handler returns: a JSON-friendly dict (str keys; str, number, bool, None, list or
dict values). BotDesk stores it with the run and shows it to the model, so keep it small and
leave secrets out."""


@dataclass(frozen=True)
class ToolContext:
    """What a handler gets besides its arguments, and nothing more.

    There is deliberately no database session, no settings object and no other organization's
    tokens here: a plugin can only reach what the app hands it. `idempotency_key` stays the same
    when the same call is retried, so a tool whose service accepts one (Stripe, for example) can
    pass it on and a retry never charges twice. `logger` is named after the plugin, so its lines
    are easy to find.

    Manifest version 2 adds, with defaults so older plugins and tests keep working:

    - `http`: calls the hosts in the plugin's `egress`, with the connection's credential added by
      BotDesk (the tool never sees it). Without egress, every request is refused.
    - `connection`: which account this call works on (no secret), or None.
    - `settings`: the bot's validated settings for this plugin (`bot_settings_model`), or None.
    """

    org_id: uuid.UUID
    bot_id: uuid.UUID
    run_id: uuid.UUID
    tool_call_id: str
    idempotency_key: str
    logger: logging.Logger
    http: HttpClient = field(default_factory=NoHttp)
    connection: ConnectionInfo | None = None
    settings: BaseModel | None = None


ToolHandler = Callable[[Any, ToolContext], Awaitable[ToolResult]]
"""`async def handler(args: YourArgs, ctx: ToolContext) -> ToolResult`. The first argument is
typed `Any` here so each handler can name its own args model."""


@dataclass(frozen=True)
class Confirmation:
    """What BotDesk found when it looked up something a tool had just done (ADR 0041 §1).

    `detail` is one plain sentence people read after "Confirmed:" or "Not confirmed:", such as
    "BotDesk found it in Gmail's Sent folder." Write it yourself: never copy text from the other app
    into it. `link` opens the thing itself (https), when there is an address for it."""

    confirmed: bool
    detail: str
    link: str | None = None


ToolConfirm = Callable[[Any, ToolResult, ToolContext], Awaitable[Confirmation]]
"""`async def confirm(args: YourArgs, result: ToolResult, ctx: ToolContext) -> Confirmation`."""


@dataclass(frozen=True)
class UndoResult:
    """What came of undoing something a tool did (ADR 0051).

    `undone`: it's back the way it was before the call. False: it was left alone, because someone changed
    it since, or it's gone. `detail` is one plain sentence people read next to it ("This draft was edited
    since, so it stays."). Write it yourself: never copy text from the other app into it."""

    undone: bool
    detail: str


ToolUndo = Callable[[Any, ToolResult, ToolContext], Awaitable[UndoResult]]
"""`async def undo(args: YourArgs, result: ToolResult, ctx: ToolContext) -> UndoResult`."""
ToolChanged = Callable[[ToolResult], Sequence[tuple[str, ...]]]
"""`def changed(result: ToolResult) -> list[tuple[str, ...]]`."""


class NoArgs(BaseModel):
    """The args model for a tool that takes no arguments."""


@dataclass(frozen=True)
class ToolSpec:
    """One thing a bot can do.

    Arguments are always a Pydantic model (`args_model`): its JSON schema is what the model is
    shown, and BotDesk validates every call against it before the handler runs, so the handler
    only ever sees clean, typed input. Describe each field with `Field(description=...)`; the
    model reads those descriptions.

    `untrusted_output` marks tools that return outside text (an email body, a web page): reading
    it "taints" the run, and risky tools ask a person from then on. `idempotent` tools may be
    run again after a crash; the rest stop and ask a person instead (ADR 0004 §2).

    `gives_addresses`: its results are pages of the open web (a web search, a page read from an
    address). A bot that has read outside text may open the web addresses it finds in them without
    asking (ADR 0037). Leave it off for a tool that reads someone's account, files or messages: a
    link there can confirm, approve or sign in just by being opened.
    """

    name: str  # "create_note". BotDesk adds the plugin id: "demo.create_note".
    title: str  # What people read on an approval card: "Create a note".
    description: str  # What the model reads when choosing a tool.
    args_model: type[BaseModel]
    risk: RiskClass
    handler: ToolHandler
    egress: Egress = "fixed"
    idempotent: bool = False
    untrusted_output: bool = False
    gives_addresses: bool = False
    # The OAuth scopes the tool needs (from the manifest's `OAuth2Auth.scope_sets`). A connection
    # granted fewer isn't offered the tool. Empty: any connection will do.
    scopes: tuple[str, ...] = ()
    # A one-line summary of a call for the approval card ("Send an email to sara@acme.dev").
    # Default: the title.
    summarize: Callable[[Any], str] | None = None
    # Looks up what a successful call did, so people know it really happened. BotDesk runs it right
    # after the call, for a few seconds at most. It only reads (`ctx.http` refuses anything else), and
    # it never changes how the call ended or makes it run again. Raise when you couldn't look: people
    # then see "Couldn't check", which isn't "Not confirmed". Leave it out when there's nothing to read.
    confirm: ToolConfirm | None = None
    # Puts back what a successful call changed, when a person presses Undo (never a bot). `result` is what the
    # handler returned: let it say what the call really changed, and put back exactly that. Look first whether
    # the thing is still as the call left it: when it isn't, change nothing and return `undone=False`. Never
    # destroy anything for good, and make it safe to run twice. `ctx.http` may write here. Raise when you
    # couldn't reach the app: people may then try again. Leave it out for what can't be taken back.
    undo: ToolUndo | None = None
    # Goes with `undo`: the places in the app this call really changed, by what its result says. A place is
    # named from the whole to the part: `("thread-7",)` is all of a thread, `("thread-7", "INBOX")` its label.
    # While a later call of the same run at the same place, or around or inside it, isn't undone yet, this one
    # waits for that. None at all: the call changed nothing (or its result doesn't say), so nobody is offered
    # an Undo. Leave it out when every call makes something of its own.
    changed: ToolChanged | None = None
    # The same call in the past tense, for the record people read afterwards ("Email sent to
    # sara@acme.dev"). Default: the summary.
    done: Callable[[Any], str] | None = None
    # A bot may ask to do this by itself after enough approvals in a row (ADR 0041 §3). Only for a
    # `write-external` action that is narrow, visible and easy to put right: a label, a draft. It then also
    # runs after the bot has read outside text, so never one that could hide, lose or send something (archiving
    # an email), nor one where a few harmless calls say nothing about the next (a click on a website).
    earnable: bool = False
    # A person may approve this in a messaging app (Slack), where they see the card and nothing around it (ADR
    # 0063). Only when the arguments are all there is to know, and it's small: sending an email or a message,
    # making or changing a calendar event. Never what spends, deletes or handles credentials, and nothing whose
    # arguments only name something (a button on a page, a file, a thread's id). BotDesk goes by it for its own
    # plugins only; everything else is approved in BotDesk.
    approve_in_chat: bool = False
    # For a tool that does more with some arguments than with others (a request whose path may say `/refunds`):
    # what this call is. BotDesk goes by the stricter of this and `risk`, so it can't make a call look harmless.
    # Declare the least such a call can be as `risk`, from "write-external" up. It gets checked arguments, decides
    # by them alone, and never raises.
    risk_of: Callable[[Any], RiskClass] | None = None

    def risk_with(self, args: BaseModel) -> RiskClass:
        """What a call with these arguments is: never less than the tool's own risk."""
        found = self.risk_of(args) if self.risk_of else self.risk
        return max(self.risk, found, key=RISK_CLASSES.index)

    def summary(self, args: BaseModel) -> str:
        return self.summarize(args) if self.summarize else self.title

    def done_summary(self, args: BaseModel) -> str:
        return self.done(args) if self.done else self.summary(args)
