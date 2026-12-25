import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow

# What is known of how it works: nothing, its own description (which bots search), or a page people read.
DocsKind = Literal["none", "description", "page"]


class OwnApi(IdMixin, CreatedAtMixin, Base):
    """An app the organization connected by the address of its API and a key (ADR 0060).

    It is the plugin `api-<short_id>`: bots get its four tools through bindings, like any other plugin. The key is
    sealed by the credential vault in `encrypted_key` with the name it travels under, and never leaves the server
    except to `address` itself. `key_name` is that name where it's no secret (a header, a query parameter); a user
    name can be the key itself, so it's only sealed."""

    __tablename__ = "own_apis"
    __table_args__ = (UniqueConstraint("org_id", "name", name="uq_own_apis_org_id_name"),)

    org_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    short_id: Mapped[str] = mapped_column(String(16), unique=True)  # the plugin id is "api-<short_id>"
    name: Mapped[str] = mapped_column(String(80))
    address: Mapped[str] = mapped_column(String(2000))
    about: Mapped[str] = mapped_column(Text, default="")  # the admins' words for the bots
    key_kind: Mapped[str] = mapped_column(String(20), default="none")  # own_apis.key.KeyKind
    key_name: Mapped[str | None] = mapped_column(String(100))
    encrypted_key: Mapped[str | None] = mapped_column(Text)
    docs_url: Mapped[str | None] = mapped_column(String(2000))
    docs_kind: Mapped[str] = mapped_column(String(20), default="none")  # DocsKind
    docs_problem: Mapped[str | None] = mapped_column(Text)
    docs_read_at: Mapped[datetime | None]
    # What the API can do, by its own description (outside text). Up to a few MB: read only when a bot looks it up.
    operations: Mapped[list[dict[str, Any]]] = mapped_column(default=list, deferred=True)
    operation_count: Mapped[int] = mapped_column(default=0)
    operations_left_out: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)

    @property
    def plugin_id(self) -> str:
        return f"api-{self.short_id}"
