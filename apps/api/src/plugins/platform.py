"""The Platform plugin (ADR 0029), shown as "BotDesk": tools for a bot that looks after the team for
you (the Manager). A core plugin, but never switched on for a new bot by itself: the Manager template
has it, and anyone who may edit a bot can switch it on.

The handlers only check arguments and call `PlatformAccess`, which the app provides
(`api/platform_tools.py`): every call acts as the person who asked, through the same controllers and
checks as the web, so a bot can't do for someone what they couldn't do themselves.
"""

from typing import Any, Protocol

from botdesk_plugin_sdk import NoArgs, PluginManifest, ToolContext, ToolResult, ToolSpec
from pydantic import BaseModel, Field

PLATFORM_PLUGIN_ID = "platform"
_HANDLE = "The bot's handle, as the bots list shows it (writer, not @writer)."


class PlatformAccess(Protocol):
    """What the tools do, provided by the app. Each method raises an exception whose message is for
    the bot when it can't (no such bot, not allowed)."""

    async def list_bots(self, ctx: ToolContext) -> ToolResult: ...
    async def get_bot(self, ctx: ToolContext, *, handle: str) -> ToolResult: ...
    async def list_approvals(self, ctx: ToolContext) -> ToolResult: ...
    async def usage(self, ctx: ToolContext, *, days: int) -> ToolResult: ...


class BotArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)


class UsageArgs(BaseModel):
    days: int = Field(default=7, ge=1, le=90, description="How many days back, up to today (7 for a week).")


class _Unavailable:
    """Where the app gave no `PlatformAccess` (a registry built only to read manifests)."""

    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("BotDesk's own tools aren't available here.")

    list_bots = get_bot = list_approvals = usage = _refuse


def manifest(access: PlatformAccess | None = None) -> PluginManifest:
    platform: PlatformAccess = access or _Unavailable()

    async def list_bots(_args: NoArgs, ctx: ToolContext) -> ToolResult:
        return await platform.list_bots(ctx)

    async def get_bot(args: BotArgs, ctx: ToolContext) -> ToolResult:
        return await platform.get_bot(ctx, handle=args.handle.strip().lstrip("@").lower())

    async def list_approvals(_args: NoArgs, ctx: ToolContext) -> ToolResult:
        return await platform.list_approvals(ctx)

    async def usage(args: UsageArgs, ctx: ToolContext) -> ToolResult:
        return await platform.usage(ctx, days=args.days)

    return PluginManifest(
        id=PLATFORM_PLUGIN_ID,
        name="BotDesk",
        version="1.0.0",
        description="Look after the team: its bots, their settings, tools and routines, approvals and spend.",
        tools=(
            ToolSpec(
                name="list_bots",
                title="List the bots",
                description="The organization's bots: name, handle, role, model, security level, status and budget.",
                args_model=NoArgs,
                risk="read",
                handler=list_bots,
                idempotent=True,
            ),
            ToolSpec(
                name="get_bot",
                title="See a bot",
                description="One bot's settings and instructions, which tools it has switched on, and its routines.",
                args_model=BotArgs,
                risk="read",
                handler=get_bot,
                idempotent=True,
            ),
            ToolSpec(
                name="list_approvals",
                title="List waiting approvals",
                description=(
                    "Actions bots are waiting for a person to approve: which bot, what, and since when. You can't "
                    "approve them: tell the person, who decides in Approvals."
                ),
                args_model=NoArgs,
                risk="read",
                handler=list_approvals,
                idempotent=True,
            ),
            ToolSpec(
                name="usage",
                title="See what the bots spent",
                description="What each bot spent on its model over the last days, and the organization's total.",
                args_model=UsageArgs,
                risk="read",
                handler=usage,
                idempotent=True,
            ),
        ),
    )
