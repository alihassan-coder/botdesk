import uuid

from sqlalchemy import BigInteger, ForeignKey, Index, String, false
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin


class FileVersion(IdMixin, CreatedAtMixin, Base):
    """What a file held before a bot replaced or deleted it (ADR 0051), so a person can undo that. The bytes
    are in the storage the file was in, under a key of their own (`botdesk/_replaced/…`). `created_at` is when
    it was replaced: it goes 30 days later, sooner when there are newer ones of the same file or the space is
    needed (`services/file_history.py`).

    Everything needed to put the file back as it was: `file_id` is the file's id then (messages that carry the
    file name it), `run_id` and `user_id` who had saved it. `spare`: no action of a bot goes by it. It's what an
    undo itself replaced, so it goes first."""

    __tablename__ = "file_versions"
    __table_args__ = (
        Index("ix_file_versions_org_id_bot_id_path", "org_id", "bot_id", "path"),
        Index("ix_file_versions_created_at", "created_at"),
    )

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"))
    bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id", ondelete="CASCADE"))  # empty: shared
    path: Mapped[str] = mapped_column(String(300))
    file_id: Mapped[uuid.UUID]
    storage_key: Mapped[str] = mapped_column(String(600))
    storage: Mapped[str] = mapped_column(String(400))
    content_type: Mapped[str] = mapped_column(String(120))
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    run_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("runs.id", ondelete="SET NULL"))
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    spare: Mapped[bool] = mapped_column(default=False, server_default=false())
