import uuid
from datetime import datetime
from typing import Any, Literal

from botdesk_plugin_sdk import RiskClass
from pydantic import Field

from src.models.approval import ApprovalStatus
from src.models.promotion import LostReason, PromotionStatus
from src.schemas.common import ApiModel


class PreviewLine(ApiModel):
    label: str
    value: str


class SentLine(PreviewLine):
    """`covered`: it isn't shown. A password, a card or a code, or what the person typed in the window themself."""

    covered: Literal["private", "typed"] | None = None


class Through(ApiModel):
    """What "Always let this address through" covers besides the site (ADR 0064)."""

    method: str = Field(max_length=20)
    path: str = Field(max_length=2000)
    operation: str = Field(max_length=200)


class HeldRequest(ApiModel):
    """Something a page in the bot's browser wants to send, and won't before a person said yes (ADR 0064). `unread`:
    what it holds that the card can't show, in BotDesk's words. `raw`: its body as it is, when the fields don't add
    up to all of it ("" when the browser doesn't have it either): then nobody can say yes to it."""

    method: str = Field(max_length=20)
    address: str = Field(max_length=4000)
    fields: list[SentLine] = Field(max_length=200)
    unread: str = Field(default="", max_length=1000)
    raw: str | None = Field(default=None, max_length=4000)
    through: Through | None = Field(default=None, exclude=True)


# Of what the app says about its browser: what a page wrote. The card keeps it apart from what BotDesk says itself.
PAGE_WORDS = {"pressed": "It says", "where": "Around it", "the_page_asks": "The page asked"}
# What a page wants to send, and someone said no before: to this, or to something else on its site. The app keeps
# that, and says it (ADR 0064).
RefusedBefore = Literal["this", "site"]


class Decider(ApiModel):
    id: uuid.UUID
    name: str


class AlwaysAllowOffer(ApiModel):
    """What "Always allow" on this card would save (ADR 0026): the whole tool, or the commands
    that start with `commandPrefix` (a narrow suggestion people can change). With
    `stillAsksWhenTainted`, a run that read outside content still asks. `exact`: that command to the letter, for
    one a local agent runs on its member's computer (ADR 0056); there nothing about it can be changed. `site`: opening
    and typing on this site in the bot's browser there (ADR 0058). `sends`: that a page sends to this address, with
    this method, and nothing that would need a person (ADR 0064)."""

    command_prefix: str | None
    still_asks_when_tainted: bool
    exact: bool = False
    site: str | None = None
    sends: str | None = None


class ApprovalDesktop(ApiModel):
    """For an approval a local agent asked for (ADR 0033, 0036): the computer it runs on (`id` null once
    unlinked) and the agent."""

    id: uuid.UUID | None
    name: str
    agent: str
    agent_name: str


class LastDecisionOut(ApiModel):
    """What a person last decided about this kind of action. `note`: what they said was wrong, only when
    they said it in this chat."""

    status: ApprovalStatus
    note: str | None
    decided_by: Decider | None
    decided_at: datetime


class ApprovalRecordOut(ApiModel):
    """The record a waiting card shows (ADR 0041 §3): approvals in a row without a change of this kind of
    action, that count towards a promotion, and the last decision about it."""

    approved_in_a_row: int
    approved_by_you: bool  # every one of them
    last: LastDecisionOut | None


class PromotionOut(ApiModel):
    """A bot asking to do one kind of action by itself, or losing that (ADR 0041 §3), as you see it.
    `offered` is a question, `lost` can be given back, and `never` can be let go; each only by people who
    may (`canAnswer`): POST /orgs/{id}/bots/{botId}/trust/{promotionId}."""

    id: uuid.UUID
    bot_id: uuid.UUID
    status: PromotionStatus
    tool: str
    title: str
    command_prefix: str | None
    account_label: str | None
    approvals: int  # how many in a row it asked with
    approved_by_you: bool
    asks_again_after: int  # approvals in a row before it brings this up again
    still_asks_when_tainted: bool
    reason: LostReason | None
    detail: str | None
    settled_by: Decider | None
    settled_at: datetime | None
    created_at: datetime
    can_answer: bool


class SecondOpinion(ApiModel):
    """Another AI held the action against what was asked, and something looks wrong (ADR 0041 §2)."""

    sentence: str  # "you asked for Thursday, but the email says Friday"
    checker: str  # "GPT"


class ApprovalOut(ApiModel):
    """A paused tool call. `args` is what the bot asked for; `finalArgs` what was approved
    (different when someone edited them). `argsSchema` is the tool's JSON Schema, for an edit form.
    `alwaysAllow`: what approving with "Always allow" would save; null when no rule may cover it.
    `note`: what a person said was wrong when they denied it. `record` and `promotion` are yours to see,
    so run events, which everyone in the chat reads, leave them out."""

    id: uuid.UUID
    run_id: uuid.UUID
    thread_id: uuid.UUID
    bot_id: uuid.UUID
    tool_execution_id: uuid.UUID
    tool: str
    title: str
    summary: str
    risk_class: RiskClass
    reason: str
    tainted: bool
    args: dict[str, Any]
    final_args: dict[str, Any] | None
    args_schema: dict[str, Any] | None
    preview: list[PreviewLine]
    # In the bot's browser (ADR 0064): what it fills in, what the page wants to send, and the page's own words.
    filled: list[PreviewLine] = Field(default_factory=list)
    sends: list[HeldRequest] = Field(default_factory=list)
    page_words: list[PreviewLine] = Field(default_factory=list)
    refused_before: RefusedBefore | None = None
    has_picture: bool = False  # of the window, at /picture: only for whoever may decide it
    status: ApprovalStatus
    requested_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    decided_by: Decider | None
    note: str | None = None
    always_allow: AlwaysAllowOffer | None = None
    # Set when a local agent asked. Its own tools are `local.*`: approve or deny only. BotDesk's tools it
    # calls (any other name) are edited and always allowed like any bot's.
    desktop: ApprovalDesktop | None = None
    record: ApprovalRecordOut | None = None  # while it waits
    promotion: PromotionOut | None = None  # what the decision led to, said under the card
    second_opinion: SecondOpinion | None = None  # only when something looks wrong


class RememberIn(ApiModel):
    """Always allow (ADR 0026): save a rule for this bot while approving. For a command tool,
    `commandPrefix` is the words its commands start with; leave it out for any other tool."""

    command_prefix: str | None = Field(default=None, max_length=1000)


class DecisionIn(ApiModel):
    decision: Literal["approve", "deny"]
    # Approve with changed arguments. Checked against the tool's schema.
    edited_args: dict[str, Any] | None = Field(default=None)
    # Approve and always allow: checked against the fixed limits before anything is decided.
    remember: RememberIn | None = None
    # With a denial: what was wrong, in the person's words. The bot reads it, and so does the next card.
    note: str | None = Field(default=None, max_length=500)


class ApprovalRuleOut(ApiModel):
    """One of a bot's approval rules, "Always allow" (ADR 0026): `tool` with any arguments, or
    only commands that start with `commandPrefix` (that command itself, when `exact`), on the account
    `accountLabel` when it has one, or on that computer for a local agent's command (ADR 0056)."""

    id: uuid.UUID
    bot_id: uuid.UUID
    tool: str
    title: str  # the tool's title, like "Run a command" (its name when the tool is gone)
    command_prefix: str | None
    exact: bool = False
    connection_id: uuid.UUID | None
    account_label: str | None
    created_by: Decider | None
    created_at: datetime
