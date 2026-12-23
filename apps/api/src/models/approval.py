import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import Boolean, ForeignKey, Index, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin

ApprovalStatus = Literal["pending", "approved", "denied", "edited", "expired"]


class Approval(IdMixin, CreatedAtMixin, Base):
    """A run paused on a risky tool call, waiting for a person (ADR 0004 §3).

    Deciding is one conditional UPDATE (`status = 'pending'`), so two people clicking at once,
    or one double-click, can only decide it once. `edited` means approved with changed
    arguments, which are in `final_args`.
    """

    __tablename__ = "approvals"
    __table_args__ = (
        # The approvals inbox: an organization's pending approvals, newest first.
        Index("ix_approvals_org_id_status_created_at", "org_id", "status", "created_at"),
        # The Approvals history: every status (or by bot or chat), newest first, a page at a time.
        Index("ix_approvals_org_id_created_at", "org_id", "created_at"),
        # The every-minute expiry check: pending approvals past `expires_at`. Only pending ones are
        # in it, so it stays small however long the history grows.
        Index(
            "ix_approvals_pending_expires_at",
            "expires_at",
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))
    # One approval per tool call: preparing the call again finds this row.
    tool_execution_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("tool_executions.id", ondelete="CASCADE"), unique=True
    )
    tool_name: Mapped[str] = mapped_column(String(120))
    risk: Mapped[str] = mapped_column(String(20))
    title: Mapped[str] = mapped_column(String(200))  # "Send an email"
    summary: Mapped[str] = mapped_column(Text)  # "Send an email to sara@acme.dev: Launch"
    reason: Mapped[str] = mapped_column(Text)  # the policy's decision trace
    tainted: Mapped[bool] = mapped_column(Boolean, default=False)  # the run had read outside text
    args: Mapped[dict[str, Any]]  # what the bot asked to do
    final_args: Mapped[dict[str, Any] | None]  # what was approved (edited or not)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    decided_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    decided_at: Mapped[datetime | None]
    # What the person who denied it said was wrong, if they did. The bot is told, and the next card says it.
    note: Mapped[str | None] = mapped_column(Text)
    # Nobody answered in time = no (approvals fail closed). Checked when someone decides.
    expires_at: Mapped[datetime]
    # When the reminder email went (`approval_reminder_hours` after it was asked): one per approval.
    reminded_at: Mapped[datetime | None]
    # What another AI made of this action before a person decided (ADR 0041 §2): {"state": looking |
    # nothing_found | looks_wrong | unavailable, "sentence", "checker"}. People see only `looks_wrong`.
    # Empty: nobody was asked. Still "looking" a minute after it was asked: a restart cut it off.
    second_opinion: Mapped[dict[str, Any] | None]
    # The account the call would work on (ADR 0010 §9). Set once each bot's tools come with their
    # connection (bindings, roadmap slice 5.2); until then it stays empty.
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    # A local agent's permission question (ADR 0033): the turn that asked. Deciding it doesn't resume the
    # run (it waits for its desktop, which picks the decision up), and it can only be approved or denied.
    local_turn_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("local_turns.id", ondelete="CASCADE"), index=True
    )
