import uuid
from datetime import datetime
from typing import Any, Literal

from botdesk_plugin_sdk import RiskClass
from pydantic import Field

from src.models.approval import ApprovalStatus
from src.schemas.common import ApiModel


class PreviewLine(ApiModel):
    label: str
    value: str


class Decider(ApiModel):
    id: uuid.UUID
    name: str


class AlwaysAllowOffer(ApiModel):
    """What "Always allow" on this card would save (ADR 0026): the whole tool, or the commands
    that start with `commandPrefix` (a narrow suggestion people can change). With
    `stillAsksWhenTainted`, a run that read outside content still asks."""

    command_prefix: str | None
    still_asks_when_tainted: bool


class ApprovalDesktop(ApiModel):
    """For a local agent's question (ADR 0033): the computer it runs on (`id` null once unlinked) and the agent."""

    id: uuid.UUID | None
    name: str
    agent: str
    agent_name: str


class SecondOpinion(ApiModel):
    """Another AI held the action against what was asked, and something looks wrong (ADR 0041 §2)."""

    sentence: str  # "you asked for Thursday, but the email says Friday"
    checker: str  # "GPT"


class ApprovalOut(ApiModel):
    """A paused tool call. `args` is what the bot asked for; `finalArgs` what was approved
    (different when someone edited them). `argsSchema` is the tool's JSON Schema, for an edit form.
    `alwaysAllow`: what approving with "Always allow" would save; null when no rule may cover it."""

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
    status: ApprovalStatus
    requested_at: datetime
    expires_at: datetime
    decided_at: datetime | None
    decided_by: Decider | None
    always_allow: AlwaysAllowOffer | None = None
    desktop: ApprovalDesktop | None = None  # set for a local agent's question
    second_opinion: SecondOpinion | None = None  # set only when something looks wrong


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


class ApprovalRuleOut(ApiModel):
    """One of a bot's approval rules, "Always allow" (ADR 0026): `tool` with any arguments, or
    only commands that start with `commandPrefix`, on the account `accountLabel` when it has one."""

    id: uuid.UUID
    bot_id: uuid.UUID
    tool: str
    title: str  # the tool's title, like "Run a command" (its name when the tool is gone)
    command_prefix: str | None
    connection_id: uuid.UUID | None
    account_label: str | None
    created_by: Decider | None
    created_at: datetime
