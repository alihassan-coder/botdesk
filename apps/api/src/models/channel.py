"""Talking to bots from a messaging app (ADR 0063). A **channel** is such an app; the first one is Slack.

What arrived and what was sent is remembered by the other side's ids, never with its words: those are in the
chat's messages, like everything else people write."""

import uuid
from datetime import datetime
from typing import Any, Literal

from sqlalchemy import BigInteger, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text, true
from sqlalchemy.orm import Mapped, mapped_column

from src.core.database import Base, CreatedAtMixin, IdMixin, utcnow

ChannelKind = Literal["slack"]
# on: it works, as far as we know. broken: it can't go on without a person (`last_error` says why).
AppState = Literal["on", "broken"]
# reading: its files are still being fetched. done: a message in the chat, or a word like `help`. late: too old to
# answer. refused: the person was told why.
UpdateState = Literal["reading", "done", "late", "refused"]
# sending: about to go, or it isn't known whether it arrived. sent. gone: taken away again. refused: it can't be shown.
DeliveryState = Literal["sending", "sent", "gone", "refused"]
Subject = Literal["message", "file", "approval", "working", "ending", "greeting"]


class ChannelApp(IdMixin, CreatedAtMixin, Base):
    """An app over there that this server speaks through. For Slack: the one an organization made for itself."""

    __tablename__ = "channel_apps"
    __table_args__ = (UniqueConstraint("kind", "external_id", name="uq_channel_apps_kind_external_id"),)

    kind: Mapped[str] = mapped_column(String(20))
    external_id: Mapped[str] = mapped_column(String(120))  # Slack: "<workspace id>/<the app's bot id>"
    # Empty for an app that serves the whole server (Telegram's, later).
    org_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("organizations.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))  # the workspace's name
    about: Mapped[dict[str, Any]] = mapped_column(default=dict)  # ids and addresses there, none of them secret
    sealed_keys: Mapped[str] = mapped_column(Text)
    keys_version: Mapped[int] = mapped_column(Integer, default=1)  # a line opened with older keys closes
    state: Mapped[str] = mapped_column(String(20), default="on")  # AppState
    last_error: Mapped[str | None] = mapped_column(Text)
    # Since when somebody else seems to hold the same keys, and takes away part of the messages.
    shared_since: Mapped[datetime | None]
    # The organization's own switch, above each member's: may small things be approved from there?
    approvals: Mapped[bool] = mapped_column(default=True, server_default=true())
    last_heard_at: Mapped[datetime | None]
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))


class ChannelAccount(IdMixin, CreatedAtMixin, Base):
    """Which member somebody over there is. Made only by that person's own yes to a code from BotDesk."""

    __tablename__ = "channel_accounts"
    __table_args__ = (
        UniqueConstraint("channel_app_id", "external_user_id", name="uq_channel_accounts_app_external_user"),
        UniqueConstraint("channel_app_id", "user_id", name="uq_channel_accounts_app_user"),
    )

    channel_app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_apps.id", ondelete="CASCADE"))
    external_user_id: Mapped[str] = mapped_column(String(64))
    external_team_id: Mapped[str] = mapped_column(String(64))
    external_dm_id: Mapped[str] = mapped_column(String(64))  # their private conversation with the app
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    shown_name: Mapped[str] = mapped_column(String(200), default="")  # only shown back to them, never trusted
    # Who answers a new message that names nobody. Empty: the Manager, else the first bot hired.
    first_bot_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("bots.id", ondelete="SET NULL"))
    may_approve: Mapped[bool] = mapped_column(default=True, server_default=true())
    # By the other side's clock: what they wrote before it, they wrote as a stranger.
    linked_at: Mapped[datetime] = mapped_column(default=utcnow)


class ChannelLinkCode(IdMixin, CreatedAtMixin, Base):
    """An open code: whoever sends it from over there may say they are this member. Once, for ten minutes."""

    __tablename__ = "channel_link_codes"
    __table_args__ = (UniqueConstraint("channel_app_id", "user_id", name="uq_channel_link_codes_app_user"),)

    channel_app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_apps.id", ondelete="CASCADE"))
    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    expires_at: Mapped[datetime]
    claimed_by: Mapped[str | None] = mapped_column(String(64))  # who sent it; only they can press Yes


class ChannelChat(IdMixin, CreatedAtMixin, Base):
    """One thread over there is one chat here."""

    __tablename__ = "channel_chats"
    __table_args__ = (
        UniqueConstraint("channel_app_id", "external_chat_id", "external_thread_id", name="uq_channel_chats_thread"),
    )

    channel_app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_apps.id", ondelete="CASCADE"))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_accounts.id", ondelete="CASCADE"), index=True)
    thread_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("threads.id", ondelete="CASCADE"), unique=True)
    external_chat_id: Mapped[str] = mapped_column(String(64))
    # Empty until the first message there opens the thread (a routine's chat starts here, not there).
    external_thread_id: Mapped[str | None] = mapped_column(String(64))
    # The last `run_events` id that was looked at: what comes after it still has to go out.
    sent_up_to: Mapped[int] = mapped_column(BigInteger, default=0, server_default=text("0"))
    last_used_at: Mapped[datetime] = mapped_column(default=utcnow)
    # After trouble over there: not before this moment. How often it failed in a row decides the wait.
    try_at: Mapped[datetime | None]
    failures: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))


class ChannelUpdate(IdMixin, CreatedAtMixin, Base):
    """Something a member wrote there, by its id. A second one with the same id is a repeat."""

    __tablename__ = "channel_updates"
    __table_args__ = (
        UniqueConstraint(
            "channel_app_id", "external_chat_id", "external_message_id", name="uq_channel_updates_message"
        ),
        Index("ix_channel_updates_created_at", "created_at"),
    )

    channel_app_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_apps.id", ondelete="CASCADE"))
    external_chat_id: Mapped[str] = mapped_column(String(64))
    external_message_id: Mapped[str] = mapped_column(String(64))
    external_thread_id: Mapped[str | None] = mapped_column(String(64))
    account_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_accounts.id", ondelete="CASCADE"), index=True)
    state: Mapped[str] = mapped_column(String(20), default="done")  # UpdateState


class ChannelDelivery(IdMixin, CreatedAtMixin, Base):
    """One message of ours over there. Saved before it's sent, so that after a crash we know to look for it."""

    __tablename__ = "channel_deliveries"
    __table_args__ = (
        UniqueConstraint("chat_id", "subject", "subject_id", "part", name="uq_channel_deliveries_once"),
        Index("ix_channel_deliveries_created_at", "created_at"),
    )

    chat_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("channel_chats.id", ondelete="CASCADE"))
    subject: Mapped[str] = mapped_column(String(20))  # Subject
    subject_id: Mapped[uuid.UUID]  # the message, file, approval or run it is about
    part: Mapped[int] = mapped_column(Integer, default=0)
    mark: Mapped[str] = mapped_column(String(64))  # a random number it carries unseen, to find it by
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    state: Mapped[str] = mapped_column(String(20), default="sending")  # DeliveryState
    external_message_id: Mapped[str | None] = mapped_column(String(64))
    # A file that was handed over but not yet shown in the thread: finishing it works only once.
    external_file_id: Mapped[str | None] = mapped_column(String(64))
    attempt: Mapped[int] = mapped_column(Integer, default=0)
    updated_at: Mapped[datetime] = mapped_column(default=utcnow, onupdate=utcnow)
