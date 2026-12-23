import uuid
from typing import Literal

from pydantic import Field

from src.models.bot import SecurityLevel
from src.models.organization import Role
from src.schemas.bot import MODEL_ID_MAX, MODEL_ID_PATTERN
from src.schemas.common import ApiModel

# "Delete messages older than" (ADR 0019), in days. None = never.
RetentionDays = Literal[30, 90, 180, 365]


class OrgOut(ApiModel):
    """An organization, with the signed-in user's role in it."""

    id: uuid.UUID
    name: str
    slug: str
    role: Role
    # What all its bots together may spend in a calendar month (UTC), in whole dollars. None = no limit.
    monthly_budget_usd: int | None = None
    # What a new bot gets when whoever hires it doesn't pick a level.
    default_security_level: SecurityLevel = "ask-before-acting"
    # The ceiling: no bot in the organization acts above it. "full-access" = no ceiling (only an
    # owner allows it, ADR 0030); organizations start at "autonomous".
    max_security_level: SecurityLevel = "autonomous"
    # Chat history (ADR 0019): bots read a summary of older messages; messages older than this many
    # days are deleted every night (None = kept forever).
    history_summaries: bool = True
    history_retention_days: RetentionDays | None = None
    # The model its bots use when they have none of their own. None = BotDesk picks one from what's
    # connected; `GET /models` says which it is today (`default`).
    default_model_id: str | None = None
    # Whether an owner or admin has said which other companies' AIs may check bots' work (ADR 0041).
    # Until then a receipt can ask. `GET /orgs/{id}/checkers` has the answers.
    checkers_answered: bool = False


class CheckerOut(ApiModel):
    """An AI company whose model could check bots' work, reached with a key that's connected."""

    reader: str  # "openai", or "openrouter/openai": who gets to read the work
    name: str | None  # what people call it: "GPT". None: it was allowed, and its key is gone
    model: str | None  # the model that would look: "GPT-6.2 Sol"; None without a key for everyone
    company: str  # the reader in words: "OpenAI", "OpenAI through OpenRouter"
    allowed: bool
    on_members_keys: bool = False  # only members' own keys reach it: it looks at work for them alone. Never whose


class CheckersOut(ApiModel):
    answered: bool
    checkers: list[CheckerOut]


class CheckerAnswer(ApiModel):
    reader: str = Field(min_length=1, max_length=60)
    allowed: bool


class OrgCreate(ApiModel):
    name: str = Field(min_length=1, max_length=120)
    # Leave it out to get one made from the name.
    slug: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")


class OrgUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, min_length=1, max_length=64, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")
    # Send null or 0 to remove the limit; leave it out to keep it as it is.
    monthly_budget_usd: int | None = Field(default=None, ge=0, le=1_000_000)
    default_security_level: SecurityLevel | None = None
    max_security_level: SecurityLevel | None = None
    history_summaries: bool | None = None
    # Send null to keep messages forever; leave it out to keep the setting as it is.
    history_retention_days: RetentionDays | None = None
    # Send null (or "") to let BotDesk pick; leave it out to keep the setting as it is.
    default_model_id: str | None = Field(default=None, max_length=MODEL_ID_MAX, pattern=MODEL_ID_PATTERN)


class MemberRoleUpdate(ApiModel):
    role: Role


class MemberOut(ApiModel):
    id: uuid.UUID
    name: str
    email: str
    handle: str
    role: Role
