"""Reading back what a write tool did (ADR 0041 §1): is the email in Sent, is the draft there, does the
thread have the label. One GET each, made by BotDesk right after the call worked.

A 404 is an answer ("Gmail has no such email"): not confirmed. Any other failure raises, and people
read that BotDesk couldn't look. Nothing from the mail itself goes into what people read.
"""

from typing import Any
from urllib.parse import quote

from botdesk_plugin_sdk import Confirmation, ToolContext, ToolResult

from botdesk_gmail import api


def _account(ctx: ToolContext) -> str | None:
    return ctx.connection.account_label if ctx.connection else None


def _link(ctx: ToolContext, folder: str, message_or_thread_id: str) -> str | None:
    """Gmail's own page for it, in the mailbox the bot used."""
    account = _account(ctx)
    if not account or "@" not in account or not message_or_thread_id:
        return None
    return f"https://mail.google.com/mail/?authuser={quote(account)}#{folder}/{quote(message_or_thread_id)}"


async def _get(ctx: ToolContext, path: str, *, what: str) -> dict[str, Any] | None:
    """What Gmail has at `path`, without its content, or None when it has nothing there."""
    try:
        found = await api.get(ctx.http, path, what=what, account=_account(ctx), params={"format": "minimal"})
    except api.GmailError as error:
        if error.status == 404:
            return None
        raise
    return found if isinstance(found, dict) else {}


async def sent(_args: Any, result: ToolResult, ctx: ToolContext) -> Confirmation:
    message_id = str(result.get("id") or "")
    found = await _get(ctx, f"messages/{message_id}", what="that email") if message_id else None
    if found is None:
        return Confirmation(False, "Gmail has no such email.")
    if "SENT" not in (found.get("labelIds") or []):
        return Confirmation(False, "Gmail has the email, but not in its Sent folder.")
    return Confirmation(True, "BotDesk found it in Gmail's Sent folder.", _link(ctx, "sent", message_id))


async def drafted(_args: Any, result: ToolResult, ctx: ToolContext) -> Confirmation:
    draft_id = str(result.get("draftId") or "")
    if not draft_id or await _get(ctx, f"drafts/{draft_id}", what="that draft") is None:
        return Confirmation(False, "Gmail has no such draft.")
    link = _link(ctx, "drafts", str(result.get("messageId") or ""))
    return Confirmation(True, "BotDesk found it in Gmail's Drafts.", link)


async def _thread_labels(ctx: ToolContext, thread_id: str) -> list[set[str]] | None:
    """Each message's labels, or None when Gmail has no such thread."""
    found = await _get(ctx, f"threads/{thread_id}", what="that thread")
    if found is None:
        return None
    return [set(message.get("labelIds") or []) for message in found.get("messages") or [] if isinstance(message, dict)]


NO_THREAD = Confirmation(False, "Gmail has no such email thread.")


async def labels_added(args: Any, _result: ToolResult, ctx: ToolContext) -> Confirmation:
    messages = await _thread_labels(ctx, args.thread_id)
    if messages is None:
        return NO_THREAD
    missing = [label for label in args.label_ids if not any(label in labels for labels in messages)]
    if missing:
        return Confirmation(False, f"The thread doesn't have {', '.join(missing)} in Gmail.")
    return Confirmation(True, "The thread has it in Gmail.", _link(ctx, "all", args.thread_id))


async def labels_removed(args: Any, _result: ToolResult, ctx: ToolContext) -> Confirmation:
    messages = await _thread_labels(ctx, args.thread_id)
    if messages is None:
        return NO_THREAD
    kept = [label for label in args.label_ids if any(label in labels for labels in messages)]
    if kept:
        return Confirmation(False, f"The thread still has {', '.join(kept)} in Gmail.")
    return Confirmation(True, "The thread doesn't have it any more in Gmail.", _link(ctx, "all", args.thread_id))


async def archived(args: Any, _result: ToolResult, ctx: ToolContext) -> Confirmation:
    messages = await _thread_labels(ctx, args.thread_id)
    if messages is None:
        return NO_THREAD
    if any("INBOX" in labels for labels in messages):
        return Confirmation(False, "The thread is still in the inbox.")
    return Confirmation(True, "It's out of the inbox.", _link(ctx, "all", args.thread_id))


async def trashed(args: Any, _result: ToolResult, ctx: ToolContext) -> Confirmation:
    messages = await _thread_labels(ctx, args.thread_id)
    if messages is None:
        return NO_THREAD
    if not messages or not all("TRASH" in labels for labels in messages):
        return Confirmation(False, "Not all of the thread is in Gmail's Trash.")
    return Confirmation(True, "BotDesk found it in Gmail's Trash.", _link(ctx, "trash", args.thread_id))
