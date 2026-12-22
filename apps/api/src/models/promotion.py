import uuid
from datetime import datetime
from typing import Literal

from sqlalchemy import ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

# offered: the bot asked, nobody answered yet. accepted: yes, `rule_id` is what it may do.
# not-yet: it asks again after another streak. never: it doesn't ask again. withdrawn: corrected while
# the question was open. lost: a rule was taken back. setback: found wrong with no rule to take back.
PromotionStatus = Literal["offered", "accepted", "not-yet", "never", "withdrawn", "lost", "setback"]
# asked: a person had the bot ask again.
LostReason = Literal["denied", "edited", "undone", "found-wrong", "asked"]


class Promotion(IdMixin, CreatedAtMixin, Base):
    """One chapter of a bot's trust in one kind of action (ADR 0041 §3): it asked to do it by itself and
    what a person answered, or it lost that and why. The newest chapter is where things stand.

    Not a copy of the record: how often people approved, changed or denied is always worked out from
    the approvals. A kind of action is what an approval rule can say (`tool_name`, `command_prefix`,
    `connection_id`), and saying yes saves an ordinary one (ADR 0026)."""

    __tablename__ = "promotions"
    __table_args__ = (
        # At most one open question per bot, also when two people approve at the same moment.
        Index(
            "uq_promotions_one_open_per_bot",
            "bot_id",
            unique=True,
            postgresql_where=text("status = 'offered'"),
            sqlite_where=text("status = 'offered'"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    tool_name: Mapped[str] = mapped_column(String(120))
    command_prefix: Mapped[str | None] = mapped_column(String(200))
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(10))
    # How many approvals in a row it asked with, and who gave them all (empty: several people).
    approvals: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # Where it's said: under the approval that reached the streak, or the one that took it back, or
    # (an automatic action) in the chat of its call. People in that chat may answer.
    approval_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"), index=True)
    tool_execution_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("tool_executions.id", ondelete="SET NULL"))
    thread_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("threads.id", ondelete="SET NULL"))
    # Why it was lost, and what was wrong when someone said.
    reason: Mapped[str | None] = mapped_column(String(20))
    detail: Mapped[str | None] = mapped_column(Text)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("approval_rules.id", ondelete="SET NULL"))
    settled_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    settled_at: Mapped[datetime | None]
