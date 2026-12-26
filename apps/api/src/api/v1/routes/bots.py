import uuid

from fastapi import APIRouter, BackgroundTasks, status

from src.api.deps import AppSettings, Catalog, Db, OrgAccess, Runs, Vault
from src.controllers import bot_controller
from src.schemas.bot import BotIn, BotOut, BotUpdate
from src.schemas.bot_tool import BotToolsIn, BotToolsOut, BotTriggerIn

router = APIRouter(prefix="/orgs/{org_id}/bots", tags=["bots"])


@router.get("")
async def list_bots(access: OrgAccess, db: Db, settings: AppSettings) -> list[BotOut]:
    return await bot_controller.list_bots(db, access, settings)


def _warm_price(background: BackgroundTasks, runs: Runs, access: OrgAccess, bot: BotOut) -> None:
    """OpenRouter's prices come from its model list: fetch it after the response, not in the bot's first run."""
    if bot.model_id.startswith("openrouter:"):
        background.add_task(runs.warm_price, access.org.id, bot.model_id)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_bot(
    body: BotIn, access: OrgAccess, db: Db, settings: AppSettings, runs: Runs, background: BackgroundTasks
) -> BotOut:
    """Hire a bot. Its @handle comes from its name. A `modelId` must name a connected provider.
    Only owners and admins may set a budget other than the default. It gets the loaded plugins
    that don't sign in with OAuth as its Tools, without the demo's pretend ones unless
    DEMO_TOOLS_BY_DEFAULT."""
    bot = await bot_controller.create_bot(db, access, body, settings, runs.registry)
    _warm_price(background, runs, access, bot)
    return bot


@router.get("/{bot_id}")
async def get_bot(bot_id: uuid.UUID, access: OrgAccess, db: Db, settings: AppSettings) -> BotOut:
    return await bot_controller.get_bot(db, access, bot_id, settings)


@router.patch("/{bot_id}")
async def update_bot(
    bot_id: uuid.UUID,
    body: BotUpdate,
    access: OrgAccess,
    db: Db,
    settings: AppSettings,
    runs: Runs,
    background: BackgroundTasks,
) -> BotOut:
    """Only the fields sent change. Changing `monthlyBudgetUsd` takes an owner or admin.
    `computer`: "browser" or "cloud" (its own cloud computer; needs the organization's Orgo key).
    `browserOnComputer`: websites in a browser on the member's computer it works on; switching it on takes an
    owner, an admin or the bot's creator."""
    bot = await bot_controller.update_bot(db, access, bot_id, body, settings, runs)
    if body.model_id:
        _warm_price(background, runs, access, bot)
    return bot


@router.delete("/{bot_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_bot(
    bot_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs, settings: AppSettings, vault: Vault
) -> None:
    """Remove a bot, and its files from the organization's storage. Owners and admins only."""
    await bot_controller.delete_bot(db, access, runs, bot_id, settings=settings, vault=vault)


@router.get("/{bot_id}/tools")
async def get_tools(bot_id: uuid.UUID, access: OrgAccess, db: Db, runs: Runs, catalog: Catalog) -> BotToolsOut:
    """The bot's Tools: one entry per loaded plugin, with whether the bot may use it and through
    which connection. A plugin the bot has no binding for is off."""
    return await bot_controller.get_tools(db, access, bot_id, runs.registry, runs.mcp, catalog)


@router.put("/{bot_id}/tools")
async def set_tools(
    bot_id: uuid.UUID, body: BotToolsIn, access: OrgAccess, db: Db, runs: Runs, catalog: Catalog
) -> BotToolsOut:
    """Switch plugins on or off and choose their connections. Only the plugins sent change.
    Any member may switch a plugin; choosing a connection takes someone who may use it."""
    return await bot_controller.set_tools(db, access, runs, bot_id, body, catalog)


@router.put("/{bot_id}/tools/{plugin_id}/triggers/{trigger}")
async def set_trigger(
    bot_id: uuid.UUID,
    plugin_id: str,
    trigger: str,
    body: BotTriggerIn,
    access: OrgAccess,
    db: Db,
    runs: Runs,
    catalog: Catalog,
) -> BotToolsOut:
    """Switch a trigger ("React to new email") on or off for this bot. On: you become its
    subscriber (its events come to your DM with the bot and its runs act for you), which takes
    the right to choose the plugin's account. Off: any member."""
    return await bot_controller.set_trigger(
        db, access, bot_id, plugin_id, trigger, body, runs.registry, runs.mcp, catalog
    )
