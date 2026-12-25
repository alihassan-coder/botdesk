import uuid
from datetime import datetime
from typing import Literal

from src.models.approval import ApprovalStatus
from src.models.bot import SecurityLevel
from src.runtime.trust import AlwaysAsks
from src.schemas.approval import Decider, PromotionOut
from src.schemas.common import ApiModel

KindState = Literal["by-itself", "asks-again", "on-its-way", "always-asks"]


class CountsOut(ApiModel):
    """What people decided, always worked out from the approvals."""

    approved: int = 0
    edited: int = 0
    denied: int = 0
    expired: int = 0


class ActionKindOut(ApiModel):
    """Where a bot stands with one kind of action.

    - `by-itself`: a rule (`ruleId`, saved by `savedBy`) lets it, since `since`.
    - `asks-again`: it lost that (`promotion` says why, and may be given back).
    - `on-its-way`: `approvedInARow` of `approvalsNeeded`, on `days` of `daysNeeded` different days.
    - `always-asks`: `why` says what stops it. "not-earned": only a person can allow it, by hand. "never": a
      person's answer (`promotion`, to let it go)."""

    key: str
    state: KindState
    tool: str
    title: str
    command_prefix: str | None
    exact: bool = False  # that command to the letter, not all that start with it (ADR 0056)
    account_label: str | None  # or the computer, for a local agent's command
    since: datetime | None = None
    rule_id: uuid.UUID | None = None
    saved_by: Decider | None = None
    can_remove: bool = False
    still_asks_when_tainted: bool = False
    approved_in_a_row: int = 0
    approvals_needed: int = 0
    days: int = 0
    days_needed: int = 0
    why: AlwaysAsks | None = None
    counts: CountsOut
    promotion: PromotionOut | None = None


class LatestDecisionOut(ApiModel):
    approval_id: uuid.UUID
    thread_id: uuid.UUID
    title: str
    summary: str
    status: ApprovalStatus
    note: str | None
    decided_by: Decider | None
    decided_at: datetime | None


class TrustOut(ApiModel):
    """A bot's record as an employee (ADR 0041 §3): what it does by itself, what it's earning and what it
    always asks for, worked out from the approvals and approval rules.

    - `level`: the security level that applies now (at `read-only` and `full-access` it never asks, so
      nothing is earned).
    - `question`: the one it asks you, if any. Its kind isn't in `kinds` meanwhile.
    - `limits`: what always asks at this level, whatever the record.
    - `latest`: decisions in chats you're in."""

    level: SecurityLevel
    question: PromotionOut | None
    kinds: list[ActionKindOut]
    limits: list[AlwaysAsks]
    counts: CountsOut
    latest: list[LatestDecisionOut]


class TrustAnswerIn(ApiModel):
    """`yes`: it may do this by itself (also gives back what it lost). `not-yet`: it asks again after
    another streak (also lets go of a "never"). `never`: it doesn't ask again."""

    answer: Literal["yes", "not-yet", "never"]
