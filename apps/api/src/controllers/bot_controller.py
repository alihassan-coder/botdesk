"""Handles bot requests. Any member can hire and edit bots; removing one, changing its monthly
budget, or giving it Full access takes an admin (members may hire a bot with a budget up to the
default). Nobody sets a bot above the organization's security level ceiling. A bot's model must
belong to a connected provider (Settings → Models & keys: the organization's key, the server's env,
or the editor's own key)."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from src.api.deps import Access
from src.core.config import Settings
from src.core.errors import BadRequest, Forbidden
from src.models import Bot, BotTool, File, FileVersion
from src.models.bot import SecurityLevel
from src.plugins.follow_ups import FOLLOW_UPS_PLUGIN_ID
from src.plugins.registry import ToolRegistry
from src.runtime.policy import HIGHEST_WITHOUT_A_PERSON, looser_than
from src.runtime.runner import RunManager
from src.schemas.bot import BotIn, BotOut, BotUpdate
from src.schemas.bot_tool import BotToolsIn, BotToolsOut, BotTriggerIn
from src.services import (
    binding_service,
    bot_service,
    file_history,
    file_service,
    follow_up_service,
    mcp_server_service,
    org_plugins,
    provider_service,
    task_service,
    trigger_service,
)
from src.services.connection_service import Actor
from src.services.credential_vault import CredentialVault
from src.services.mcp_server_service import McpRuntime
from src.services.model_catalog import ModelCatalog
from src.storage import database


async def list_bots(db: AsyncSession, access: Access, settings: Settings) -> list[BotOut]:
    return [bot_service.out(bot, settings) for bot in await bot_service.list_bots(db, access.org.id)]


async def get_bot(db: AsyncSession, access: Access, bot_id: uuid.UUID, settings: Settings) -> BotOut:
    return bot_service.out(await bot_service.get_bot(db, access.org.id, bot_id), settings)


BUDGET_ADMINS_ONLY = "Only owners and admins can change budgets."
LIMITS_ADMINS_ONLY = "Only owners and admins can change a bot's limits per task."
INSTRUCTIONS_NOT_YOURS = "You can't change this bot's instructions."
FULL_ACCESS_ADMINS_ONLY = "Only owners and admins can give a bot Full access."
BROWSER_NOT_YOURS = (
    "Only owners, admins and the bot's creator can let it use websites in a browser on the computer it works on."
)
BROWSER_NOT_HERE = "This BotDesk server lets no bot use websites on a member's computer."
DEFAULT_BOT_BUDGET_USD: int = BotIn.model_fields["monthly_budget_usd"].default


def _is_admin(access: Access) -> bool:
    return access.role in ("owner", "admin")


def _require_may_give(access: Access, level: SecurityLevel | None, current: str | None = None) -> None:
    """Full access (ADR 0030 §4): owners and admins give it. Keeping it (an edit sends the level
    back unchanged) or lowering it is anyone's who may edit the bot."""
    if level and level != current and looser_than(level, HIGHEST_WITHOUT_A_PERSON) and not _is_admin(access):
        raise Forbidden(FULL_ACCESS_ADMINS_ONLY)


def _require_may_open_browser(access: Access, bot: Bot, settings: Settings, on: bool | None) -> None:
    """Letting it use websites on the computer it works on (ADR 0058) takes the right to choose the bot's own
    account in an app: it can come to work with signed-in sites there. Keeping or ending it is anyone's."""
    if not on or bot.browser_on_computer:
        return
    if not settings.browser_on_own_computers:
        raise BadRequest(BROWSER_NOT_HERE)
    if not (_is_admin(access) or bot.created_by == access.user.id):
        raise Forbidden(BROWSER_NOT_YOURS)


async def create_bot(
    db: AsyncSession, access: Access, body: BotIn, settings: Settings, registry: ToolRegistry
) -> BotOut:
    # Budgets are money. A member hiring a bot may pick a budget up to the default (templates
    # come with smaller ones), but not a bigger one, and not 0 (no limit).
    if not _is_admin(access) and not 0 < body.monthly_budget_usd <= DEFAULT_BOT_BUDGET_USD:
        raise Forbidden(BUDGET_ADMINS_ONLY)
    if not _is_admin(access) and (body.max_steps is not None or body.max_minutes is not None):
        raise Forbidden(LIMITS_ADMINS_ONLY)
    _require_may_give(access, body.security_level)
    await provider_service.require_usable_model(db, access.org.id, body.model_id, settings, member_id=access.user.id)
    await provider_service.require_usable_model(
        db, access.org.id, body.backup_model_id, settings, member_id=access.user.id
    )
    plugins = binding_service.for_new_bots(registry.plugins(), with_pretend=settings.demo_tools_by_default)
    bot = await bot_service.create_bot(db, org=access.org, created_by=access.user.id, data=body, plugins=plugins)
    await db.commit()
    return bot_service.out(bot, settings)


async def update_bot(
    db: AsyncSession, access: Access, bot_id: uuid.UUID, body: BotUpdate, settings: Settings, runs: RunManager
) -> BotOut:
    """Switching a bot from its cloud computer back to its browser stops the computer (after the
    commit, best effort); deleting it is a separate action (its disk holds the bot's work)."""
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    was_cloud = bot.computer == "cloud"
    budget = body.monthly_budget_usd
    if budget is not None and budget != bot.monthly_budget_usd and not _is_admin(access):
        raise Forbidden(BUDGET_ADMINS_ONLY)
    if not _is_admin(access) and (
        (body.max_steps is not None and (body.max_steps or None) != bot.max_steps)
        or (body.max_minutes is not None and (body.max_minutes or None) != bot.max_minutes)
    ):
        raise Forbidden(LIMITS_ADMINS_ONLY)
    _require_may_give(access, body.security_level, bot.security_level)
    _require_may_open_browser(access, bot, settings, body.browser_on_computer)
    if body.instructions not in (None, bot.instructions) and not bot_service.may_instruct(access.role):
        raise Forbidden(INSTRUCTIONS_NOT_YOURS)
    if body.model_id and body.model_id != bot.model_id:  # a model picked earlier stays valid
        await provider_service.require_usable_model(
            db, access.org.id, body.model_id, settings, member_id=access.user.id
        )
    if body.backup_model_id and body.backup_model_id != bot.backup_model_id:
        await provider_service.require_usable_model(
            db, access.org.id, body.backup_model_id, settings, member_id=access.user.id
        )
    await bot_service.update_bot(db, access.org, bot, body)
    await db.commit()
    if was_cloud and bot.computer != "cloud":
        await runs.computers.stop_soon(access.org.id, bot.id)
    return bot_service.out(bot, settings)


async def delete_bot(
    db: AsyncSession,
    access: Access,
    runs: RunManager,
    bot_id: uuid.UUID,
    *,
    settings: Settings,
    vault: CredentialVault,
) -> None:
    """Nothing may wait for, or keep working for, a bot that's gone: its handoffs end first (a task
    handed to it fails and its parent carries on; one handed by it is cancelled), each parent in a
    short transaction of its own. Then the runs that go with it (its own, and all in its DMs) and
    the children of those tasks are stopped, and only then is it deleted. Its files' bytes are
    removed from the organization's storage last, best effort (their rows go with the bot), and
    its cloud computer is deleted at Orgo (best effort)."""
    access.require_admin()
    await bot_service.get_bot(db, access.org.id, bot_id)  # 404 for another organization's bot
    aftermath = task_service.Aftermath()
    for parent_id in await task_service.parents_with_open_tasks_of(db, bot_id):
        ended = await task_service.bot_removed(db, bot_id, parent_id)
        for parent in ended.resume:
            await runs.resume(db, parent)
        await db.commit()
        aftermath += ended
    going = await bot_service.runs_going_with(db, bot_id)
    await db.commit()  # end the read before stopping: each stop has its own transaction
    for parent in aftermath.resume:
        runs.bus.announce(parent.thread_id)
    for run_id in dict.fromkeys([*aftermath.stop, *going]):
        await runs.stop(run_id)  # announces each run's chat (a task's child works in its parent's)
    files: list[File | FileVersion] = [
        *await file_service.list_files(db, access.org.id, bot_id),
        *await file_history.of_bot(db, access.org.id, bot_id),
    ]
    # Its cloud computer's running time is recorded with it; the computer goes after the commit.
    computer_gone = await runs.computers.leaving(db, access.org.id, bot_id)
    await database.take_turns(db)  # before any row lock: see `take_turns`
    await bot_service.delete_bot(db, await bot_service.get_bot(db, access.org.id, bot_id))
    await db.flush()  # waits for an upload to it that isn't committed yet, then its rows go too
    await file_service.remove_orphaned_bytes(db, access.org.id)
    await db.commit()
    await file_service.remove_bytes(db, files, access.org.id, settings=settings, vault=vault)
    await computer_gone()


# Tools (bindings, slice 5.2). Any member may switch a bot's plugins on and off, like editing it;
# choosing an account follows who may use it (binding_service).


async def get_tools(
    db: AsyncSession,
    access: Access,
    bot_id: uuid.UUID,
    registry: ToolRegistry,
    mcp: McpRuntime | None = None,
    catalog: ModelCatalog | None = None,
) -> BotToolsOut:
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    registry = await org_plugins.org_registry(db, registry, access.org.id, mcp)  # + its MCP servers and own APIs
    return await _tools_out(db, registry, await binding_service.bindings_of(db, bot.id), bot, mcp, catalog)


async def _tools_out(
    db: AsyncSession,
    registry: ToolRegistry,
    bindings: dict[str, BotTool],
    bot: Bot,
    mcp: McpRuntime | None,
    catalog: ModelCatalog | None,
) -> BotToolsOut:
    subscriptions = await trigger_service.subscriptions_of(db, [binding.id for binding in bindings.values()])
    servers = await org_plugins.tools_tab(db, bot.org_id) if mcp is not None else {}
    reads = catalog.context_window(bot.org_id, bot.model_id or "") if catalog else None
    return binding_service.tools_out(registry, bindings, subscriptions, servers, bot.computer, reads)


async def set_tools(
    db: AsyncSession,
    access: Access,
    runs: RunManager,
    bot_id: uuid.UUID,
    body: BotToolsIn,
    catalog: ModelCatalog | None = None,
) -> BotToolsOut:
    """Switching Follow-ups off cancels those the bot had set: nothing may bring it back (ADR 0054)."""
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    mcp = runs.mcp
    # An admin giving an app its first key at this moment takes it from every bot: one after the other.
    await org_plugins.hold(db, access.org.id, [change.plugin_id for change in body.plugins])
    registry = await org_plugins.org_registry(db, runs.registry, access.org.id, mcp)
    actor = Actor(org_id=access.org.id, user_id=access.user.id, role=access.role)
    servers = await org_plugins.tools_tab(db, access.org.id) if mcp is not None else {}
    bindings = await binding_service.update_bindings(
        db,
        actor,
        bot,
        registry,
        body.plugins,
        known=servers.keys(),
        check_switch=mcp_server_service.bind_check(servers),
    )
    await db.commit()
    if any(change.plugin_id == FOLLOW_UPS_PLUGIN_ID and not change.enabled for change in body.plugins):
        await runs.cancel_follow_ups(org_id=access.org.id, bot_id=bot_id, reason=follow_up_service.SWITCHED_OFF)
    return await _tools_out(db, registry, bindings, bot, mcp, catalog)


async def set_trigger(
    db: AsyncSession,
    access: Access,
    bot_id: uuid.UUID,
    plugin_id: str,
    trigger: str,
    body: BotTriggerIn,
    registry: ToolRegistry,
    mcp: McpRuntime | None = None,
    catalog: ModelCatalog | None = None,
) -> BotToolsOut:
    """Switch a bot's trigger on (you become its subscriber) or off (slice 6.3)."""
    bot = await bot_service.get_bot(db, access.org.id, bot_id)
    registry = await org_plugins.org_registry(db, registry, access.org.id, mcp)
    actor = Actor(org_id=access.org.id, user_id=access.user.id, role=access.role)
    await trigger_service.set_trigger(db, actor, bot, registry, plugin_id, trigger, enabled=body.enabled)
    await db.commit()
    return await _tools_out(db, registry, await binding_service.bindings_of(db, bot.id), bot, mcp, catalog)
