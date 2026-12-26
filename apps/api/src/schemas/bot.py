import uuid
from datetime import datetime
from typing import Literal

from pydantic import Field, field_validator

from src.models.bot import AvatarColor, ComputerMode, SecurityLevel
from src.models.desktop import is_local_agent_model
from src.schemas.common import ApiModel

# "provider:model" or empty. Model ids may hold "/" (OpenRouter), ":" (Ollama tags) and "@".
MODEL_ID_PATTERN = r"^([a-z0-9-]+:[A-Za-z0-9._:/@+-]+)?$"
MODEL_ID_MAX = 200
# A bot's own limits per task can't go past these: a run that loops shouldn't run for hours.
MAX_STEPS = 200
MAX_MINUTES = 120
LOCAL_BACKUP = "The backup model can't be a local agent: it answers when no desktop can."


def _not_local(model_id: str | None) -> str | None:
    """A backup model answers when no desktop can (ADR 0033), so it is never a local agent."""
    if model_id and is_local_agent_model(model_id):
        raise ValueError(LOCAL_BACKUP)
    return model_id


class BotIn(ApiModel):
    name: str = Field(min_length=1, max_length=80)
    role: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=2000)
    instructions: str = Field(default="", max_length=20000)
    avatar_color: AvatarColor = "indigo"
    model_id: str = Field(default="", max_length=MODEL_ID_MAX, pattern=MODEL_ID_PATTERN)
    # Used for the rest of a run when the model's provider is down or over its limit. Empty: none.
    backup_model_id: str = Field(default="", max_length=MODEL_ID_MAX, pattern=MODEL_ID_PATTERN)
    # Left out: the organization's default for new bots.
    security_level: SecurityLevel | None = None
    monthly_budget_usd: int = Field(default=50, ge=0, le=100_000)
    memory_enabled: bool = True
    checks_enabled: bool = True  # another AI checks its work (ADR 0041)
    carries_on: bool = True  # at a limit with its plan unfinished it goes on by itself (ADR 0054)
    # Its own limits per task; None: the server's. Owners and admins only.
    max_steps: int | None = Field(default=None, ge=1, le=MAX_STEPS)
    max_minutes: int | None = Field(default=None, ge=1, le=MAX_MINUTES)

    @field_validator("name")
    @classmethod
    def strip_name(cls, name: str) -> str:
        if not name.strip():
            raise ValueError("Give the bot a name.")
        return name.strip()

    @field_validator("backup_model_id")
    @classmethod
    def backup_not_local(cls, model_id: str) -> str:
        return _not_local(model_id) or ""


class BotUpdate(ApiModel):
    """Only the fields you send change."""

    name: str | None = Field(default=None, min_length=1, max_length=80)
    role: str | None = Field(default=None, max_length=80)
    description: str | None = Field(default=None, max_length=2000)
    instructions: str | None = Field(default=None, max_length=20000)
    avatar_color: AvatarColor | None = None
    model_id: str | None = Field(default=None, max_length=MODEL_ID_MAX, pattern=MODEL_ID_PATTERN)
    backup_model_id: str | None = Field(default=None, max_length=MODEL_ID_MAX, pattern=MODEL_ID_PATTERN)
    security_level: SecurityLevel | None = None
    monthly_budget_usd: int | None = Field(default=None, ge=0, le=100_000)
    memory_enabled: bool | None = None
    checks_enabled: bool | None = None
    carries_on: bool | None = None
    # 0: back to the server's limit. Owners and admins only.
    max_steps: int | None = Field(default=None, ge=0, le=MAX_STEPS)
    max_minutes: int | None = Field(default=None, ge=0, le=MAX_MINUTES)
    # browser: Files and a browser. cloud: Files and its own cloud computer (ADR 0020).
    computer: ComputerMode | None = None
    # Websites in a browser on the member's computer it works on (ADR 0058). On: owners, admins and its creator.
    browser_on_computer: bool | None = None

    @field_validator("backup_model_id")
    @classmethod
    def backup_not_local(cls, model_id: str | None) -> str | None:
        return _not_local(model_id)


class BotOut(ApiModel):
    id: uuid.UUID
    name: str
    handle: str
    role: str
    description: str
    instructions: str
    avatar_color: AvatarColor
    model_id: str
    backup_model_id: str = ""
    security_level: SecurityLevel
    monthly_budget_usd: int
    memory_enabled: bool
    checks_enabled: bool = True
    carries_on: bool = True
    max_steps: int | None = None  # None: the server's limit
    max_minutes: int | None = None
    computer: ComputerMode = "browser"
    # None: this server doesn't offer it to any bot (BROWSER_ON_OWN_COMPUTERS).
    browser_on_computer: bool | None = None
    created_by: uuid.UUID | None = None
    # Live status comes with bot runs; until then every bot is idle.
    status: Literal["idle", "working", "waiting-approval", "sleeping", "error"] = "idle"
    created_at: datetime
