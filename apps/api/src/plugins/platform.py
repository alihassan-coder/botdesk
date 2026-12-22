"""The Platform plugin (ADR 0029), shown as "BotDesk": tools for a bot that looks after the team for
you ("the Manager" below; the Marketplace's Chief). A core plugin, but never switched on for a new bot
by itself: the Chief template has it, and anyone who may edit a bot can switch it on.

The handlers only check arguments and call `PlatformAccess`, which the app provides
(`api/platform_tools.py`): every call acts as the person who asked, through the same controllers and
checks as the web, so a bot can't do for someone what they couldn't do themselves.
"""

from typing import Any, Literal, Protocol

from botdesk_plugin_sdk import Confirmation, NoArgs, PluginManifest, ToolContext, ToolResult, ToolSpec
from pydantic import BaseModel, Field

PLATFORM_PLUGIN_ID = "platform"
_HANDLE = "The bot's handle, as the bots list shows it (writer, not @writer)."


class PlatformAccess(Protocol):
    """What the tools do, provided by the app. Each method raises an exception whose message is for
    the bot when it can't (no such bot, not allowed)."""

    async def list_bots(self, ctx: ToolContext, /) -> ToolResult: ...
    async def get_bot(self, ctx: ToolContext, /, *, handle: str) -> ToolResult: ...
    async def list_approvals(self, ctx: ToolContext, /) -> ToolResult: ...
    async def usage(self, ctx: ToolContext, /, *, days: int) -> ToolResult: ...
    async def create_bot(
        self, ctx: ToolContext, /, *, name: str, role: str, instructions: str, model: str
    ) -> ToolResult: ...
    async def edit_bot(
        self,
        ctx: ToolContext,
        *,
        handle: str,
        name: str | None,
        role: str | None,
        instructions: str | None,
        model: str | None,
    ) -> ToolResult: ...
    async def set_security_level(self, ctx: ToolContext, /, *, handle: str, level: str) -> ToolResult: ...
    async def set_budget(self, ctx: ToolContext, /, *, handle: str, monthly_usd: int) -> ToolResult: ...
    async def switch_tool(self, ctx: ToolContext, /, *, handle: str, tool: str, on: bool) -> ToolResult: ...
    async def create_routine(
        self, ctx: ToolContext, /, *, handle: str, name: str, instructions: str, cron: str, timezone: str
    ) -> ToolResult: ...
    async def set_routine(self, ctx: ToolContext, /, *, name: str, enabled: bool) -> ToolResult: ...
    async def delete_routine(self, ctx: ToolContext, /, *, name: str) -> ToolResult: ...
    async def delete_bot(self, ctx: ToolContext, /, *, handle: str) -> ToolResult: ...


class BotArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)


class UsageArgs(BaseModel):
    days: int = Field(default=7, ge=1, le=90, description="How many days back, up to today (7 for a week).")


class CreateBotArgs(BaseModel):
    name: str = Field(min_length=1, max_length=80, description="Its name, like Writer.")
    role: str = Field(default="", max_length=80, description="Its job in a few words, like Writes blog posts.")
    instructions: str = Field(default="", max_length=20000, description="How it should work: what it does and how.")
    model: str = Field(
        default="", max_length=200, description="A model id like groq:openai/gpt-oss-120b. Empty: the default."
    )


class EditBotArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)
    name: str | None = Field(default=None, min_length=1, max_length=80, description="A new name. Leave out to keep it.")
    role: str | None = Field(default=None, max_length=80, description="A new role. Leave out to keep it.")
    instructions: str | None = Field(
        default=None, max_length=20000, description="New instructions, whole. Leave out to keep them."
    )
    model: str | None = Field(default=None, max_length=200, description="A new model id. Leave out to keep it.")


class LevelArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)
    level: Literal["read-only", "ask-before-acting", "autonomous"] = Field(
        description="read-only, ask-before-acting (asks before risky actions) or autonomous (acts within limits)."
    )


class BudgetArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)
    monthly_usd: int = Field(ge=0, le=100_000, description="Its monthly budget in US dollars (0: it can't spend).")


class ToolSwitchArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description=_HANDLE)
    tool: str = Field(
        min_length=1, max_length=80, description="The app, as get_bot lists it: Gmail, Brave Search, Files…"
    )


class RoutineArgs(BaseModel):
    handle: str = Field(min_length=1, max_length=60, description="The bot that does it. " + _HANDLE)
    name: str = Field(min_length=1, max_length=120, description="Its name, like Morning plan.")
    instructions: str = Field(min_length=1, max_length=20000, description="What the bot should do each time.")
    cron: str = Field(
        min_length=1, max_length=120, description="When, as 5 cron fields: minute hour day month weekday (0 9 * * 1-5)."
    )
    timezone: str = Field(default="UTC", max_length=64, description="An IANA time zone, like Asia/Karachi.")


class RoutineNameArgs(BaseModel):
    name: str = Field(min_length=1, max_length=120, description="The routine's name, as get_bot lists it.")


def _handle(raw: str) -> str:
    return raw.strip().lstrip("@").lower()


class _Unavailable:
    """Where the app gave no `PlatformAccess` (a registry built only to read manifests)."""

    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("BotDesk's own tools aren't available here.")

    list_bots = get_bot = list_approvals = usage = _refuse
    create_bot = edit_bot = set_security_level = set_budget = switch_tool = _refuse
    create_routine = set_routine = delete_routine = delete_bot = _refuse


def manifest(access: PlatformAccess | None = None) -> PluginManifest:
    platform: PlatformAccess = access or _Unavailable()

    async def list_bots(_args: NoArgs, ctx: ToolContext) -> ToolResult:
        return await platform.list_bots(ctx)

    async def get_bot(args: BotArgs, ctx: ToolContext) -> ToolResult:
        return await platform.get_bot(ctx, handle=_handle(args.handle))

    async def create_bot(args: CreateBotArgs, ctx: ToolContext) -> ToolResult:
        return await platform.create_bot(
            ctx, name=args.name, role=args.role, instructions=args.instructions, model=args.model
        )

    async def edit_bot(args: EditBotArgs, ctx: ToolContext) -> ToolResult:
        return await platform.edit_bot(
            ctx,
            handle=_handle(args.handle),
            name=args.name,
            role=args.role,
            instructions=args.instructions,
            model=args.model,
        )

    async def set_security_level(args: LevelArgs, ctx: ToolContext) -> ToolResult:
        return await platform.set_security_level(ctx, handle=_handle(args.handle), level=args.level)

    async def set_budget(args: BudgetArgs, ctx: ToolContext) -> ToolResult:
        return await platform.set_budget(ctx, handle=_handle(args.handle), monthly_usd=args.monthly_usd)

    async def switch_tool_on(args: ToolSwitchArgs, ctx: ToolContext) -> ToolResult:
        return await platform.switch_tool(ctx, handle=_handle(args.handle), tool=args.tool, on=True)

    async def switch_tool_off(args: ToolSwitchArgs, ctx: ToolContext) -> ToolResult:
        return await platform.switch_tool(ctx, handle=_handle(args.handle), tool=args.tool, on=False)

    async def create_routine(args: RoutineArgs, ctx: ToolContext) -> ToolResult:
        return await platform.create_routine(
            ctx,
            handle=_handle(args.handle),
            name=args.name,
            instructions=args.instructions,
            cron=args.cron,
            timezone=args.timezone,
        )

    async def pause_routine(args: RoutineNameArgs, ctx: ToolContext) -> ToolResult:
        return await platform.set_routine(ctx, name=args.name, enabled=False)

    async def resume_routine(args: RoutineNameArgs, ctx: ToolContext) -> ToolResult:
        return await platform.set_routine(ctx, name=args.name, enabled=True)

    async def delete_routine(args: RoutineNameArgs, ctx: ToolContext) -> ToolResult:
        return await platform.delete_routine(ctx, name=args.name)

    async def delete_bot(args: BotArgs, ctx: ToolContext) -> ToolResult:
        return await platform.delete_bot(ctx, handle=_handle(args.handle))

    async def list_approvals(_args: NoArgs, ctx: ToolContext) -> ToolResult:
        return await platform.list_approvals(ctx)

    async def usage(args: UsageArgs, ctx: ToolContext) -> ToolResult:
        return await platform.usage(ctx, days=args.days)

    # What each change left behind, read back from the team itself (ADR 0041).

    async def confirm_settings(_args: BaseModel, result: ToolResult, ctx: ToolContext) -> Confirmation:
        wanted = result.get("created") or result.get("updated") or {}
        bots = (await platform.list_bots(ctx))["bots"]
        bot = next((bot for bot in bots if bot["handle"] == wanted.get("handle")), None)
        if bot is None:
            return Confirmation(False, "The bot isn't on the team.")
        if any(bot[key] != value for key, value in wanted.items() if key in bot and key != "status"):
            return Confirmation(False, "The bot doesn't have those settings.")
        return Confirmation(True, "BotDesk read the bot's settings back.")

    async def confirm_tool_switch(args: ToolSwitchArgs, result: ToolResult, ctx: ToolContext) -> Confirmation:
        bot = await platform.get_bot(ctx, handle=_handle(args.handle))
        if result.get("app") in bot["toolsOn" if result.get("on") else "toolsOff"]:
            return Confirmation(True, "BotDesk read the bot's tools back.")
        return Confirmation(False, "The bot's tools don't show the change.")

    async def confirm_routine(args: RoutineArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        bot = await platform.get_bot(ctx, handle=_handle(args.handle))
        if any(r["name"] == args.name and r["cron"] == args.cron for r in bot["routines"]):
            return Confirmation(True, "BotDesk found it among the bot's routines.")
        return Confirmation(False, "The bot has no such routine.")

    async def confirm_bot_gone(args: BotArgs, _result: ToolResult, ctx: ToolContext) -> Confirmation:
        if any(bot["handle"] == _handle(args.handle) for bot in (await platform.list_bots(ctx))["bots"]):
            return Confirmation(False, "The bot is still on the team.")
        return Confirmation(True, "The bot isn't on the team any more.")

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
            # Changing the team (ADR 0029 §3): asks under Ask before acting; editing a bot and giving it a
            # routine always ask, since they steer what another bot does with its own tools.
            ToolSpec(
                name="create_bot",
                title="Create a bot",
                description=(
                    "Create a new bot. It starts at Ask before acting (or stricter) with the usual tools; make it "
                    "freer, give it more tools or a bigger budget with the other tools, which always ask a person."
                ),
                args_model=CreateBotArgs,
                risk="write-external",
                handler=create_bot,
                summarize=lambda args: f"Create the bot {args.name}",
                confirm=confirm_settings,
                done=lambda args: f"Bot created: {args.name}",
            ),
            ToolSpec(
                name="edit_bot",
                title="Edit a bot",
                description=(
                    "Change a bot's name, role, instructions or model. Leave out what stays the same. A person always "
                    "approves this: new instructions can steer what that bot does with its tools."
                ),
                args_model=EditBotArgs,
                risk="credential",
                handler=edit_bot,
                idempotent=True,
                summarize=lambda args: f"Edit @{_handle(args.handle)}",
                confirm=confirm_settings,
                done=lambda args: f"@{_handle(args.handle)} edited",
            ),
            ToolSpec(
                name="switch_tool_off",
                title="Switch a tool off",
                description="Switch one of a bot's apps off (its tools stop being offered to it).",
                args_model=ToolSwitchArgs,
                risk="write-external",
                handler=switch_tool_off,
                idempotent=True,
                summarize=lambda args: f"Switch {args.tool} off for @{_handle(args.handle)}",
                confirm=confirm_tool_switch,
                done=lambda args: f"{args.tool} switched off for @{_handle(args.handle)}",
            ),
            ToolSpec(
                name="create_routine",
                title="Create a routine",
                description=(
                    "Have another bot do something on a schedule (a cron), in a time zone. A person always approves "
                    "this: the bot will act on its own, for the person who asked, each time."
                ),
                args_model=RoutineArgs,
                risk="credential",
                handler=create_routine,
                summarize=lambda args: f"Create the routine {args.name} for @{_handle(args.handle)}",
                confirm=confirm_routine,
                done=lambda args: f"Routine created: {args.name}",
            ),
            ToolSpec(
                name="pause_routine",
                title="Pause a routine",
                description="Stop a routine from running until it's resumed.",
                args_model=RoutineNameArgs,
                risk="write-external",
                handler=pause_routine,
                idempotent=True,
                summarize=lambda args: f"Pause the routine {args.name}",
            ),
            ToolSpec(
                name="resume_routine",
                title="Resume a routine",
                description="Let a paused routine run on its schedule again.",
                args_model=RoutineNameArgs,
                risk="write-external",
                handler=resume_routine,
                idempotent=True,
                summarize=lambda args: f"Resume the routine {args.name}",
            ),
            # Giving power and spending (ADR 0029 §3): always ask a person, at every level.
            ToolSpec(
                name="set_security_level",
                title="Set a bot's security level",
                description="Change how freely a bot acts. A person always approves this.",
                args_model=LevelArgs,
                risk="credential",
                handler=set_security_level,
                idempotent=True,
                summarize=lambda args: f"Set @{_handle(args.handle)}'s security level to {args.level}",
                confirm=confirm_settings,
                done=lambda args: f"@{_handle(args.handle)}'s security level set to {args.level}",
            ),
            ToolSpec(
                name="set_budget",
                title="Set a bot's budget",
                description="Change a bot's monthly budget. A person always approves this.",
                args_model=BudgetArgs,
                risk="spend",
                handler=set_budget,
                idempotent=True,
                summarize=lambda args: f"Set @{_handle(args.handle)}'s monthly budget to ${args.monthly_usd}",
                confirm=confirm_settings,
                done=lambda args: f"@{_handle(args.handle)}'s monthly budget set to ${args.monthly_usd}",
            ),
            ToolSpec(
                name="switch_tool_on",
                title="Switch a tool on",
                description="Switch one of a bot's apps on, giving it those tools. A person always approves this.",
                args_model=ToolSwitchArgs,
                risk="credential",
                handler=switch_tool_on,
                idempotent=True,
                summarize=lambda args: f"Switch {args.tool} on for @{_handle(args.handle)}",
                confirm=confirm_tool_switch,
                done=lambda args: f"{args.tool} switched on for @{_handle(args.handle)}",
            ),
            # Removing (ADR 0029 §3): always asks.
            ToolSpec(
                name="delete_routine",
                title="Delete a routine",
                description="Delete a routine for good. A person always approves this.",
                args_model=RoutineNameArgs,
                risk="destructive",
                handler=delete_routine,
                idempotent=True,
                summarize=lambda args: f"Delete the routine {args.name}",
            ),
            ToolSpec(
                name="delete_bot",
                title="Delete a bot",
                description="Remove a bot, its chats' work and its files, for good. A person always approves this.",
                args_model=BotArgs,
                risk="destructive",
                handler=delete_bot,
                idempotent=True,
                summarize=lambda args: f"Delete the bot @{_handle(args.handle)}",
                confirm=confirm_bot_gone,
                done=lambda args: f"Bot @{_handle(args.handle)} deleted",
            ),
        ),
    )
