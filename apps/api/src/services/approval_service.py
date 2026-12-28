"""Approvals: seeing them, and deciding them exactly once (ADR 0004 §3).

Who may see and decide: members of the organization who are in the approval's chat, the same people who can
see the run (a DM stays private to its member). A call through a member's own connection is decided only by
that member (slice 5.2): anyone else gets 403, and so is a local agent's own question (ADR 0033), which only
the member whose computer it runs on decides, and only by approving or denying it. A local agent's call to
one of BotDesk's tools (ADR 0036) is decided like any bot's. Deciding is one conditional UPDATE on
`status = 'pending'`; whoever doesn't win gets 409. Callers own the transaction.
"""

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, cast

from botdesk_plugin_sdk import RISK_CLASSES, RiskClass, show_hidden
from pydantic import ValidationError
from sqlalchemy import Select, and_, exists, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.database import as_utc, utcnow
from src.core.errors import BadRequest, Conflict, Forbidden, NotFound
from src.models import (
    Approval,
    ApprovalPicture,
    Bot,
    Connection,
    Desktop,
    LocalTurn,
    Membership,
    Run,
    ThreadParticipant,
    ToolExecution,
    User,
)
from src.models.approval import ApprovalStatus
from src.models.desktop import LOCAL_AGENTS, LOCAL_TOOL_PREFIX
from src.plugins.platform import PLATFORM_PLUGIN_ID
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.runtime import approval_rules, local_rules
from src.runtime.policy import READ_TRACE
from src.schemas.approval import (
    PAGE_WORDS,
    AlwaysAllowOffer,
    ApprovalDesktop,
    ApprovalOut,
    ApprovalRecordOut,
    Decider,
    HeldRequest,
    PreviewLine,
    PromotionOut,
    RememberIn,
    SecondOpinion,
)
from src.services import approval_rule_service
from src.services.tool_execution_service import args_hash

LIST_LIMIT = 100
ALREADY_DECIDED = "This approval was already decided."
EXPIRED = "This approval expired, so the bot didn't do it."
NOT_FOUND = "This approval doesn't exist."
NO_PICTURE = "There's no picture with this approval."
NOT_YOUR_ACCOUNT = "Only the member whose account this uses can decide it."
NOT_YOUR_REQUEST = "Only the person who asked can decide this: here the bot acts with their rights."
TOOL_GONE = "This tool isn't available any more."
LOCAL_AS_IT_IS = "What a local agent asks can't be changed: approve or deny it."
NOT_ALL_SHOWN = (
    "BotDesk can't show all of what this would send, so it can't be approved. "
    "Do it yourself in the bot's browser window, or deny it."
)
NOT_YOUR_COMPUTER = "Only the member whose computer this runs on can decide it."
ALWAYS_ALLOW_NEEDS_APPROVE = "Always allow goes with Approve."
NOTE_NEEDS_DENY = "Say what was wrong with Deny."
TOO_LONG_TO_EDIT = "It holds a number too long to edit here: it would change. Approve or deny it as it is."
MAX_WHOLE_NUMBER = 2**53 - 1  # the longest that every browser keeps exactly
# What the paused run is told when it carries on (the model reads these).
DENIED_MESSAGE = "A person denied this action, so it wasn't done. Don't try it again without asking."
EXPIRED_MESSAGE = "Nobody approved this action in time, so it wasn't done."
EXPIRE_BATCH = 100  # approvals the expiry job handles per tick


@dataclass(frozen=True)
class ApprovalView:
    approval: Approval
    decider: Decider | None
    desktop: ApprovalDesktop | None = None  # asked by a local agent: the computer it runs on
    has_picture: bool = False


def _with_decider_and_desktop() -> Select[Approval, uuid.UUID, str, uuid.UUID | None, str, str, bool]:
    """Approvals with who decided them and, for one a local agent asked for, its turn's desktop and agent, and whether
    there's a picture."""
    has_picture = exists().where(ApprovalPicture.approval_id == Approval.id)
    return (
        select(Approval, User.id, User.name, LocalTurn.desktop_id, Desktop.name, LocalTurn.agent, has_picture)
        .outerjoin(User, User.id == Approval.decided_by)
        .outerjoin(LocalTurn, LocalTurn.id == Approval.local_turn_id)
        .outerjoin(Desktop, Desktop.id == LocalTurn.desktop_id)
    )


def _visible_to(
    org_id: uuid.UUID, user_id: uuid.UUID
) -> Select[Approval, uuid.UUID, str, uuid.UUID | None, str, str, bool]:
    """Approvals in this organization, in chats this person is in, with who decided them (one query)."""
    in_chat = exists().where(
        ThreadParticipant.thread_id == Approval.thread_id,
        ThreadParticipant.participant_type == "user",
        ThreadParticipant.participant_id == user_id,
    )
    return _with_decider_and_desktop().where(Approval.org_id == org_id, in_chat)


def _view(row: Any) -> ApprovalView:
    approval, decider_id, decider_name, desktop_id, desktop_name, agent, has_picture = row
    decider = Decider(id=decider_id, name=decider_name) if decider_id else None
    desktop = None
    if approval.local_turn_id is not None:
        desktop = ApprovalDesktop(
            id=desktop_id,
            name=desktop_name or "A computer that was unlinked",
            agent=agent or "",
            agent_name=LOCAL_AGENTS.get(agent or "", agent or "A local agent"),
        )
    return ApprovalView(approval=approval, decider=decider, desktop=desktop, has_picture=has_picture)


async def list_approvals(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user_id: uuid.UUID,
    status: ApprovalStatus | None = "pending",
    bot_id: uuid.UUID | None = None,
    thread_id: uuid.UUID | None = None,
    limit: int = LIST_LIMIT,
    before: datetime | None = None,
    before_id: uuid.UUID | None = None,
) -> list[ApprovalView]:
    """Newest first. `status=None` lists every status. Page back with `before` and `before_id`, the
    last one you have: ties on the time go by id, as for messages, so none is ever skipped."""
    query = _visible_to(org_id, user_id)
    if status:
        query = query.where(Approval.status == status)
    if bot_id:
        query = query.where(Approval.bot_id == bot_id)
    if thread_id:
        query = query.where(Approval.thread_id == thread_id)
    if before and before_id:
        query = query.where(
            or_(Approval.created_at < before, and_(Approval.created_at == before, Approval.id < before_id))
        )
    elif before:
        query = query.where(Approval.created_at < before)
    rows = await db.execute(query.order_by(Approval.created_at.desc(), Approval.id.desc()).limit(limit))
    return [_view(row) for row in rows]


async def get_approval(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, approval_id: uuid.UUID
) -> ApprovalView:
    row = (await db.execute(_visible_to(org_id, user_id).where(Approval.id == approval_id))).first()
    if row is None:
        raise NotFound(NOT_FOUND)
    return _view(row)


async def picture_of(db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, approval_id: uuid.UUID) -> bytes:
    """The bot's browser window as it was when it asked (ADR 0064): the person's own sites, signed in. Only for
    whoever may decide it, also after they did."""
    approval = (await get_approval(db, org_id=org_id, user_id=user_id, approval_id=approval_id)).approval
    if refusal := await refuses(db, approval, user_id):
        raise Forbidden(refusal)
    picture = await db.scalar(select(ApprovalPicture.data).where(ApprovalPicture.approval_id == approval.id))
    if picture is None:
        raise NotFound(NO_PICTURE)
    return picture


async def view_by_id(db: AsyncSession, approval_id: uuid.UUID) -> ApprovalView:
    """For the run itself (no person asking): the approval and who decided it."""
    query = (
        _with_decider_and_desktop()
        .where(Approval.id == approval_id)
        .execution_options(populate_existing=True)  # just updated: read the new values
    )
    return _view((await db.execute(query)).one())


@dataclass(frozen=True)
class Decided:
    view: ApprovalView
    expired: bool  # it had run out of time: the run is told "no", and the caller answers 409


def summarize(tool: RegisteredTool, args: dict[str, Any]) -> str:
    """The card's one-line summary of a call with these arguments. Used when the approval is
    asked for and again after an edit, so the summary always matches what will run."""
    return tool.spec.summary(tool.spec.args_model.model_validate(args))


@dataclass(frozen=True)
class _Edited:
    args: dict[str, Any]
    summary: str
    risk: RiskClass  # what is recorded: never less than what was asked for


def _checked_args(registry: ToolRegistry, approval: Approval, edited: dict[str, Any]) -> _Edited:
    """The edited arguments, validated, and what the card and the record say of them."""
    if _holds_a_number_too_long(approval.args):
        raise BadRequest(TOO_LONG_TO_EDIT)
    tool = registry.get(approval.tool_name)
    if tool is None:
        raise Conflict(TOOL_GONE)
    try:
        checked = tool.spec.args_model.model_validate(edited)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'args'}: {e['msg']}" for e in error.errors())
        raise BadRequest(f"Those changes don't fit this action: {problems}") from error
    args = checked.model_dump(mode="json")
    risk = max(cast("RiskClass", approval.risk), tool.spec.risk_with(checked), key=RISK_CLASSES.index)
    return _Edited(args, summarize(tool, args), risk)


def _holds_a_number_too_long(value: Any) -> bool:
    """One that a browser can't keep as it is: an edit would send another number back (`lib/args-form.ts`)."""
    if isinstance(value, dict | list):
        return any(_holds_a_number_too_long(each) for each in (value.values() if isinstance(value, dict) else value))
    return isinstance(value, int | float) and abs(value) > MAX_WHOLE_NUMBER


async def decide(
    db: AsyncSession,
    *,
    org_id: uuid.UUID,
    user: User,
    approval_id: uuid.UUID,
    approve: bool,
    edited_args: dict[str, Any] | None,
    registry: ToolRegistry,
    remember: RememberIn | None = None,
    note: str | None = None,
) -> Decided:
    """Approve (maybe with edited arguments) or deny. Only a pending approval can be decided,
    and only once, even when two people click at the same moment. `remember`: approve and always
    allow (ADR 0026); the rule is checked before anything is decided and saved with the decision.
    `note`: with a denial, what was wrong."""
    approval = (await get_approval(db, org_id=org_id, user_id=user.id, approval_id=approval_id)).approval
    if refusal := await refuses(db, approval, user.id):
        raise Forbidden(refusal)
    agents_own = _is_agents_own(approval)
    if agents_own and edited_args is not None:
        raise BadRequest(LOCAL_AS_IT_IS)
    if approval.status != "pending":
        raise Conflict(ALREADY_DECIDED)
    if remember is not None and not approve:
        raise BadRequest(ALWAYS_ALLOW_NEEDS_APPROVE)
    note = (note or "").strip() or None
    if note is not None and approve:
        raise BadRequest(NOTE_NEEDS_DENY)

    if as_utc(approval.expires_at) <= utcnow():
        if not await _settle(db, approval, status="expired", user_id=None, final_args=None):
            raise Conflict(ALREADY_DECIDED)
        return Decided(view=await view_by_id(db, approval.id), expired=True)

    if approve and agents_own and any(each.raw is not None for each in _sends(approval.args)):
        raise BadRequest(NOT_ALL_SHOWN)
    final_args, summary, risk = approval.args, approval.summary, approval.risk
    if approve and edited_args is not None:
        edited = _checked_args(registry, approval, edited_args)
        final_args, summary, risk = edited.args, edited.summary, edited.risk
    command_prefix: str | None = None
    if remember is not None and agents_own:
        covered = approval_rule_service.coverable(approval)
    elif remember is not None:
        tool = registry.get(approval.tool_name)
        if tool is None:
            raise Conflict(TOOL_GONE)
        command_prefix = approval_rule_service.checked_prefix(tool, final_args, remember.command_prefix)
    status: ApprovalStatus = "denied"
    if approve:
        status = "edited" if final_args != approval.args else "approved"
    settled = await _settle(
        db,
        approval,
        status=status,
        user_id=user.id,
        final_args=final_args if approve else None,
        summary=summary if status == "edited" else None,
        risk=risk if status == "edited" else None,
        note=note,
    )
    if not settled:
        raise Conflict(ALREADY_DECIDED)
    if agents_own and not approve:
        await approval_rule_service.denied_on_computer(db, approval)
    if remember is not None and agents_own:
        await approval_rule_service.save_for_computer(
            db, approval, user_id=user.id, covered=covered, wanted=remember.command_prefix
        )
    elif remember is not None:
        await approval_rule_service.save(
            db,
            approval_rules.Kind(approval.tool_name, command_prefix, approval.connection_id),
            org_id=approval.org_id,
            bot_id=approval.bot_id,
            approval_id=approval.id,
            user_id=user.id,
        )
    return Decided(view=await view_by_id(db, approval.id), expired=False)


async def _only_theirs(db: AsyncSession, asked: Approval | ToolExecution) -> list[tuple[uuid.UUID | None, str]]:
    """Whose yes it needs, when not just anyone's in the chat, and what the others are told. The one place
    that says so: `decide` refuses by it, `who_decides` tells people by it, Home lists by it (`may_decide`), and
    whoever may say yes to a call may undo it too (ADR 0051), also one that ran without asking.

    - A member's own account: that member (`require_may_decide`).
    - The Manager's BotDesk tools act with the rights of the person who asked (ADR 0029): that person, so
      nobody else can approve an action that would run with their rights.
    - A local agent's question, or what it read on the computer it works on (ADR 0033, 0042): the person the
      run works for. It works on their computer, and its teammates' runs keep them."""
    only: list[tuple[uuid.UUID | None, str]] = []
    if (owner := await accounts_owner(db, asked.connection_id)) is not None:
        only.append((owner, NOT_YOUR_ACCOUNT))
    requester = await db.scalar(select(Run.requester_id).where(Run.id == asked.run_id))
    if asked.tool_name.startswith(f"{PLATFORM_PLUGIN_ID}."):
        only.append((requester, NOT_YOUR_REQUEST))
    if _is_agents_own(asked) or _asks_for_what_was_read(asked):
        only.append((requester, NOT_YOUR_COMPUTER))
    return only


async def refuses(db: AsyncSession, asked: Approval | ToolExecution, user_id: uuid.UUID) -> str | None:
    """Why this member, who is in the chat, has no say in it, or None."""
    return next((not_yours for member, not_yours in await _only_theirs(db, asked) if member != user_id), None)


async def may_decide(db: AsyncSession, approval: Approval, user_id: uuid.UUID) -> bool:
    """Whether `decide` would take this member's answer, when they're in the chat."""
    return await refuses(db, approval, user_id) is None


async def runs_nobody_can_decide(
    db: AsyncSession, *, org_id: uuid.UUID, user_id: uuid.UUID, thread_id: uuid.UUID | None
) -> list[uuid.UUID]:
    """The runs this person asked for, in one chat or (None) in all of the organization's, that wait for an
    approval nobody who is still in the chat may give: what they leave behind when they leave it."""
    query = (
        select(Approval)
        .join(Run, Run.id == Approval.run_id)
        .where(Approval.org_id == org_id, Approval.status == "pending", Run.requester_id == user_id)
        .order_by(Approval.created_at, Approval.id)
    )
    if thread_id is not None:
        query = query.where(Approval.thread_id == thread_id)
    left: list[uuid.UUID] = []
    for approval in (await db.scalars(query)).all():
        people = await db.scalars(
            select(ThreadParticipant.participant_id)
            .join(Membership, Membership.user_id == ThreadParticipant.participant_id)
            .where(
                Membership.org_id == org_id,
                ThreadParticipant.thread_id == approval.thread_id,
                ThreadParticipant.participant_type == "user",
            )
        )
        if not any([await may_decide(db, approval, person) for person in people.all()]):
            left.append(approval.run_id)
    return left


def _is_agents_own(asked: Approval | ToolExecution) -> bool:
    """A local agent's question about its own tool, on its member's computer, and not a call to one of
    BotDesk's tools from a local turn (ADR 0036)."""
    from_a_turn = isinstance(asked, ToolExecution) or asked.local_turn_id is not None
    return from_a_turn and asked.tool_name.startswith(LOCAL_TOOL_PREFIX)


def _asks_for_what_was_read(asked: Approval | ToolExecution) -> bool:
    """A call that could send out what a local agent read on its member's computer (ADR 0042): that agent's own,
    or a teammate's it handed the work to or mentioned. What may go out is that member's, so only they say yes."""
    return READ_TRACE in (asked.decision_trace if isinstance(asked, ToolExecution) else asked.reason)


async def require_may_decide(db: AsyncSession, connection_id: uuid.UUID | None, user_id: uuid.UUID) -> None:
    """A call through a member-owned connection acts as that member: only they decide it (its
    approval, or whether it was done when its run needs attention). Calls through a bot's or the
    organization's connection keep the chat's rule (its members)."""
    owner = await accounts_owner(db, connection_id)
    if owner is not None and owner != user_id:
        raise Forbidden(NOT_YOUR_ACCOUNT)


async def accounts_owner(db: AsyncSession, connection_id: uuid.UUID | None) -> uuid.UUID | None:
    """The member whose own account this connection is; None for a bot's or the organization's (or none)."""
    if connection_id is None:
        return None
    return await db.scalar(
        select(Connection.owner_user_id).where(Connection.id == connection_id, Connection.owner_kind == "member")
    )


@dataclass(frozen=True)
class Person:
    id: uuid.UUID
    email: str
    name: str


async def who_decides(db: AsyncSession, approval: Approval) -> list[Person]:
    """Who to tell that it waits (the reminder email, a phone notification): the person the run acts for,
    else the others in its chat, and only those who can open and decide it: still in the organization and the
    chat, and where only one member may say yes (`_only_theirs`), that member."""
    requester = await db.scalar(select(Run.requester_id).where(Run.id == approval.run_id))
    only = [member for member, _ in await _only_theirs(db, approval)]
    rows = await db.execute(
        select(User.id, User.email, User.name)
        .join(Membership, and_(Membership.user_id == User.id, Membership.org_id == approval.org_id))
        .join(
            ThreadParticipant,
            and_(
                ThreadParticipant.thread_id == approval.thread_id,
                ThreadParticipant.participant_type == "user",
                ThreadParticipant.participant_id == User.id,
            ),
        )
        .order_by(User.created_at, User.id)
    )
    can = [Person(*row) for row in rows if all(row.id == one for one in only)]
    return [person for person in can if person.id == requester] or can


async def _settle(
    db: AsyncSession,
    approval: Approval,
    *,
    status: ApprovalStatus,
    user_id: uuid.UUID | None,
    final_args: dict[str, Any] | None,
    summary: str | None = None,
    risk: str | None = None,
    note: str | None = None,
) -> bool:
    """The atomic part: pending → `status`, and the tool call becomes ready to run (with the
    approved arguments) or denied. An edit also replaces the summary and may raise the risk, so the card and the
    records describe what runs. False if someone else decided first."""
    values: dict[str, Any] = {"status": status, "decided_by": user_id, "decided_at": utcnow(), "final_args": final_args}
    if summary is not None:
        values["summary"] = summary
    if risk is not None:
        values["risk"] = risk
    if note is not None:
        values["note"] = note
    won = await db.execute(
        update(Approval)
        .where(Approval.id == approval.id, Approval.status == "pending")
        .values(**values)
        .returning(Approval.id)
    )
    if won.first() is None:
        return False
    await _settle_tool_call(db, approval.tool_execution_id, final_args, risk)
    return True


async def _settle_tool_call(
    db: AsyncSession, execution_id: uuid.UUID, approved_args: dict[str, Any] | None, risk: str | None
) -> None:
    waiting = (ToolExecution.id == execution_id, ToolExecution.status == "waiting_approval")
    if approved_args is None:
        await db.execute(
            update(ToolExecution).where(*waiting).values(status="denied", error="Not approved.", finished_at=utcnow())
        )
        return
    await db.execute(
        update(ToolExecution)
        .where(*waiting)
        .values(
            status="ready",
            args=approved_args,
            args_hash=args_hash(approved_args),
            **({"risk": risk} if risk is not None else {}),
        )
    )


async def answer_to(db: AsyncSession, approval_id: uuid.UUID) -> dict[str, Any] | None:
    """What a run paused on this approval continues with (`resume_answer`)."""
    row = (await db.execute(select(Approval.status, Approval.note).where(Approval.id == approval_id))).first()
    return resume_answer(row.status, row.note) if row else resume_answer(None)


def resume_answer(status: str | None, note: str | None = None) -> dict[str, Any] | None:
    """What a paused run continues with, from its approval's status: `{"approved", "message"}`.
    None while nobody has decided. Expired counts as no; so does an approval that's gone. `note`: what
    the person who denied it said was wrong, so the bot can put it right; or why it expired early."""
    if status == "pending":
        return None
    if status in ("approved", "edited"):
        return {"approved": True, "message": None}
    if status != "denied":
        return {"approved": False, "message": f"{EXPIRED_MESSAGE} {note}" if note else EXPIRED_MESSAGE}
    return {"approved": False, "message": f"{DENIED_MESSAGE} They said: {note}" if note else DENIED_MESSAGE}


async def overdue(db: AsyncSession, *, limit: int = EXPIRE_BATCH) -> list[uuid.UUID]:
    """Pending approvals past their `expires_at`, oldest first."""
    rows = await db.scalars(
        select(Approval.id)
        .where(Approval.status == "pending", Approval.expires_at <= utcnow())
        .order_by(Approval.expires_at)
        .limit(limit)
    )
    return list(rows)


async def next_expiry(db: AsyncSession, after: datetime) -> datetime | None:
    """When the next pending approval expires, later than `after` (`overdue` finds it from then on)."""
    query = select(func.min(Approval.expires_at)).where(Approval.status == "pending", Approval.expires_at > after)
    return await db.scalar(query)


REMIND_BATCH = 50


@dataclass(frozen=True)
class Reminder:
    """One approval's reminder email: who it goes to, and what it says."""

    approval_id: uuid.UUID
    thread_id: uuid.UUID
    bot_name: str
    title: str
    summary: str
    expires_at: datetime
    to: list[tuple[str, str]]  # (email, name)


async def due_reminders(db: AsyncSession, *, hours: int, limit: int = REMIND_BATCH) -> list[uuid.UUID]:
    """Approvals still pending `hours` after they were asked, not reminded yet and not expired, oldest first."""
    now = utcnow()
    rows = await db.scalars(
        select(Approval.id)
        .where(
            Approval.status == "pending",
            Approval.reminded_at.is_(None),
            Approval.created_at <= now - timedelta(hours=hours),
            Approval.expires_at > now,
        )
        .order_by(Approval.created_at)
        .limit(limit)
    )
    return list(rows)


async def next_reminder(db: AsyncSession, after: datetime, *, hours: int) -> datetime | None:
    """When `due_reminders` finds something next, later than `after`."""
    wait = timedelta(hours=hours)
    asked = await db.scalar(
        select(func.min(Approval.created_at)).where(
            Approval.status == "pending", Approval.reminded_at.is_(None), Approval.created_at > after - wait
        )
    )
    return asked + wait if asked is not None else None


async def take_reminder(db: AsyncSession, approval_id: uuid.UUID) -> Reminder | None:
    """Mark the approval reminded (once, whoever else is sending reminders: at most once, so a send that
    fails isn't tried again) and say who to email (`who_decides`). None: it was decided, reminded or
    expired meanwhile, or nobody can decide it. The caller commits, then sends."""
    marked = await db.execute(
        update(Approval)
        .where(Approval.id == approval_id, Approval.status == "pending", Approval.reminded_at.is_(None))
        .values(reminded_at=utcnow())
        .returning(Approval.id)
    )
    if marked.first() is None:
        return None
    approval = await db.get_one(Approval, approval_id, populate_existing=True)
    to = await who_decides(db, approval)
    if not to:
        return None
    bot_name = await db.scalar(select(Bot.name).where(Bot.id == approval.bot_id)) or "A bot"
    return Reminder(
        approval_id=approval_id,
        thread_id=approval.thread_id,
        bot_name=bot_name,
        title=approval.title,
        summary=approval.summary,
        expires_at=approval.expires_at,
        to=[(person.email, person.name) for person in to],
    )


async def expire(db: AsyncSession, approval_id: uuid.UUID, *, why: str | None = None) -> bool:
    """Nobody answered in time: pending → expired, and its tool call is denied. `why`: what closed it early, for
    people and the bot. False if someone decided it first. The caller commits."""
    approval = await db.get(Approval, approval_id)
    if approval is None or approval.status != "pending":
        return False
    return await _settle(db, approval, status="expired", user_id=None, final_args=None, note=why)


async def expire_for_run(db: AsyncSession, run_id: uuid.UUID) -> list[uuid.UUID]:
    """A run that stops (Stop pressed) can't use its pending approvals any more."""
    pending = list(await db.scalars(select(Approval).where(Approval.run_id == run_id, Approval.status == "pending")))
    return [
        approval.id
        for approval in pending
        if await _settle(db, approval, status="expired", user_id=None, final_args=None)
    ]


# Of a question about the bot's browser: what only the app and the policy go by, and what the card shows by itself.
_NOT_IN_PREVIEW = frozenset({"step", "link", "filled", "sends", "refused_before", *PAGE_WORDS})


def _filled(asked: dict[str, Any]) -> list[PreviewLine]:
    fields = asked.get("filled", [])
    return [PreviewLine(label=show_hidden(field["label"]), value=show_hidden(field["value"])) for field in fields]


def _sends(asked: dict[str, Any]) -> list[HeldRequest]:
    held = [HeldRequest.model_validate(each) for each in asked.get("sends", [])]
    for each in held:
        each.method, each.address = show_hidden(each.method), show_hidden(each.address)
        each.raw = None if each.raw is None else show_hidden(each.raw)
        for field in each.fields:
            field.label, field.value = show_hidden(field.label), show_hidden(field.value)
    return held


def _page_words(asked: dict[str, Any]) -> list[PreviewLine]:
    """What a page says, under BotDesk's names for it: never beside what BotDesk says itself."""
    return [
        PreviewLine(label=label, value=show_hidden(asked[name]))
        for name, label in PAGE_WORDS.items()
        if asked.get(name)
    ]


def _preview(args: dict[str, Any]) -> list[PreviewLine]:
    return [
        PreviewLine(
            label=key.replace("_", " ").capitalize(),
            value=show_hidden(_as_text(value)),
        )
        for key, value in args.items()
    ]


def _as_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False) if isinstance(value, dict | list) else str(value)


def approval_out(
    view: ApprovalView,
    registry: ToolRegistry,
    *,
    record: ApprovalRecordOut | None = None,
    promotion: PromotionOut | None = None,
) -> ApprovalOut:
    """`record` and `promotion`: what `trust_service.for_approvals` says to the person asking."""
    approval = view.approval
    # A local agent's own tools are never BotDesk's (a plugin can't lend them a schema or a rule).
    agents_own = _is_agents_own(approval)
    tool = None if agents_own else registry.get(approval.tool_name)
    asked = approval.final_args or approval.args
    in_its_browser = asked if local_rules.is_in_its_browser(approval.tool_name) else {}
    if in_its_browser:
        asked = {name: value for name, value in asked.items() if name not in _NOT_IN_PREVIEW}
    return ApprovalOut(
        id=approval.id,
        run_id=approval.run_id,
        thread_id=approval.thread_id,
        bot_id=approval.bot_id,
        tool_execution_id=approval.tool_execution_id,
        tool=approval.tool_name,
        # A character that doesn't show, or reorders the text around it, is written as [U+202E]:
        # the card reads like what is sent (an MCP tool's arguments too).
        title=show_hidden(approval.title),
        summary=show_hidden(approval.summary),
        risk_class=approval.risk,
        reason=approval.reason,
        tainted=approval.tainted,
        args=approval.args,
        final_args=approval.final_args,
        args_schema=tool.args_schema() if tool else None,
        preview=_preview(asked),
        filled=_filled(in_its_browser),
        sends=_sends(in_its_browser),
        page_words=_page_words(in_its_browser),
        refused_before=in_its_browser.get("refused_before"),
        has_picture=view.has_picture,
        status=approval.status,
        requested_at=approval.created_at,
        expires_at=approval.expires_at,
        decided_at=approval.decided_at,
        decided_by=view.decider,
        note=approval.note,
        always_allow=_on_their_computer(approval)
        if agents_own
        else _always_allow(tool, approval.final_args or approval.args),
        desktop=view.desktop,
        record=record,
        promotion=promotion,
        second_opinion=_second_opinion(approval.second_opinion),
    )


def _second_opinion(found: dict[str, Any] | None) -> SecondOpinion | None:
    """Only a finding is shown: "nothing found" next to the buttons would read as a yes (ADR 0041 §2)."""
    if not found or found.get("state") != "looks_wrong":
        return None
    return SecondOpinion(sentence=show_hidden(found["sentence"]), checker=found["checker"]["name"])


def _always_allow(tool: RegisteredTool | None, args: dict[str, Any]) -> AlwaysAllowOffer | None:
    offer = approval_rules.offer(tool, args) if tool else None
    if offer is None:
        return None
    return AlwaysAllowOffer(command_prefix=offer.command_prefix, still_asks_when_tainted=offer.still_asks_when_tainted)


def _on_their_computer(approval: Approval) -> AlwaysAllowOffer | None:
    """The same for what a local agent asks about: a command (ADR 0056), which always asks in a tainted run, a
    site (ADR 0058), or the one address a page sends to (ADR 0064)."""
    if local_rules.is_for_an_address(approval.tool_name):
        sends = local_rules.rule_for(approval.tool_name, approval.args)
        return AlwaysAllowOffer(command_prefix=None, still_asks_when_tainted=False, sends=sends) if sends else None
    if site := local_rules.site_of(approval.tool_name, approval.args):
        return AlwaysAllowOffer(command_prefix=None, still_asks_when_tainted=False, site=site)
    command = local_rules.command_of(approval.tool_name, approval.args)
    if command is None:
        return None
    saved = local_rules.offered(command)
    return AlwaysAllowOffer(command_prefix=saved, still_asks_when_tainted=True, exact=not local_rules.is_script(saved))


def approval_json(view: ApprovalView, registry: ToolRegistry) -> dict[str, Any]:
    """The approval as it goes into a run event: everyone in the chat reads it, so without what's only
    for the person asking."""
    return approval_out(view, registry).model_dump(mode="json", by_alias=True, exclude={"record", "promotion"})


_NO_TOOLS = ToolRegistry()


def local_approval_json(view: ApprovalView) -> dict[str, Any]:
    """A local agent's question as it goes into a run event: no registry needed (none of its tools are ours)."""
    return approval_json(view, _NO_TOOLS)
