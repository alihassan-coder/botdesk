"""Slack in Settings (ADR 0063). No answer ever holds a key."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, SecretStr, field_validator

from src.schemas.common import ApiModel


class SlackKeysIn(ApiModel):
    """Both keys of the organization's own Slack app."""

    bot_key: SecretStr = Field(min_length=10, max_length=500)  # "Bot User OAuth Token", xoxb-…
    app_key: SecretStr = Field(min_length=10, max_length=500)  # "App-Level Token", xapp-…

    @field_validator("bot_key", "app_key", mode="before")
    @classmethod
    def _without_what_a_copy_brings_along(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class SlackAppOut(ApiModel):
    """The organization's Slack app."""

    workspace: str
    url: str
    # broken: `problem` says in one sentence what a person has to do.
    state: Literal["on", "broken"]
    problem: str | None
    # Another server seems to use the same keys: Slack gives each message to one of them, and both may answer.
    shared: bool
    last_heard_at: datetime | None
    people: int  # members who connected
    approvals: bool  # may members approve small things from Slack?


class SlackOut(ApiModel):
    make_app_url: str  # opens Slack with BotDesk's app filled in
    app: SlackAppOut | None
    unavailable: str | None = None  # why this server can't have Slack at all, in one sentence


class SlackAppIn(ApiModel):
    approvals: bool


class MySlackAccountOut(ApiModel):
    name: str
    linked_at: datetime
    first_bot_id: uuid.UUID | None  # who they chose; None: BotDesk picks
    answers_first: uuid.UUID | None  # who that is now
    may_approve: bool


class MySlackOut(ApiModel):
    """One member's connection."""

    workspace: str | None  # None: the organization hasn't set Slack up
    working: bool
    approvals: bool  # the organization's switch: off, `mayApprove` does nothing
    open_url: str | None  # their conversation with the app
    account: MySlackAccountOut | None
    code_until: datetime | None  # a code of theirs is open until then
    unavailable: str | None = None  # why this server can't have Slack at all, in one sentence


class SlackCodeOut(ApiModel):
    message: str  # the whole line to send. Shown once: only its hash is kept
    expires_at: datetime


class MySlackIn(ApiModel):
    """Only what's sent changes. `firstBotId: null` leaves the choice to BotDesk."""

    first_bot_id: uuid.UUID | None = None
    may_approve: bool | None = None
