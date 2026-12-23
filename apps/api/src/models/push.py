"""Notifications on people's phones and browsers (Web Push, ADR 0048)."""

import uuid

from sqlalchemy import ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import expression as sql

from src.core.database import Base, CreatedAtMixin, IdMixin


class PushKey(CreatedAtMixin, Base):
    """The server's own key pair for Web Push (VAPID). One row, made the first time it's needed."""

    __tablename__ = "push_keys"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)  # always 1
    public_key: Mapped[str] = mapped_column(String(120))
    encrypted_private_key: Mapped[str] = mapped_column(Text)


class PushSubscription(IdMixin, CreatedAtMixin, Base):
    """One device a person switched notifications on for: the address and keys its browser gave.

    It belongs to that device's sign-in, so signing out there (or everywhere, with a new password) ends
    it in the same moment."""

    __tablename__ = "push_subscriptions"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    session_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sessions.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(80))  # "iPhone", "Chrome on Windows"
    endpoint: Mapped[str] = mapped_column(String(1024), unique=True)
    p256dh: Mapped[str] = mapped_column(String(120))
    auth: Mapped[str] = mapped_column(String(40))


class PushNotice(IdMixin, CreatedAtMixin, Base):
    """One thing one person was told about, so nobody is told twice. The words aren't kept: they're put
    together when it's sent, from what is true then."""

    __tablename__ = "push_notices"
    __table_args__ = (UniqueConstraint("user_id", "kind", "subject_id", name="uq_push_notices_once_per_person"),)

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(String(20))  # services/push_service.NoticeKind
    subject_id: Mapped[uuid.UUID]  # the approval, the run, or the call that needs a check
    # What replaces what on the phone: two with the same tag never stand under each other.
    tag: Mapped[str] = mapped_column(String(80))


class PushSettings(Base):
    """What a person wants to hear about, on all their devices. No row: everything."""

    __tablename__ = "push_settings"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    approvals: Mapped[bool] = mapped_column(default=True, server_default=sql.true())
    finished: Mapped[bool] = mapped_column(default=True, server_default=sql.true())
    stuck: Mapped[bool] = mapped_column(default=True, server_default=sql.true())
