import uuid
from typing import Literal

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint, false, text, true
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

# Strictest first (ADR 0004). "full-access" never asks (ADR 0030): only a person sets it.
SecurityLevel = Literal["read-only", "ask-before-acting", "autonomous", "full-access"]
AvatarColor = Literal["indigo", "violet", "sky", "emerald", "amber", "rose", "orange", "slate"]
# browser: Files and a browser (ADR 0017). cloud: Files and its own cloud computer (ADR 0020).
ComputerMode = Literal["browser", "cloud"]


class Bot(IdMixin, CreatedAtMixin, Base):
    """A bot on an organization's team. Its @handle is unique within the organization."""

    __tablename__ = "bots"
    __table_args__ = (UniqueConstraint("org_id", "handle", name="uq_bots_org_id_handle"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(80))
    handle: Mapped[str] = mapped_column(String(64))
    role: Mapped[str] = mapped_column(String(80), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    instructions: Mapped[str] = mapped_column(Text, default="")
    avatar_color: Mapped[str] = mapped_column(String(20), default="indigo")
    # "provider:model", e.g. "anthropic:claude-sonnet-5-5" or "custom-<id>:llama3.2:latest".
    # Empty = DEFAULT_MODEL_ID.
    model_id: Mapped[str] = mapped_column(String(200), default="")
    # Used for the rest of a run when the model's provider is down, busy or over its limit before the
    # reply starts. Empty = none.
    backup_model_id: Mapped[str] = mapped_column(String(200), default="", server_default=text("''"))
    # Its own limits per task (each run): model steps and minutes. None: the server's (RUN_MAX_STEPS,
    # RUN_MAX_SECONDS). Owners and admins set them, like the budget: more steps cost more.
    max_steps: Mapped[int | None]
    max_minutes: Mapped[int | None]
    security_level: Mapped[str] = mapped_column(String(30), default="ask-before-acting")
    monthly_budget_usd: Mapped[int] = mapped_column(default=50)
    # Off: the bot neither recalls nor saves memories (what it already knows stays until forgotten).
    memory_enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    # "Have another AI check its work" (ADR 0041 §2). Off: no checker and no second opinions; what
    # BotDesk looks up by itself still shows on its receipts.
    checks_enabled: Mapped[bool] = mapped_column(default=True, server_default=true())
    # At its limit with its plan unfinished it goes on by itself, a few rounds at most (ADR 0054 §2).
    carries_on: Mapped[bool] = mapped_column(default=True, server_default=true())
    computer: Mapped[str] = mapped_column(String(20), default="browser", server_default=text("'browser'"))
    # "Use websites in a browser on this computer" (ADR 0058): where it works through a tool on a member's computer.
    # Owners, admins and whoever made the bot switch it on; BROWSER_ON_OWN_COMPUTERS stops it for every bot.
    browser_on_computer: Mapped[bool] = mapped_column(default=False, server_default=false())
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
