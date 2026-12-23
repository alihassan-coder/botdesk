"""Putting back what a write tool changed (ADR 0051): labels, archive, Trash, drafts.

An undo goes by what the call noted in its result, message by message, never by the opposite of the call: a
label the thread had before stays. It looks at the mail again first, so what a person did since stays too, and
running it twice does no harm. Nothing is ever deleted for good: a draft goes to Gmail's Trash.

Nothing from the mail itself goes into what people read.
"""

from typing import Any

from botdesk_plugin_sdk import ToolContext, ToolResult, UndoResult

from botdesk_gmail import api

NOT_NOTED = UndoResult(False, "BotDesk noted no change here, so there's nothing to put back.")
NO_THREAD = UndoResult(False, "Gmail doesn't have this email any more, so there's nothing to put back.")
MOVED = UndoResult(False, "This email was moved to Trash or Spam since, so it stays there.")
REFUSED = UndoResult(False, "Gmail won't take this back: the label or the email may be gone.")
EDITED = UndoResult(False, "This draft was edited since, so it stays.")
NO_DRAFT = UndoResult(False, "This draft was sent or deleted since, so there's nothing to undo.")
IN_TRASH = UndoResult(True, "The draft is in Gmail's Trash.")

_OUT_OF_SIGHT = frozenset({"TRASH", "SPAM"})


def _account(ctx: ToolContext) -> str | None:
    return ctx.connection.account_label if ctx.connection else None


# What a call changed, noted before it does (`changed` in its result)


def adding(before: api.Labels, label_ids: list[str]) -> list[dict[str, Any]]:
    """What adding these labels to the thread changes: `[{"labels": [...], "messages": [...]}]`."""
    return _changes({label: [m for m, labels in before.items() if label not in labels] for label in label_ids})


def removing(before: api.Labels, label_ids: list[str]) -> list[dict[str, Any]]:
    """What taking these labels off the thread changes, as `adding` notes it."""
    return _changes({label: [m for m, labels in before.items() if label in labels] for label in label_ids})


def trashing(before: api.Labels) -> dict[str, list[str]]:
    """The messages that weren't in Trash yet, those that were in the inbox apart."""
    moved = {message: labels for message, labels in before.items() if "TRASH" not in labels}
    return {
        "inbox": [message for message, labels in moved.items() if "INBOX" in labels],
        "others": [message for message, labels in moved.items() if "INBOX" not in labels],
    }


def _changes(messages_of: dict[str, list[str]]) -> list[dict[str, Any]]:
    """Labels that changed on the same messages together: usually one line, however long the thread."""
    together: dict[tuple[str, ...], list[str]] = {}
    for label, messages in messages_of.items():
        if messages:
            together.setdefault(tuple(messages), []).append(label)
    return [{"labels": labels, "messages": list(messages)} for messages, labels in together.items()]


def _noted(result: ToolResult) -> list[tuple[list[str], list[str]]]:
    changed = result.get("changed")
    return [(list(c["labels"]), list(c["messages"])) for c in changed] if isinstance(changed, list) else []


# Where that is, for the order of undoing (`ToolSpec.changed`): a label on a thread is a place of its own, a
# draft is one in its thread, and Trash takes the whole thread.


def changed_labels(result: ToolResult) -> list[tuple[str, ...]]:
    return [(str(result.get("threadId")), label) for labels, _ in _noted(result) for label in labels]


def changed_thread(result: ToolResult) -> list[tuple[str, ...]]:
    changed = result.get("changed")
    return [(str(result.get("threadId")),)] if isinstance(changed, dict) and any(changed.values()) else []


def made_draft(result: ToolResult) -> list[tuple[str, ...]]:
    thread, draft, message = (str(result.get(key) or "") for key in ("threadId", "draftId", "messageId"))
    return [(thread, message)] if draft and message else []


# Undoing it


async def add_labels(args: Any, result: ToolResult, ctx: ToolContext) -> UndoResult:
    if not (changed := _noted(result)):
        return NOT_NOTED
    now = await api.thread_labels(ctx.http, args.thread_id, account=_account(ctx))
    if not any(message in now for _, messages in changed for message in messages):
        return NO_THREAD
    for labels, messages in changed:
        still = [message for message in messages if now.get(message, frozenset()) & set(labels)]
        if still and not await _relabel(ctx, still, removeLabelIds=labels):
            return REFUSED
    return UndoResult(True, f"{_the_labels(args)} off the thread again.")


async def remove_labels(args: Any, result: ToolResult, ctx: ToolContext) -> UndoResult:
    return await _put_back(args.thread_id, result, ctx, f"{_the_labels(args)} back on the thread.")


def _the_labels(args: Any) -> str:
    return "The label is" if len(args.label_ids) == 1 else "The labels are"


async def archive(args: Any, result: ToolResult, ctx: ToolContext) -> UndoResult:
    return await _put_back(args.thread_id, result, ctx, "The thread is back in the inbox.")


async def _put_back(thread_id: str, result: ToolResult, ctx: ToolContext, done: str) -> UndoResult:
    if not (changed := _noted(result)):
        return NOT_NOTED
    now = await api.thread_labels(ctx.http, thread_id, account=_account(ctx))
    there = {message: now[message] for _, messages in changed for message in messages if message in now}
    if not there:
        return NO_THREAD
    # A label like INBOX would pull a message out of where a person put it.
    if all(labels & _OUT_OF_SIGHT for labels in there.values()):
        return MOVED
    for labels, messages in changed:
        without = [
            message
            for message in messages
            if message in there and not there[message] & _OUT_OF_SIGHT and not set(labels) <= there[message]
        ]
        if without and not await _relabel(ctx, without, addLabelIds=labels):
            return REFUSED
    return UndoResult(True, done)


async def trash(args: Any, result: ToolResult, ctx: ToolContext) -> UndoResult:
    changed = result.get("changed")
    if not isinstance(changed, dict) or not any(changed.values()):
        return NOT_NOTED
    now = await api.thread_labels(ctx.http, args.thread_id, account=_account(ctx), drafts=True)
    noted = [message for messages in changed.values() for message in messages]
    if not any(message in now for message in noted):
        return NO_THREAD
    in_trash = {message for message in noted if "TRASH" in now.get(message, frozenset())}
    # Gmail takes no label off a draft, so a reply someone had started is taken out by itself.
    drafts = {message for message in in_trash if "DRAFT" in now[message]}
    for group, change in (("inbox", {"addLabelIds": ["INBOX"]}), ("others", {})):
        messages = [message for message in changed.get(group) or [] if message in in_trash - drafts]
        if messages and not await _relabel(ctx, messages, removeLabelIds=["TRASH"], **change):
            return REFUSED
    for message in sorted(drafts):
        await api.post(ctx.http, f"messages/{message}/untrash", what="that draft", account=_account(ctx))
    return UndoResult(True, "The thread is out of Gmail's Trash.")


async def create_draft(_args: Any, result: ToolResult, ctx: ToolContext) -> UndoResult:
    """Into Trash, and only while it's the very text the bot wrote: Gmail gives a draft a new message each time
    it's edited (developers.google.com/workspace/gmail/api/guides/drafts). Sending or deleting it takes the
    draft away. One in Trash may be answered with nothing, so its message is looked up too."""
    draft_id, message_id = str(result.get("draftId") or ""), str(result.get("messageId") or "")
    if not draft_id or not message_id:
        return NOT_NOTED
    draft = await api.find(ctx.http, f"drafts/{draft_id}", what="that draft", account=_account(ctx))
    message = (draft or {}).get("message") or {}
    if draft is not None and str(message.get("id") or "") != message_id:
        return EDITED
    if draft is None:
        message = await api.find(ctx.http, f"messages/{message_id}", what="that draft", account=_account(ctx)) or {}
    if "TRASH" in (message.get("labelIds") or []):
        return IN_TRASH  # an earlier try got this far
    if draft is None:
        return NO_DRAFT
    try:
        await api.post(ctx.http, f"messages/{message_id}/trash", what="that draft", account=_account(ctx))
    except api.GmailError as error:
        if error.status == 404:
            return EDITED  # its text was replaced in this very moment
        raise
    return IN_TRASH


async def _relabel(ctx: ToolContext, messages: list[str], **change: list[str]) -> bool:
    """One change to exactly these messages, in one request. False: Gmail doesn't know the label or an email."""
    try:
        await api.relabel(ctx.http, {"ids": messages, **change}, account=_account(ctx))
    except api.GmailError as error:
        if error.status in (400, 404):
            return False
        raise
    return True
