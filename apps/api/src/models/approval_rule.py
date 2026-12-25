import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin


class ApprovalRule(IdMixin, CreatedAtMixin, Base):
    """Always allow (ADR 0026): a person's approval given in advance, for one bot.

    It names a tool, or for a command tool the words its commands start with (`command_prefix`),
    and the account it was saved on (`connection_id`; none when the tool had no account). Saved
    while approving, by whoever could decide that approval. The fixed limits (ADR 0004) are
    checked when a call is prepared (`runtime.approval_rules`), not only when a rule is saved.
    """

    __tablename__ = "approval_rules"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    # Read for every step of a run (with its toolset), and listed in the bot's details.
    bot_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"), index=True)
    tool_name: Mapped[str] = mapped_column(String(120))
    command_prefix: Mapped[str | None] = mapped_column(String(200))
    # The account it covers: when that connection goes, so does the rule.
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="CASCADE"))
    # For a command of a member's own AI tool (ADR 0056): the computer it's for, always the one of whoever saved
    # it. `command_prefix` is then a project's script or a whole command (`runtime.local_rules`).
    desktop_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("desktops.id", ondelete="CASCADE"))
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    # The approval it was saved with, to show where it came from.
    approval_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("approvals.id", ondelete="SET NULL"))
