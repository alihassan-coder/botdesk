"""Bindings: each bot's Tools (slice 5.2). Which plugins a bot may use, and through which
connection. Read by the Tools tab and, through `runtime.toolset`, by every run.

Who may change what (the contract, ADR 0010 §3): any member may switch a plugin on or off (the
same rule as editing a bot), except an MCP server that uses the organization's key or sign-in:
switching it is binding an org-owned account, so owners and admins only (`check_switch`).
Choosing a connection follows who may use it: a member's own only by that member; a bot's by
owners, admins and the bot's creator; the organization's by owners and admins. Leaving the
connection as it is is never refused. Callers own the transaction.
"""

import uuid
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence

from botdesk_plugin_sdk import OAuth2Auth, PluginManifest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from src.core.errors import BadRequest, Conflict, Forbidden, NotFound
from src.models import Bot, BotTool, Connection, Run, Thread, TriggerSubscription
from src.plugins.browser import BROWSER_PLUGIN_ID
from src.plugins.computer import COMPUTER_PLUGIN_ID
from src.plugins.core import CORE_PLUGIN_IDS, OPT_IN_PLUGIN_IDS
from src.plugins.registry import RegisteredTool, ToolRegistry
from src.runtime.tool_search import app_tokens_limit, is_on_demand, tool_tokens
from src.schemas.bot_tool import BotToolChange, BotToolMcpOut, BotToolOut, BotToolsOut, BotTriggerOut
from src.schemas.plugin import PluginToolOut
from src.services import connection_service
from src.services.connection_service import Actor
from src.services.mcp_server_service import ToolsTabEntry

UNKNOWN_PLUGIN = "There's no such app on this server."
OTHER_CONNECTOR = "That account is for another app."
DISCONNECTED = "That account was disconnected. Connect it again in Connect apps."
DUPLICATE = "Send each app once."


# Reading


async def bindings_of(db: AsyncSession, bot_id: uuid.UUID) -> dict[str, BotTool]:
    return {row.plugin_id: row for row in await db.scalars(select(BotTool).where(BotTool.bot_id == bot_id))}


def fits_computer(plugin_id: str, computer: str) -> bool:
    """ADR 0020: the browser for bots on their browser, the cloud computer for bots on theirs.
    The run's toolset and the bot's Tools tab both go by it."""
    if plugin_id == BROWSER_PLUGIN_ID:
        return computer != "cloud"
    if plugin_id == COMPUTER_PLUGIN_ID:
        return computer == "cloud"
    return True


def tools_out(
    registry: ToolRegistry,
    bindings: dict[str, BotTool],
    subscriptions: Iterable[TriggerSubscription] = (),
    mcp: Mapping[str, ToolsTabEntry] | None = None,
    computer: str = "browser",
    context_window: int | None = None,
) -> BotToolsOut:
    """One entry per loaded plugin. A plugin with no binding is off, with no connection. Each
    plugin's triggers say whether this bot reacts to them (`subscriptions`, slice 6.3).

    `mcp`: the organization's MCP servers (slice 7.4). Their entries say how many tools wait for
    a review and what's wrong with the sign-in; a server none of whose tools is offered right now
    (all of them changed or new) is still listed, with no tools, so it doesn't just vanish.

    `context_window`: what the bot's model reads at once, when that's known: it decides whether the
    apps' tools come on demand."""
    on = {(row.binding_id, row.trigger): row for row in subscriptions}
    servers = mcp or {}
    plugins = [
        _plugin_out(plugin, bindings.get(plugin.id), on, servers.get(plugin.id))
        for plugin in registry.plugins()
        if fits_computer(plugin.id, computer)  # a bot sees only the plugins it can use (`computer`)
    ]
    for entry in servers.values():
        if registry.plugin(entry.plugin_id) is None:
            plugins.append(_waiting_server_out(entry, bindings.get(entry.plugin_id)))
    return BotToolsOut(plugins=_mark_on_demand(plugins, app_tokens_limit(context_window)))


def _mark_on_demand(plugins: list[BotToolOut], limit: int) -> list[BotToolOut]:
    """On-demand tools (ADR 0024, 0049): with that many tools switched on, or that big, every plugin that
    isn't core comes only when the bot looks its tools up (the run asks the same `is_on_demand`)."""
    switched_on = [plugin for plugin in plugins if plugin.enabled]
    app_tokens = sum(plugin.prompt_tokens for plugin in switched_on if plugin.plugin_id not in CORE_PLUGIN_IDS)
    if not is_on_demand(sum(len(plugin.tools) for plugin in switched_on), app_tokens, limit):
        return plugins
    return [
        plugin.model_copy(update={"on_demand": plugin.enabled and plugin.plugin_id not in CORE_PLUGIN_IDS})
        for plugin in plugins
    ]


def _mcp_out(entry: ToolsTabEntry | None) -> BotToolMcpOut | None:
    if entry is None:
        return None
    return BotToolMcpOut(tools_waiting=entry.waiting, problem=entry.problem, org_account=entry.org_account)


def _waiting_server_out(entry: ToolsTabEntry, binding: BotTool | None) -> BotToolOut:
    return BotToolOut(
        plugin_id=entry.plugin_id,
        name=entry.name,
        description=entry.description,
        auth_type=None,
        enabled=binding.enabled if binding else False,
        connection_id=None,
        tools=[],
        mcp=_mcp_out(entry),
    )


def _plugin_out(
    plugin: PluginManifest,
    binding: BotTool | None,
    on: dict[tuple[uuid.UUID, str], TriggerSubscription],
    mcp: ToolsTabEntry | None = None,
) -> BotToolOut:
    auth = plugin.auth
    triggers = []
    for trigger in plugin.triggers:
        row = on.get((binding.id, trigger.name)) if binding else None
        triggers.append(
            BotTriggerOut(
                name=trigger.name,
                title=trigger.title,
                description=trigger.description,
                enabled=row is not None,
                subscriber_id=row.subscriber_id if row else None,
                problem=row.problem if row else None,
            )
        )
    return BotToolOut(
        plugin_id=plugin.id,
        name=plugin.name,
        description=plugin.description,
        auth_type=None if auth is None else "oauth2" if isinstance(auth, OAuth2Auth) else "api_key",
        enabled=binding.enabled if binding else False,
        connection_id=binding.connection_id if binding else None,
        tools=[
            PluginToolOut(
                name=f"{plugin.id}.{tool.name}", title=tool.title, description=tool.description, risk=tool.risk
            )
            for tool in plugin.tools
        ],
        triggers=triggers,
        mcp=_mcp_out(mcp),
        prompt_tokens=sum(tool_tokens(RegisteredTool(plugin.id, tool)) for tool in plugin.tools),
    )


async def run_bindings(
    db: AsyncSession, run_id: uuid.UUID
) -> tuple[Run, Thread, list[tuple[BotTool, Connection | None]], str] | None:
    """A run, its chat, its bot's enabled bindings with their connections, and the bot's computer
    mode (browser | cloud; two queries). None when the run is gone."""
    row = (
        await db.execute(
            select(Run, Thread, Bot.computer)
            .join(Thread, Thread.id == Run.thread_id)
            .join(Bot, Bot.id == Run.bot_id)
            .where(Run.id == run_id)
        )
    ).first()
    if row is None:
        return None
    run, thread, computer = row
    bindings = await db.execute(
        select(BotTool, Connection)
        .outerjoin(Connection, (Connection.id == BotTool.connection_id) & (Connection.org_id == BotTool.org_id))
        .where(BotTool.bot_id == run.bot_id, BotTool.enabled.is_(True))
    )
    return run, thread, [(binding, connection) for binding, connection in bindings], computer


# Changing


def on_by_default(plugin: PluginManifest) -> bool:
    """A new bot gets every loaded plugin that doesn't sign in with OAuth (one that does needs an
    account chosen first), except the opt-in ones (the Manager's BotDesk tools, ADR 0029)."""
    return not isinstance(plugin.auth, OAuth2Auth) and plugin.id not in OPT_IN_PLUGIN_IDS


#: Plugins whose tools only pretend (the demo's send_email sends nothing). A new bot gets them only
#: where pretend tools are wanted (DEMO_TOOLS_BY_DEFAULT, as in tests; the seed binds them itself); elsewhere
#: someone switches them on in the bot's Tools tab, so a bot never says it did what it didn't.
PRETEND_PLUGIN_IDS = frozenset({"demo"})


def for_new_bots(plugins: Iterable[PluginManifest], *, with_pretend: bool) -> list[PluginManifest]:
    """The loaded plugins a new bot may get switched on: without pretend ones unless `with_pretend`."""
    return [plugin for plugin in plugins if with_pretend or plugin.id not in PRETEND_PLUGIN_IDS]


def add_defaults(db: AsyncSession, bot: Bot, plugins: Iterable[PluginManifest]) -> None:
    """A new bot's bindings: every plugin `on_by_default`, switched on, with no connection yet
    (an API-key plugin's tools that need no key work at once)."""
    switch_on(db, bot, [plugin for plugin in plugins if on_by_default(plugin)])


def switch_on(db: AsyncSession, bot: Bot, plugins: Iterable[PluginManifest]) -> None:
    """New bindings for a bot that has none for these plugins: on, with no connection yet."""
    db.add_all(
        BotTool(org_id=bot.org_id, bot_id=bot.id, plugin_id=plugin.id, enabled=True, created_by=bot.created_by)
        for plugin in plugins
    )


async def update_bindings(
    db: AsyncSession,
    actor: Actor,
    bot: Bot,
    registry: ToolRegistry,
    changes: Sequence[BotToolChange],
    *,
    known: Collection[str] = (),
    check_switch: Callable[[Actor, str], None] | None = None,
) -> dict[str, BotTool]:
    """Apply the changes sent (other plugins stay as they are), with `connection.bound` and
    `connection.unbound` audit lines. Checks everything before changing anything.

    `known`: plugin ids that may be bound though the registry has no tools for them now (an MCP
    server whose tools all wait for a review). `check_switch(actor, plugin_id)` raises when the
    actor may not switch that plugin on or off (an MCP server with the organization's account)."""
    if len({change.plugin_id for change in changes}) != len(changes):
        raise BadRequest(DUPLICATE)
    for change in changes:
        if registry.plugin(change.plugin_id) is None and change.plugin_id not in known:
            raise NotFound(UNKNOWN_PLUGIN)
    current = await bindings_of(db, bot.id)
    if check_switch is not None:
        for change in changes:
            binding = current.get(change.plugin_id)
            if change.enabled != (binding.enabled if binding else False):
                check_switch(actor, change.plugin_id)
    moved = [change for change in changes if change.connection_id != _connection_of(current.get(change.plugin_id))]
    involved = {_connection_of(current.get(change.plugin_id)) for change in moved}
    involved |= {change.connection_id for change in moved}
    found = await _connections(db, actor.org_id, {id_ for id_ in involved if id_ is not None})
    for change in moved:
        before = _connection_of(current.get(change.plugin_id))
        if before is not None:
            _check_can_unbind(actor, bot, found.get(before))
        if change.connection_id is not None:
            check_can_bind(actor, bot, change.plugin_id, found.get(change.connection_id))

    for change in changes:
        binding = current.get(change.plugin_id)
        before = _connection_of(binding)
        if binding is None:
            binding = BotTool(org_id=bot.org_id, bot_id=bot.id, plugin_id=change.plugin_id, created_by=actor.user_id)
            db.add(binding)
            current[change.plugin_id] = binding
        binding.enabled = change.enabled
        binding.connection_id = change.connection_id
        if before != change.connection_id:
            details = {"connector": change.plugin_id, "botId": str(bot.id)}
            if before is not None:
                connection_service.audit_line(db, actor.org_id, actor.user_id, "connection.unbound", before, details)
            if change.connection_id is not None:
                connection_service.audit_line(
                    db, actor.org_id, actor.user_id, "connection.bound", change.connection_id, details
                )
    try:
        await db.flush()
    except IntegrityError as error:  # two people adding the same plugin at once
        raise Conflict("This bot's Tools changed a moment ago. Refresh and try again.") from error
    return current


def _connection_of(binding: BotTool | None) -> uuid.UUID | None:
    return binding.connection_id if binding else None


async def _connections(db: AsyncSession, org_id: uuid.UUID, ids: set[uuid.UUID]) -> dict[uuid.UUID, Connection]:
    if not ids:
        return {}
    rows = await db.scalars(select(Connection).where(Connection.org_id == org_id, Connection.id.in_(ids)))
    return {row.id: row for row in rows}


def _check_can_unbind(actor: Actor, bot: Bot, connection: Connection | None) -> None:
    """Replacing or clearing the account a bot works through needs the right to that account,
    so a member can't take an app away from everyone else's runs. Owners and admins always may
    (offboarding); an account that's gone or disconnected holds nothing and is free to replace."""
    if connection is None or connection.status == "revoked" or actor.is_admin:
        return
    if connection.owner_kind == "member" and connection.owner_user_id == actor.user_id:
        return
    if connection.owner_kind == "bot" and bot.created_by == actor.user_id:
        return
    raise Forbidden("Only whoever may choose this account (or an owner or admin) can change it.")


def check_can_bind(actor: Actor, bot: Bot, plugin_id: str, connection: Connection | None) -> None:
    if connection is None or not connection_service.can_see(actor, connection):
        raise NotFound(connection_service.NOT_FOUND)
    if connection.connector_id != plugin_id:
        raise BadRequest(OTHER_CONNECTOR)
    if connection.status == "revoked":
        raise BadRequest(DISCONNECTED)
    if connection.owner_kind == "member":
        if connection.owner_user_id != actor.user_id:
            raise Forbidden("Only its member can give a bot their own account.")
    elif connection.owner_kind == "bot":
        if connection.owner_bot_id != bot.id:
            raise BadRequest("That account belongs to another bot.")
        if not (actor.is_admin or bot.created_by == actor.user_id):
            raise Forbidden("Only owners, admins and the bot's creator can choose this bot's own account.")
    elif not actor.is_admin:
        raise Forbidden("Only owners and admins can give a bot the organization's account.")
