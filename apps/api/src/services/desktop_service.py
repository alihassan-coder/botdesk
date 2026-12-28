"""Desktops (ADR 0033): a member's computer linked by the BotDesk desktop app, or, when it's always on, by the
`botdesk` command (ADR 0052).

A member links one from the desktop app, or makes a link code that the command uses once (at most `MAX_PER_USER`
either way), renames or unlinks it; nobody else sees it, and anyone else's id is "not found". Linking makes a
desktop token (`bdd_…`), shown once and kept only as its SHA-256 (`token_hint` is its last 4 characters). The
token authenticates the desktop app's own routes and nothing else (`authenticate`); every call moves
`last_seen_at`, and a desktop seen in the last `ONLINE_SECONDS` is online. The app reports which local agents
are ready (`report_agents`); the model lists show those agents' models to their owner only (`ready_models`), and
`ready_desktop` says which computer takes a turn. Callers commit.
"""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import security
from src.core.database import as_utc, utcnow
from src.core.errors import BadRequest, Conflict, NotFound, Unauthorized
from src.models import Desktop, DesktopLinkCode, LocalTurn
from src.models.desktop import LOCAL_AGENTS, LocalAgentModel
from src.schemas.desktop import AgentsReportIn, DesktopIn, DesktopOut, LocalAgentOut

MAX_PER_USER = 10
ONLINE_SECONDS = 90
# The first version of the app with the browser that a bot may have there. 0.5.0 has one too, but its reviews found
# ways round what it holds (ADR 0064), so it's never offered to it.
BROWSER_SINCE = (0, 5, 1)
LINK_CODE_LASTS = timedelta(minutes=10)
TOO_MANY = f"You can link up to {MAX_PER_USER} computers. Unlink one first."
NOT_FOUND = "That computer isn't linked to your account."
NOT_LINKED = "This computer isn't linked any more. Link it again in Settings → Local agents."
LINK_CODE_INVALID = (
    "This link code doesn't work: it may be mistyped, used already, or older than 10 minutes. "
    "Make a new one in BotDesk, in Settings → Local agents."
)


def is_online(desktop: Desktop, now: datetime | None = None) -> bool:
    seen = desktop.last_seen_at
    return seen is not None and (now or utcnow()) - as_utc(seen) <= timedelta(seconds=ONLINE_SECONDS)


def runs_browser(app_version: str) -> bool:
    """Whether an app of this version may give a bot its browser. Anything but three numbers counts as too old, also
    the try-out versions before a release ("0.5.1-beta.1")."""
    numbers = re.fullmatch(r"([0-9]+)\.([0-9]+)\.([0-9]+)", app_version)
    return numbers is not None and tuple(map(int, numbers.groups())) >= BROWSER_SINCE


def desktop_out(desktop: Desktop) -> DesktopOut:
    return DesktopOut(
        id=desktop.id,
        name=desktop.name,
        platform=desktop.platform,
        app_version=desktop.app_version,
        online=is_online(desktop),
        last_seen_at=desktop.last_seen_at,
        created_at=desktop.created_at,
        token_hint=desktop.token_hint,
        always_on=desktop.always_on,
        runs_browser=runs_browser(desktop.app_version),
        agents=[LocalAgentOut.model_validate(agent) for agent in desktop.agents],
    )


# People (session cookie)


async def _require_room(db: AsyncSession, user_id: uuid.UUID) -> None:
    owned = await db.scalars(select(Desktop.id).where(Desktop.user_id == user_id))
    if len(owned.all()) >= MAX_PER_USER:
        raise Conflict(TOO_MANY)


async def link(
    db: AsyncSession, user_id: uuid.UUID, data: DesktopIn, *, always_on: bool = False
) -> tuple[Desktop, str]:
    """A new desktop for this member, and its token (the caller shows it once)."""
    await _require_room(db, user_id)
    token = security.new_desktop_token()
    desktop = Desktop(
        user_id=user_id,
        name=data.name,
        platform=data.platform,
        app_version=data.app_version,
        token_hash=security.hash_token(token),
        token_hint=token[-4:],
        agents=[],
        always_on=always_on,
        created_at=utcnow(),
    )
    db.add(desktop)
    await db.flush()
    return desktop, token


async def new_link_code(db: AsyncSession, user_id: uuid.UUID) -> tuple[str, datetime]:
    """A code this member can link one more computer with, and until when. Their code from before stops working."""
    await _require_room(db, user_id)
    code, now = security.new_link_code(), utcnow()
    kept = {"code_hash": security.hash_link_code(code), "expires_at": now + LINK_CODE_LASTS, "created_at": now}
    replace = update(DesktopLinkCode).where(DesktopLinkCode.user_id == user_id).values(**kept)
    if await db.scalar(replace.returning(DesktopLinkCode.user_id)) is None:
        try:
            async with db.begin_nested():
                db.add(DesktopLinkCode(user_id=user_id, **kept))
        except IntegrityError:  # a double click: the other press made the row
            await db.execute(replace)
    return code, now + LINK_CODE_LASTS


async def link_with_code(db: AsyncSession, code: str, data: DesktopIn) -> tuple[Desktop, str]:
    """A computer that's always on, for whoever made this code. One DELETE finds the code and uses it up, so two
    callers can't both have it, and a wrong, a used and an expired one are the same to us and to the caller.
    When there's no room for the computer nothing is committed: the code stays good."""
    user_id = await db.scalar(
        delete(DesktopLinkCode)
        .where(DesktopLinkCode.code_hash == security.hash_link_code(code), DesktopLinkCode.expires_at > utcnow())
        .returning(DesktopLinkCode.user_id)
    )
    if user_id is None:
        raise BadRequest(LINK_CODE_INVALID)
    return await link(db, user_id, data, always_on=True)


async def list_mine(db: AsyncSession, user_id: uuid.UUID) -> list[Desktop]:
    """The member's own desktops, newest first."""
    query = select(Desktop).where(Desktop.user_id == user_id).order_by(Desktop.created_at.desc(), Desktop.id.desc())
    return list(await db.scalars(query))


async def get_mine(db: AsyncSession, user_id: uuid.UUID, desktop_id: uuid.UUID) -> Desktop:
    desktop = await db.get(Desktop, desktop_id)
    if desktop is None or desktop.user_id != user_id:
        raise NotFound(NOT_FOUND)
    return desktop


async def forget_link_code(db: AsyncSession, user_id: uuid.UUID) -> None:
    """The member's open code stops working."""
    await db.execute(delete(DesktopLinkCode).where(DesktopLinkCode.user_id == user_id))


async def remove(db: AsyncSession, desktop: Desktop) -> None:
    """The desktop and its token go (its turns were ended first: `local_turn_service.desktop_unlinked`)."""
    await db.delete(desktop)
    await db.flush()


# The desktop app (desktop token)


async def authenticate(db: AsyncSession, token: str | None) -> Desktop:
    """The desktop this token belongs to, seen just now. A missing, wrong or deleted token is 401 (the app
    then forgets its link). A session token never matches: only `bdd_` tokens are looked up."""
    if not token or not security.is_desktop_token(token) or len(token) > 100:
        raise Unauthorized(NOT_LINKED)
    found = await db.scalars(
        update(Desktop)
        .where(Desktop.token_hash == security.hash_token(token))
        .values(last_seen_at=utcnow())
        .returning(Desktop)
        .execution_options(populate_existing=True)
    )
    desktop = found.first()
    if desktop is None:
        raise Unauthorized(NOT_LINKED)
    return desktop


def report_agents(desktop: Desktop, report: AgentsReportIn) -> None:
    """Keep the app's report: known agents only, each once, named as BotDesk names them; an agent that
    isn't ready offers no models."""
    agents: dict[str, dict[str, Any]] = {}
    for agent in report.agents:
        if agent.id not in LOCAL_AGENTS:
            continue
        kept = agent.model_copy(update={"name": LOCAL_AGENTS[agent.id]})
        if kept.status != "ready":
            kept.models = []
        agents[agent.id] = kept.model_dump(mode="json", by_alias=True)
    desktop.app_version = report.app_version
    desktop.agents = list(agents.values())


# What the member's desktops offer


@dataclass(frozen=True)
class ReadyModel:
    model: LocalAgentModel
    name: str  # "Claude Code · Sonnet"


async def ready_models(db: AsyncSession, user_id: uuid.UUID) -> list[ReadyModel]:
    """Every model of every ready agent on the member's desktops, online or not, each once, newest desktop
    first: what their model picker offers under "On your computer"."""
    found: dict[str, ReadyModel] = {}
    for desktop in await list_mine(db, user_id):
        for agent in desktop.agents:
            if agent.get("status") != "ready" or agent.get("id") not in LOCAL_AGENTS:
                continue
            for model in agent.get("models") or []:
                local = LocalAgentModel(agent=agent["id"], model=str(model.get("id", "")))
                if local.id not in found:
                    found[local.id] = ReadyModel(local, f"{local.agent_name} · {model.get('name') or local.model}")
    return list(found.values())


# Which computer takes a turn (ADR 0052)


@dataclass(frozen=True)
class BotInChat:
    """One bot in one chat: what an agent's session, and the computer it's on, belongs to."""

    thread_id: uuid.UUID
    bot_id: uuid.UUID


async def ready_desktop(
    db: AsyncSession, user_id: uuid.UUID, local: LocalAgentModel, chat: BotInChat | None = None
) -> Desktop | None:
    """The member's computer that takes a turn for `local`, of those whose last report has its agent ready and
    names its model (when none does, of all that have the agent: its error says what to do):

    1. the one this bot's last turn for them in this chat ran on, while it's online: the agent's session and
       files are there;
    2. an always-on one that's online, else any other that is;
    3. the one seen last, which the turn waits for."""
    return await _takes_the_turn(db, await list_mine(db, user_id), local, chat)


async def _takes_the_turn(
    db: AsyncSession, desktops: list[Desktop], local: LocalAgentModel, chat: BotInChat | None
) -> Desktop | None:
    ready = sorted((desktop for desktop in desktops if _reported(desktop, local.agent)), key=_comes_first)
    ready = [desktop for desktop in ready if _has_model(desktop, local)] or ready
    online = [desktop for desktop in ready if is_online(desktop)]
    if chat is not None and len(online) > 1:
        ran_on = await _ran_last_on(db, online[0].user_id, local.agent, chat)
        ready = [desktop for desktop in online if desktop.id == ran_on] or ready
    return ready[0] if ready else None


def _comes_first(desktop: Desktop) -> tuple[bool, bool, float]:
    """Online, then always on, then linked last: with several online it's always the same one, though each of them
    calls in all the time. Among those that are away, the one seen last."""
    if is_online(desktop):
        return False, not desktop.always_on, -as_utc(desktop.created_at).timestamp()
    return True, False, -as_utc(desktop.last_seen_at or desktop.created_at).timestamp()


def _reported(desktop: Desktop, agent: str) -> dict[str, Any] | None:
    """The computer's last report of `agent`, if it was ready."""
    return next((a for a in desktop.agents if a.get("id") == agent and a.get("status") == "ready"), None)


def _has_model(desktop: Desktop, local: LocalAgentModel) -> bool:
    models = (_reported(desktop, local.agent) or {}).get("models") or []
    return local.model == "default" or any(model.get("id") == local.model for model in models)


async def _ran_last_on(db: AsyncSession, user_id: uuid.UUID, agent: str, chat: BotInChat) -> uuid.UUID | None:
    return await db.scalar(
        select(LocalTurn.desktop_id)
        .where(
            LocalTurn.thread_id == chat.thread_id,
            LocalTurn.bot_id == chat.bot_id,
            LocalTurn.requester_id == user_id,
            LocalTurn.agent == agent,
            LocalTurn.started_at.is_not(None),  # one that nobody took left nothing anywhere
        )
        .order_by(LocalTurn.created_at.desc())
        .limit(1)
    )


@dataclass(frozen=True)
class ReadyAgent:
    model: LocalAgentModel  # on its own default model
    on_a_plan: bool  # False: it bills an API key there, which is spent only when someone chose the agent


async def ready_agents(db: AsyncSession, user_id: uuid.UUID, chat: BotInChat | None = None) -> list[ReadyAgent]:
    """The member's ready local agents, each once, for the default model (`default_model`): each as it is on the
    computer that would take its turn (`ready_desktop`), the best computer's first."""
    desktops = await list_mine(db, user_id)
    found: list[tuple[Desktop, ReadyAgent]] = []
    for agent in LOCAL_AGENTS:
        model = LocalAgentModel(agent, "default")
        desktop = await _takes_the_turn(db, desktops, model, chat)
        reported = _reported(desktop, agent) if desktop else None
        if desktop and reported:
            found.append((desktop, ReadyAgent(model, on_a_plan=not reported.get("usesApiKey"))))
    return [ready for _, ready in sorted(found, key=lambda pair: _comes_first(pair[0]))]


async def has_desktop(db: AsyncSession, user_id: uuid.UUID) -> bool:
    return await db.scalar(select(Desktop.id).where(Desktop.user_id == user_id).limit(1)) is not None
