"""The Follow-ups plugin (ADR 0054): a bot comes back to the same chat by itself, once, at a time it sets.

A core plugin like Team: always loaded, its id reserved, not an app people connect. Every bot has it switched on;
the bot's Tools tab can switch it off. The handlers only check arguments and call `FollowUpAccess`, which the app
provides (`services/follow_up_tools.py`).
"""

from typing import Any, Protocol

from botdesk_plugin_sdk import PluginManifest, ToolContext, ToolResult, ToolSpec
from pydantic import BaseModel, Field

FOLLOW_UPS_PLUGIN_ID = "follow-ups"
SET_FOLLOW_UP = f"{FOLLOW_UPS_PLUGIN_ID}.set"


class SetArgs(BaseModel):
    title: str = Field(
        min_length=1,
        max_length=120,
        description='One short line for people, like "Check whether Sara replied". They see it on a card.',
    )
    what: str = Field(
        min_length=1,
        max_length=4000,
        description=(
            "What to do then, as a note to yourself that makes sense on its own: what this is about, what to look at "
            "(names, addresses, ids), what counts as done, and what to do in each case."
        ),
    )
    at: str | None = Field(
        default=None,
        max_length=40,
        description='When: a date and time on the person\'s clock, like "2026-03-05 09:00". Or use one of `in_…`.',
    )
    in_minutes: int | None = Field(default=None, ge=1, le=129_600, description="When: in this many minutes.")
    in_hours: float | None = Field(default=None, gt=0, le=2_160, description="When: in this many hours.")
    in_days: int | None = Field(
        default=None, ge=1, le=90, description="When: this many days from now, at the same time of day."
    )
    until: str | None = Field(
        default=None,
        max_length=40,
        description=(
            'Only when the person gave an end ("until Friday"): the last day you may keep coming back for this, like '
            '"2026-03-06". Give it with the first follow-up; the ones after it keep it.'
        ),
    )
    nothing_new: bool = Field(
        default=False,
        description=(
            "Only when you came back by yourself, checked, and there's nothing worth telling anyone: sets the next "
            "check without posting a message. Don't write an answer then."
        ),
    )


class ListArgs(BaseModel):
    pass


class CancelArgs(BaseModel):
    id: str = Field(min_length=1, max_length=64, description="The follow-up's id, from set or list.")


class FollowUpAccess(Protocol):
    """What the tools do, provided by the app. Each method raises an exception whose message is for the bot when
    it can't (too soon, too many)."""

    async def set(self, ctx: ToolContext, *, args: SetArgs) -> ToolResult: ...
    async def list(self, ctx: ToolContext) -> ToolResult: ...
    async def cancel(self, ctx: ToolContext, *, follow_up_id: str) -> ToolResult: ...


class _Unavailable:
    """Where the app gave no `FollowUpAccess` (a registry built only to read manifests)."""

    async def _refuse(self, *_: Any, **__: Any) -> ToolResult:
        raise RuntimeError("Follow-ups aren't available here.")

    set = list = cancel = _refuse


def manifest(access: FollowUpAccess | None = None) -> PluginManifest:
    follow_ups: FollowUpAccess = access or _Unavailable()

    async def set_one(args: SetArgs, ctx: ToolContext) -> ToolResult:
        return await follow_ups.set(ctx, args=args)

    async def list_them(_args: ListArgs, ctx: ToolContext) -> ToolResult:
        return await follow_ups.list(ctx)

    async def cancel_one(args: CancelArgs, ctx: ToolContext) -> ToolResult:
        return await follow_ups.cancel(ctx, follow_up_id=args.id)

    return PluginManifest(
        id=FOLLOW_UPS_PLUGIN_ID,
        name="Follow-ups",
        version="1.0.0",
        description="Come back to a chat by itself at a time it sets: to check on something, wait for an answer, or "
        "work on a goal until a date.",
        tools=(
            ToolSpec(
                name="set",
                title="Set a follow-up",
                description=(
                    "Come back to this chat by yourself once, at a time you set, and do what you wrote down. Use it "
                    "when someone asks you to check, wait or remind later, or the work has to wait for something. To "
                    "keep watching something or work on a goal until a date, set the next one each time you come back. "
                    "People see it on a card and can cancel it."
                ),
                args_model=SetArgs,
                risk="write-internal",
                handler=set_one,
                idempotent=True,
                summarize=lambda args: f"Set a follow-up: {args.title}",
                done=lambda args: f"Follow-up set: {args.title}",
            ),
            ToolSpec(
                name="list",
                title="List follow-ups",
                description="Your follow-ups that are waiting in this chat: when, and what for.",
                args_model=ListArgs,
                risk="read",
                handler=list_them,
                idempotent=True,
            ),
            ToolSpec(
                name="cancel",
                title="Cancel a follow-up",
                description=(
                    "Cancel one of your follow-ups in this chat: it's no longer needed, or you're about to set a "
                    "better one in its place."
                ),
                args_model=CancelArgs,
                risk="write-internal",
                handler=cancel_one,
                idempotent=True,
                done=lambda _args: "Follow-up cancelled",
            ),
        ),
    )
