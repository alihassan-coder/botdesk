import uuid

from sqlalchemy import BigInteger, ForeignKey, LargeBinary, String
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base


class FileBlob(Base):
    """A file's bytes in the built-in storage (ADR 0039), by organization and key. Only
    `storage/database.py` reads or writes them; `files` stays the list of record (and `file_versions`
    of what bots replaced), so listing files never loads bytes. Removing the organization removes them."""

    __tablename__ = "file_blobs"

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), primary_key=True)
    storage_key: Mapped[str] = mapped_column(String(600), primary_key=True)
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    data: Mapped[bytes] = mapped_column(LargeBinary, deferred=True)
