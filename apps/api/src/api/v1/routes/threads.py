import uuid
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, Query, status
from fastapi.sse import EventSourceResponse, ServerSentEvent

from src.api.deps import Db, OrgAccess, Runs
from src.api.keeps_nothing import keeps_nothing
from src.controllers import thread_controller
from src.schemas.run import ThreadRunsOut
from src.schemas.thread import (
    GroupIn,
    GroupPatchIn,
    LeadIn,
    MessageIn,
    MessageOut,
    OpenDmIn,
    ParticipantsIn,
    ParticipantType,
    SentMessageOut,
    ThreadOut,
)

router = APIRouter(prefix="/orgs/{org_id}/threads", tags=["threads"])


@router.get("")
async def list_threads(access: OrgAccess, db: Db) -> list[ThreadOut]:
    """Your chats in this organization, most recent first."""
    return await thread_controller.list_threads(db, access)


@router.post("/dm")
async def open_dm(body: OpenDmIn, access: OrgAccess, db: Db) -> ThreadOut:
    """Your chat with a bot. Returns the existing one, or starts it."""
    return await thread_controller.open_dm(db, access, body.bot_id)


@router.post("/groups", status_code=status.HTTP_201_CREATED)
async def create_group(body: GroupIn, access: OrgAccess, db: Db) -> ThreadOut:
    """A group chat with you plus the people and bots you pick. `leadBotId` (one of `botIds`)
    answers messages that mention no bot; left out, the first bot picked leads."""
    return await thread_controller.create_group(db, access, body)


@router.get("/{thread_id}")
async def get_thread(thread_id: uuid.UUID, access: OrgAccess, db: Db) -> ThreadOut:
    return await thread_controller.get_thread(db, access, thread_id)


@router.put("/{thread_id}/lead")
async def set_lead(thread_id: uuid.UUID, body: LeadIn, access: OrgAccess, db: Db, runs: Runs) -> ThreadOut:
    """Change a group's lead bot (one of its bots), or clear it with `botId: null`. The lead
    answers a message that mentions no bot. The group's creator, owners and admins may."""
    return await thread_controller.set_lead(db, access, runs, thread_id, body)


@router.patch("/{thread_id}")
async def rename_group(thread_id: uuid.UUID, body: GroupPatchIn, access: OrgAccess, db: Db, runs: Runs) -> ThreadOut:
    """Rename a group. Its creator, owners and admins may; a DM is named after its bot."""
    return await thread_controller.rename_group(db, access, runs, thread_id, body)


@router.post("/{thread_id}/participants")
async def add_participants(
    thread_id: uuid.UUID, body: ParticipantsIn, access: OrgAccess, db: Db, runs: Runs
) -> ThreadOut:
    """Add people and bots of the organization to a group (its creator, owners and admins).
    Everyone with the group open hears `thread_updated`."""
    return await thread_controller.add_participants(db, access, runs, thread_id, body)


@router.delete("/{thread_id}/participants/{kind}/{participant_id}")
async def remove_participant(
    thread_id: uuid.UUID, kind: ParticipantType, participant_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs
) -> ThreadOut:
    """Remove a person (`user`) or a bot from a group (its creator, owners and admins), or leave it
    (your own id: anyone in it). A person removed can't open it any more; removing the lead bot
    clears the lead. The last person leaving deletes the group (the answer shows it with no people)."""
    return await thread_controller.remove_participant(db, access, runs, thread_id, kind, participant_id)


@router.post("/{thread_id}/read", status_code=status.HTTP_204_NO_CONTENT)
@keeps_nothing
async def mark_read(thread_id: uuid.UUID, access: OrgAccess, db: Db) -> None:
    """You've read this chat up to now: its unread count drops to 0. The web calls it when you
    open a chat, and again when messages arrive while you're looking at it."""
    await thread_controller.mark_read(db, access, thread_id)


@router.get("/{thread_id}/messages")
async def list_messages(
    thread_id: uuid.UUID,
    access: OrgAccess,
    db: Db,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    before: datetime | None = None,
    before_id: Annotated[uuid.UUID | None, Query(alias="beforeId")] = None,
) -> list[MessageOut]:
    """Messages, oldest first. For older ones, pass the first message's `createdAt` as `before` and
    its `id` as `beforeId` (messages written at the same moment go by id, so none is skipped)."""
    return await thread_controller.list_messages(db, access, thread_id, limit=limit, before=before, before_id=before_id)


@router.post("/{thread_id}/messages", status_code=status.HTTP_201_CREATED)
async def post_message(thread_id: uuid.UUID, body: MessageIn, access: OrgAccess, db: Db, runs: Runs) -> SentMessageOut:
    """Send a message. In a group, the bots you @mention reply (no bot mentioned: the lead). In a
    DM, its bot replies; @mention another bot of the organization and it replies once as a guest.
    Returns at once with the ids of the runs it started; replies arrive on `/events`."""
    return await thread_controller.post_message(db, access, runs, thread_id, body)


@router.get("/{thread_id}/runs")
async def list_runs(thread_id: uuid.UUID, access: OrgAccess, db: Db, active: bool = False) -> ThreadRunsOut:
    """The chat's runs, newest first (at most 100). `active=true`: only the ones not finished
    (queued, running, waiting_approval, needs_attention), so a chat opened later can show
    them. Follow `/events?after={lastEventId}` from here and nothing is missed."""
    return await thread_controller.list_runs(db, access, thread_id, active=active)


async def _stream_start(
    thread_id: uuid.UUID,
    access: OrgAccess,
    db: Db,
    last_event_id: Annotated[str | None, Header()] = None,
    after: int | None = None,
) -> int:
    """Runs before the stream opens, so a chat you're not in gets a normal 404."""
    return await thread_controller.event_stream_start(db, access, thread_id, last_event_id=last_event_id, after=after)


@router.get("/{thread_id}/events", response_class=EventSourceResponse)
async def stream_events(
    thread_id: uuid.UUID,
    start: Annotated[int, Depends(_stream_start)],
    access: OrgAccess,
    runs: Runs,
    follow: bool = True,
) -> AsyncIterator[ServerSentEvent]:
    """Live updates for this chat (Server-Sent Events): replies streaming in, messages saved,
    runs starting and ending. A reconnect resumes after `Last-Event-ID`; `after` does the same
    on a first connection. `follow=false` sends what's saved and closes. Group changes arrive as
    `thread_updated`; the stream ends if you're removed from the group."""
    async for event in thread_controller.follow_events(
        runs, thread_id, user_id=access.user.id, after_id=start, follow=follow
    ):
        yield event
