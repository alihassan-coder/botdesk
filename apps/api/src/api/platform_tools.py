"""The Platform plugin's `PlatformAccess` (ADR 0029): what the Manager's `platform.*` tools do.

An entry point beside the web's routes: each call acts as the person who asked (the run's requester),
with their role in the organization, through the same controllers as the web, so the bot can do for
someone exactly what they could do themselves, and no more. A run with no person behind it can't use
these tools. Answers are kept short: what a bot needs to report or decide, not every field.
"""

import functools
import logging
from collections.abc import Callable, Coroutine
from typing import TYPE_CHECKING, Any, Concatenate, cast

from botdesk_plugin_sdk import NotDone, Retry, ToolContext, ToolResult
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.deps import Access
from src.controllers import approval_controller, bot_controller, routine_controller, usage_controller
from src.core.errors import AppError
from src.models import Run, User
from src.models.bot import SecurityLevel
from src.runtime.policy import strictest_level
from src.schemas.bot import BotIn, BotOut, BotUpdate
from src.schemas.bot_tool import BotToolChange, BotToolsIn
from src.schemas.routine import RoutineIn, RoutineOut, RoutineUpdate
from src.services import organization_service
from src.services.credential_vault import CredentialVault
from src.services.tool_failures import retry_after

if TYPE_CHECKING:
    from src.runtime.runner import RunManager

logger = logging.getLogger(__name__)

NO_PERSON = "These tools act for the person who asked, and no person asked for this task."
CANT_CHANGE_ITSELF = "You can't change yourself: ask the person to change your settings in BotDesk."
_BOT_FIELDS = ("name", "handle", "role", "model_id", "security_level", "status", "monthly_budget_usd")


class ToolFailed(NotDone):
    """A message for the bot ("There's no bot called @x."): it stopped before changing anything, so the
    call is failed and the bot may try again (never "may have been done")."""


def _plain_errors[**P](
    method: Callable[Concatenate["PlatformTools", ToolContext, P], Coroutine[Any, Any, ToolResult]],
) -> Callable[Concatenate["PlatformTools", ToolContext, P], Coroutine[Any, Any, ToolResult]]:
    """What reaches the bot when a tool can't: the app's own refusals as they are ("Only owners and
    admins can do that."), arguments that don't fit in a line, and anything unexpected as one plain
    sentence (logged), never the internals. Refusals come before anything is saved (`NotDone`)."""

    @functools.wraps(method)
    async def plain(self: "PlatformTools", ctx: ToolContext, /, *args: P.args, **kwargs: P.kwargs) -> ToolResult:
        try:
            return await method(self, ctx, *args, **kwargs)
        except ToolFailed:
            raise
        except AppError as refused:  # the app's own checks refuse before anything is saved
            raise ToolFailed(refused.message, retry=retry_after(refused)) from None
        except ValidationError as invalid:
            first = invalid.errors()[0]
            where = ".".join(str(part) for part in first["loc"]) or "it"
            raise ToolFailed(
                f"That doesn't fit ({where}: {first['msg']}).", retry=Retry.other_arguments(where.partition(".")[0])
            ) from None
        except Exception:
            # Unexpected: it may have got partway, so not `NotDone`: the run asks a person to check.
            logger.exception("BotDesk tool %s failed in run %s", method.__name__, ctx.run_id)
            raise RuntimeError("BotDesk couldn't finish that. Check in BotDesk before trying again.") from None

    return plain


class PlatformTools:
    def __init__(
        self,
        sessionmaker: async_sessionmaker[AsyncSession],
        runs: Callable[[], "RunManager"],
        vault: CredentialVault,
    ) -> None:
        self._sessionmaker = sessionmaker
        self._runs = runs  # the run manager, which builds this before it exists
        self._vault = vault  # deleting a bot deletes its cloud computer at Orgo, with the organization's key

    @_plain_errors
    async def list_bots(self, ctx: ToolContext) -> ToolResult:
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bots = await bot_controller.list_bots(db, access, self._runs().settings)
        return {"bots": [_short(bot.model_dump(mode="json", include=set(_BOT_FIELDS))) for bot in bots]}

    @_plain_errors
    async def get_bot(self, ctx: ToolContext, *, handle: str) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = await self._bot(db, access, handle)
            tools = await bot_controller.get_tools(db, access, bot.id, runs.registry, runs.mcp)
            routines = await routine_controller.list_routines(db, access, bot.id)
        return {
            **_short(
                bot.model_dump(mode="json", include={*_BOT_FIELDS, "instructions", "backup_model_id", "computer"})
            ),
            "toolsOn": [plugin.name for plugin in tools.plugins if plugin.enabled],
            "toolsOff": [plugin.name for plugin in tools.plugins if not plugin.enabled],
            "routines": [
                {
                    "name": r.name,
                    "cron": r.cron,
                    "timezone": r.timezone,
                    "enabled": r.enabled,
                    "nextRunAt": _iso(r.next_run_at),
                }
                for r in routines
            ],
        }

    @_plain_errors
    async def list_approvals(self, ctx: ToolContext) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            names = {bot.id: bot.name for bot in await bot_controller.list_bots(db, access, runs.settings)}
            waiting = await approval_controller.list_approvals(
                db, access, runs, status="pending", bot_id=None, thread_id=None, limit=50, before=None, before_id=None
            )
        return {
            "waiting": [
                {"bot": names.get(a.bot_id, "a removed bot"), "action": a.summary, "expiresAt": _iso(a.expires_at)}
                for a in waiting
            ]
        }

    @_plain_errors
    async def usage(self, ctx: ToolContext, *, days: int) -> ToolResult:
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            report = await usage_controller.org_usage(db, access, days)
        return {
            "lastDaysUsd": round(sum(day.models_usd + day.computers_usd for day in report.days), 4),
            "days": days,
            "monthToDateUsd": report.month_to_date_usd,
            "organizationBudgetUsd": report.org_budget_usd,
            "bots": [
                {"name": b.name, "spentThisMonthUsd": b.spent_usd, "budgetUsd": b.budget_usd} for b in report.bots
            ],
        }

    # Changing the team (ADR 0029 §3). The tool's risk class has had a person approve it where it must.

    @_plain_errors
    async def create_bot(self, ctx: ToolContext, *, name: str, role: str, instructions: str, model: str) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            # Never freer than Ask before acting: making a bot freer is set_security_level, which always asks.
            level = strictest_level(cast("SecurityLevel", access.org.default_security_level), "ask-before-acting")
            body = BotIn(name=name, role=role, instructions=instructions, model_id=model, security_level=level)
            bot = await bot_controller.create_bot(db, access, body, runs.settings, runs.registry)
        return {"created": _short(bot.model_dump(mode="json", include=set(_BOT_FIELDS)))}

    @_plain_errors
    async def edit_bot(
        self,
        ctx: ToolContext,
        *,
        handle: str,
        name: str | None,
        role: str | None,
        instructions: str | None,
        model: str | None,
    ) -> ToolResult:
        body = BotUpdate(name=name, role=role, instructions=instructions, model_id=model)
        return await self._update(ctx, handle, body)

    @_plain_errors
    async def set_security_level(self, ctx: ToolContext, *, handle: str, level: str) -> ToolResult:
        return await self._update(ctx, handle, BotUpdate(security_level=cast("SecurityLevel", level)))

    @_plain_errors
    async def set_budget(self, ctx: ToolContext, *, handle: str, monthly_usd: int) -> ToolResult:
        return await self._update(ctx, handle, BotUpdate(monthly_budget_usd=monthly_usd))

    @_plain_errors
    async def switch_tool(self, ctx: ToolContext, *, handle: str, tool: str, on: bool) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = await self._someone_else(db, access, ctx, handle)
            listed = await bot_controller.get_tools(db, access, bot.id, runs.registry, runs.mcp)
            wanted = tool.strip().lower()
            plugin = next((p for p in listed.plugins if wanted in (p.name.lower(), p.plugin_id.lower())), None)
            if plugin is None:
                names = ", ".join(p.name for p in listed.plugins)
                raise ToolFailed(f"@{handle} has no app called {tool}. Its apps: {names}.")
            change = BotToolChange(plugin_id=plugin.plugin_id, enabled=on, connection_id=plugin.connection_id)
            await bot_controller.set_tools(db, access, runs, bot.id, BotToolsIn(plugins=[change]))
        return {"bot": bot.name, "app": plugin.name, "on": on}

    @_plain_errors
    async def create_routine(
        self, ctx: ToolContext, *, handle: str, name: str, instructions: str, cron: str, timezone: str
    ) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = await self._someone_else(db, access, ctx, handle)  # never a schedule for itself
            body = RoutineIn(bot_id=bot.id, name=name, instructions=instructions, cron=cron, timezone=timezone)
            asked_in = await db.scalar(select(Run.thread_id).where(Run.id == ctx.run_id))
            routine = await routine_controller.create_routine(db, access, runs, body, asked_in=asked_in)
        return {
            "created": {
                "name": routine.name,
                "bot": bot.name,
                "cron": routine.cron,
                "nextRunAt": _iso(routine.next_run_at),
            }
        }

    @_plain_errors
    async def set_routine(self, ctx: ToolContext, *, name: str, enabled: bool) -> ToolResult:
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            routine = await self._routine(db, access, name)
            updated = await routine_controller.update_routine(db, access, routine.id, RoutineUpdate(enabled=enabled))
        return {"routine": updated.name, "enabled": updated.enabled, "nextRunAt": _iso(updated.next_run_at)}

    @_plain_errors
    async def delete_routine(self, ctx: ToolContext, *, name: str) -> ToolResult:
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            routine = await self._routine(db, access, name)
            await routine_controller.delete_routine(db, access, routine.id)
        return {"deleted": routine.name}

    @_plain_errors
    async def delete_bot(self, ctx: ToolContext, *, handle: str) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = await self._someone_else(db, access, ctx, handle)
            await bot_controller.delete_bot(db, access, runs, bot.id, settings=runs.settings, vault=self._vault)
        return {"deleted": bot.name}

    async def _routine(self, db: AsyncSession, access: Access, name: str) -> RoutineOut:
        routines = await routine_controller.list_routines(db, access, None)
        matching = [r for r in routines if r.name.strip().lower() == name.strip().lower()]
        if not matching:
            names = ", ".join(r.name for r in routines) or "none"
            raise ToolFailed(f"There's no routine called {name}. The routines: {names}.")
        if len(matching) > 1:
            raise ToolFailed(f"{len(matching)} routines are called {name}: rename one in Routines first.")
        return matching[0]

    async def _bot(self, db: AsyncSession, access: Access, handle: str) -> BotOut:
        bots = await bot_controller.list_bots(db, access, self._runs().settings)
        bot = next((b for b in bots if b.handle == handle), None)
        if bot is None:
            raise ToolFailed(f"There's no bot called @{handle}. platform.list_bots lists them.")
        return bot

    async def _update(self, ctx: ToolContext, handle: str, body: BotUpdate) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = await self._someone_else(db, access, ctx, handle)
            updated = await bot_controller.update_bot(db, access, bot.id, body, runs.settings, runs)
        return {"updated": _short(updated.model_dump(mode="json", include={*_BOT_FIELDS, "instructions"}))}

    async def _someone_else(self, db: AsyncSession, access: Access, ctx: ToolContext, handle: str) -> BotOut:
        """The bot with this handle, unless it's the one asking: a bot never changes itself (ADR 0029 §4)."""
        bot = await self._bot(db, access, handle)
        if bot.id == ctx.bot_id:
            raise ToolFailed(CANT_CHANGE_ITSELF, retry=Retry.never())
        return bot

    async def _access(self, db: AsyncSession, ctx: ToolContext) -> Access:
        """The person who asked, as the web sees them: their organization and their role in it."""
        requester = await db.scalar(select(Run.requester_id).where(Run.id == ctx.run_id, Run.org_id == ctx.org_id))
        if requester is None:
            raise ToolFailed(NO_PERSON, retry=Retry.never())
        found = await organization_service.org_and_role(db, org_id=ctx.org_id, user_id=requester)
        user = await db.get(User, requester)
        if found is None or user is None:
            raise ToolFailed("The person who asked isn't in this organization any more.")
        org, role = found
        return Access(org=org, user=user, role=role)


def _short(fields: dict[str, Any]) -> dict[str, Any]:
    """camelCase, as everywhere the bot reads BotDesk's data."""
    return {_camel(key): value for key, value in fields.items()}


def _camel(name: str) -> str:
    first, *rest = name.split("_")
    return first + "".join(word.title() for word in rest)


def _iso(value: Any) -> str | None:
    return value.isoformat() if value is not None else None
