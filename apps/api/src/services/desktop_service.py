"""Desktops (ADR 0033): a member's computer with the BotDesk desktop app linked.

A member links one from the desktop app (at most `MAX_PER_USER`), renames or unlinks it; nobody else sees
it, and anyone else's id is "not found". Linking makes a desktop token (`bdd_…`), shown once and kept only as
its SHA-256 (`token_hint` is its last 4 characters). The token authenticates the desktop app's own routes and
nothing else (`authenticate`); every call moves `last_seen_at`, and a desktop seen in the last
`ONLINE_SECONDS` is online. The app reports which local agents are ready (`report_agents`); the model lists
show those agents' models to their owner only (`ready_models`). Callers commit.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.core import security
from src.core.database import as_utc, utcnow
from src.core.errors import Conflict, NotFound, Unauthorized
from src.models import Desktop
from src.models.desktop import LOCAL_AGENTS, LocalAgentModel
from src.schemas.desktop import AgentsReportIn, DesktopIn, DesktopOut, LocalAgentOut

MAX_PER_USER = 10
ONLINE_SECONDS = 90
TOO_MANY = f"You can link up to {MAX_PER_USER} computers. Unlink one first."
NOT_FOUND = "That computer isn't linked to your account."
NOT_LINKED = "This computer isn't linked any more. Link it again in Settings → Local agents."


def is_online(desktop: Desktop, now: datetime | None = None) -> bool:
    seen = desktop.last_seen_at
    return seen is not None and (now or utcnow()) - as_utc(seen) <= timedelta(seconds=ONLINE_SECONDS)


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
        agents=[LocalAgentOut.model_validate(agent) for agent in desktop.agents],
    )


# People (session cookie)


async def link(db: AsyncSession, user_id: uuid.UUID, data: DesktopIn) -> tuple[Desktop, str]:
    """A new desktop for this member, and its token (the caller shows it once)."""
    owned = await db.scalars(select(Desktop.id).where(Desktop.user_id == user_id))
    if len(owned.all()) >= MAX_PER_USER:
        raise Conflict(TOO_MANY)
    token = security.new_desktop_token()
    desktop = Desktop(
        user_id=user_id,
        name=data.name,
        platform=data.platform,
        app_version=data.app_version,
        token_hash=security.hash_token(token),
        token_hint=token[-4:],
        agents=[],
        created_at=utcnow(),
    )
    db.add(desktop)
    await db.flush()
    return desktop, token


async def list_mine(db: AsyncSession, user_id: uuid.UUID) -> list[Desktop]:
    """The member's own desktops, newest first."""
    query = select(Desktop).where(Desktop.user_id == user_id).order_by(Desktop.created_at.desc(), Desktop.id.desc())
    return list(await db.scalars(query))


async def get_mine(db: AsyncSession, user_id: uuid.UUID, desktop_id: uuid.UUID) -> Desktop:
    desktop = await db.get(Desktop, desktop_id)
    if desktop is None or desktop.user_id != user_id:
        raise NotFound(NOT_FOUND)
    return desktop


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


@dataclass(frozen=True)
class ReadyAgent:
    model: LocalAgentModel  # on its own default model
    on_a_plan: bool  # False: it bills an API key there, which is spent only when someone chose the agent


async def ready_agents(db: AsyncSession, user_id: uuid.UUID) -> list[ReadyAgent]:
    """The member's ready local agents, each once, for the default model (`default_model`). The desktop
    seen last comes first, as when a turn is handed over."""
    seen_last = sorted(
        await list_mine(db, user_id),
        key=lambda desktop: (desktop.last_seen_at is not None, desktop.last_seen_at or desktop.created_at),
        reverse=True,
    )
    on_a_plan: dict[str, bool] = {}
    for desktop in seen_last:
        reported = {agent.get("id"): agent for agent in desktop.agents if agent.get("status") == "ready"}
        for agent_id in LOCAL_AGENTS:
            if agent_id in reported:
                on_a_plan.setdefault(agent_id, not reported[agent_id].get("usesApiKey"))
    return [ReadyAgent(LocalAgentModel(agent_id, "default"), plan) for agent_id, plan in on_a_plan.items()]


async def has_desktop(db: AsyncSession, user_id: uuid.UUID) -> bool:
    return await db.scalar(select(Desktop.id).where(Desktop.user_id == user_id).limit(1)) is not None
