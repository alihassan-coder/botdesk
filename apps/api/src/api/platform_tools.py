"""The Platform plugin's `PlatformAccess` (ADR 0029): what the Manager's `platform.*` tools do.

An entry point beside the web's routes: each call acts as the person who asked (the run's requester),
with their role in the organization, through the same controllers as the web, so the bot can do for
someone exactly what they could do themselves, and no more. A run with no person behind it can't use
these tools. Answers are kept short: what a bot needs to report or decide, not every field.
"""

from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from botdesk_plugin_sdk import ToolContext, ToolResult
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from src.api.deps import Access
from src.controllers import approval_controller, bot_controller, routine_controller, usage_controller
from src.models import Run, User
from src.services import organization_service

if TYPE_CHECKING:
    from src.runtime.runner import RunManager

NO_PERSON = "These tools act for the person who asked, and no person asked for this task."
_BOT_FIELDS = ("name", "handle", "role", "model_id", "security_level", "status", "monthly_budget_usd")


class ToolFailed(Exception):
    """A message for the bot ("There's no bot called @x.")."""


class PlatformTools:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession], runs: Callable[[], "RunManager"]) -> None:
        self._sessionmaker = sessionmaker
        self._runs = runs  # the run manager, which builds this before it exists

    async def list_bots(self, ctx: ToolContext) -> ToolResult:
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bots = await bot_controller.list_bots(db, access)
        return {"bots": [_short(bot.model_dump(mode="json", include=set(_BOT_FIELDS))) for bot in bots]}

    async def get_bot(self, ctx: ToolContext, *, handle: str) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            bot = next((b for b in await bot_controller.list_bots(db, access) if b.handle == handle), None)
            if bot is None:
                raise ToolFailed(f"There's no bot called @{handle}. platform.list_bots lists them.")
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

    async def list_approvals(self, ctx: ToolContext) -> ToolResult:
        runs = self._runs()
        async with self._sessionmaker() as db:
            access = await self._access(db, ctx)
            names = {bot.id: bot.name for bot in await bot_controller.list_bots(db, access)}
            waiting = await approval_controller.list_approvals(
                db, access, runs, status="pending", bot_id=None, thread_id=None, limit=50, before=None, before_id=None
            )
        return {
            "waiting": [
                {"bot": names.get(a.bot_id, "a removed bot"), "action": a.summary, "expiresAt": _iso(a.expires_at)}
                for a in waiting
            ]
        }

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

    async def _access(self, db: AsyncSession, ctx: ToolContext) -> Access:
        """The person who asked, as the web sees them: their organization and their role in it."""
        requester = await db.scalar(select(Run.requester_id).where(Run.id == ctx.run_id, Run.org_id == ctx.org_id))
        if requester is None:
            raise ToolFailed(NO_PERSON)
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
