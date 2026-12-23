"""Undoing the write tools (ADR 0051) in a small fake mailbox that does what Gmail's docs say: labels live on
messages, a draft gets a new message each time it's edited, `batchModify` answers with nothing.

Each test does something with the tool itself, lets a person do something in between, and looks at what is left
in the mailbox."""

import json as jsonlib
import uuid
from collections.abc import Mapping
from typing import Any

import pytest
from botdesk_plugin_sdk import ConnectionInfo, HttpResponse, ToolContext, ToolResult, UndoResult
from botdesk_plugin_sdk.testing import call_tool, make_context, undo_call

from botdesk_gmail import GMAIL_API, GmailError, gmail_plugin

USERS_ME = f"{GMAIL_API}/gmail/v1/users/me/"
THREAD = {"thread_id": "18f0a0"}
MAIL = {"to": ["sara@acme.dev"], "subject": "Launch", "body": "Thursday at 3 PM works."}


class Mailbox:
    """One thread and its messages' labels, and drafts (`draft id: message id`)."""

    def __init__(self, **messages: set[str]) -> None:
        self.messages = {name: set(labels) for name, labels in messages.items()}
        self.drafts: dict[str, str] = {}
        self.own_labels = {"Label_7", "Label_12"}
        self.down = False
        self.changes = 0  # requests that could change something

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Any = None,
        json: Any = None,
        data: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> HttpResponse:
        if self.down:
            return HttpResponse(503)
        self.changes += method != "GET"
        match method, url.removeprefix(USERS_ME).split("/"):
            case "GET", ["threads", _]:
                thread = {"id": "18f0a0", "messages": [self._message(name) for name in self.messages]}
                return self._said(thread if self.messages else None)
            case "GET", ["messages", name]:
                return self._said(self._message(name) if name in self.messages else None)
            case "GET", ["drafts", draft]:
                found = self.drafts.get(draft)
                return self._said({"id": draft, "message": self._message(found)} if found else None)
            case "POST", ["drafts"]:
                self.drafts["r-1"] = "d1"
                self.messages["d1"] = {"DRAFT"}
                return self._said({"id": "r-1", "message": {"id": "d1", "threadId": "d1"}})
            case "POST", ["threads", _, "modify"]:
                names = [name for name, labels in self.messages.items() if "DRAFT" not in labels]
                return self._relabel(names, json, {"id": "18f0a0"})
            case "POST", ["messages", "batchModify"]:
                return self._relabel(json["ids"], json, None)
            case "POST", ["threads", _, "trash"]:
                for labels in self.messages.values():
                    labels.discard("INBOX")
                    labels.add("TRASH")
                return self._said({"id": "18f0a0"})
            case "POST", ["messages", name, "trash" | "untrash" as where]:
                if name not in self.messages:
                    return HttpResponse(404)
                (self.messages[name].add if where == "trash" else self.messages[name].discard)("TRASH")
                return self._said({"id": name})
        raise AssertionError(f"The mailbox doesn't know {method} {url}")

    def _message(self, name: str) -> dict[str, Any]:
        return {"id": name, "labelIds": sorted(self.messages[name])}

    def _relabel(self, names: list[str], change: dict[str, list[str]], answer: Any) -> HttpResponse:
        add, remove = set(change.get("addLabelIds", ())), set(change.get("removeLabelIds", ()))
        if any(label.startswith("Label_") and label not in self.own_labels for label in add | remove):
            return HttpResponse(400)
        if any("DRAFT" in self.messages[name] for name in names):
            return HttpResponse(400)  # "You can't apply labels to draft messages."
        for name in names:
            self.messages[name] = (self.messages[name] | add) - remove
        return HttpResponse(204) if answer is None else self._said(answer)

    @staticmethod
    def _said(answer: Any) -> HttpResponse:
        return HttpResponse(404) if answer is None else HttpResponse(200, content=jsonlib.dumps(answer).encode())


def ctx(mailbox: Mailbox) -> ToolContext:
    ali = ConnectionInfo(id=uuid.uuid4(), connector_id="gmail", account_label="ali@acme.dev", owner_kind="member")
    return make_context(http=mailbox, connection=ali)


async def do(mailbox: Mailbox, tool: str, args: dict[str, Any]) -> ToolResult:
    return await call_tool(gmail_plugin(), tool, args, ctx(mailbox))


async def undo(mailbox: Mailbox, tool: str, args: dict[str, Any], result: ToolResult) -> UndoResult:
    return await undo_call(gmail_plugin(), tool, args, result, ctx(mailbox))


def labels(*ids: str) -> dict[str, Any]:
    return {**THREAD, "label_ids": list(ids)}


# Labels


async def test_undoing_added_labels_takes_off_only_what_the_bot_added() -> None:
    mailbox = Mailbox(m1={"INBOX", "Label_7"}, m2={"INBOX"})
    result = await do(mailbox, "add_labels", labels("Label_7", "STARRED"))
    assert result["changed"] == [
        {"labels": ["Label_7"], "messages": ["m2"]},
        {"labels": ["STARRED"], "messages": ["m1", "m2"]},
    ]
    mailbox.messages["m3"] = {"INBOX", "STARRED"}  # a new email in the thread that a person starred
    for _ in range(2):  # again after a crash in the middle
        assert (await undo(mailbox, "add_labels", labels("Label_7", "STARRED"), result)).undone is True
        assert mailbox.messages == {"m1": {"INBOX", "Label_7"}, "m2": {"INBOX"}, "m3": {"INBOX", "STARRED"}}


async def test_a_label_the_thread_had_before_stays() -> None:
    mailbox = Mailbox(m1={"INBOX", "STARRED"})
    result = await do(mailbox, "add_labels", labels("STARRED"))
    changes = mailbox.changes
    came = await undo(mailbox, "add_labels", labels("STARRED"), result)
    assert came == UndoResult(False, "BotDesk noted no change here, so there's nothing to put back.")
    assert mailbox.messages == {"m1": {"INBOX", "STARRED"}} and mailbox.changes == changes


def places(tool: str, result: ToolResult) -> list[tuple[str, ...]]:
    (spec,) = [spec for spec in gmail_plugin().tools if spec.name == tool]
    assert spec.changed is not None
    return list(spec.changed(result))


async def test_each_tool_says_which_place_it_changed() -> None:
    """What BotDesk goes by to undo the last change of a thread first: Trash takes all of it, a label only itself."""
    mailbox = Mailbox(m1={"INBOX", "Label_7"}, m2={"INBOX"})
    added = await do(mailbox, "add_labels", labels("Label_7", "STARRED"))
    assert places("add_labels", added) == [("18f0a0", "Label_7"), ("18f0a0", "STARRED")]
    removed = await do(mailbox, "remove_labels", labels("Label_7", "UNREAD"))
    assert places("remove_labels", removed) == [("18f0a0", "Label_7")]  # it had no UNREAD
    assert places("archive", await do(mailbox, "archive", THREAD)) == [("18f0a0", "INBOX")]
    assert places("trash", await do(mailbox, "trash", THREAD)) == [("18f0a0",)]
    assert places("create_draft", await do(mailbox, "create_draft", MAIL)) == [("d1", "d1")]


async def test_a_call_that_changed_nothing_names_no_place() -> None:
    mailbox = Mailbox(m1={"STARRED", "TRASH"})
    for tool, args in (("add_labels", labels("STARRED")), ("archive", THREAD), ("trash", THREAD)):
        assert places(tool, await do(mailbox, tool, args)) == []
        assert places(tool, {"threadId": "18f0a0"}) == []  # from before changes were noted
    assert places("create_draft", {"draftId": "r-1"}) == []


async def test_a_call_from_before_changes_were_noted_is_left_alone() -> None:
    mailbox = Mailbox(m1={"STARRED"})
    for tool, args in (("add_labels", labels("STARRED")), ("archive", THREAD), ("trash", THREAD)):
        assert (await undo(mailbox, tool, args, {"threadId": "18f0a0"})).undone is False
    assert mailbox.changes == 0


async def test_undoing_removed_labels_puts_them_back_where_they_were() -> None:
    mailbox = Mailbox(m1={"UNREAD", "Label_7"}, m2={"Label_7"}, m3=set())
    result = await do(mailbox, "remove_labels", labels("UNREAD", "Label_7"))
    assert mailbox.messages == {"m1": set(), "m2": set(), "m3": set()}
    came = await undo(mailbox, "remove_labels", labels("UNREAD", "Label_7"), result)
    assert came == UndoResult(True, "The labels are back on the thread.")
    assert mailbox.messages == {"m1": {"UNREAD", "Label_7"}, "m2": {"Label_7"}, "m3": set()}


async def test_a_label_that_was_deleted_since_cant_come_back() -> None:
    mailbox = Mailbox(m1={"Label_7"})
    result = await do(mailbox, "remove_labels", labels("Label_7"))
    mailbox.own_labels.remove("Label_7")
    assert (await undo(mailbox, "remove_labels", labels("Label_7"), result)).undone is False


# Archive and Trash


async def test_undoing_an_archive_brings_back_what_was_in_the_inbox() -> None:
    mailbox = Mailbox(m1={"INBOX"}, m2={"SENT"}, m3={"INBOX"})
    result = await do(mailbox, "archive", THREAD)
    mailbox.messages["m3"] = {"TRASH"}  # a person threw this one away since
    assert (await undo(mailbox, "archive", THREAD, result)).undone is True
    assert mailbox.messages == {"m1": {"INBOX"}, "m2": {"SENT"}, "m3": {"TRASH"}}


async def test_an_archived_thread_a_person_threw_away_stays_in_trash() -> None:
    mailbox = Mailbox(m1={"INBOX"})
    result = await do(mailbox, "archive", THREAD)
    mailbox.messages["m1"] = {"TRASH"}
    came = await undo(mailbox, "archive", THREAD, result)
    assert came == UndoResult(False, "This email was moved to Trash or Spam since, so it stays there.")
    assert mailbox.messages == {"m1": {"TRASH"}}


async def test_undoing_trash_takes_out_what_the_bot_put_there() -> None:
    before = {"m1": {"INBOX", "UNREAD"}, "m2": {"SENT"}, "m3": {"TRASH"}, "m4": {"DRAFT"}}
    mailbox = Mailbox(**before)
    result = await do(mailbox, "trash", THREAD)
    assert all("TRASH" in found for found in mailbox.messages.values())
    for _ in range(2):
        assert await undo(mailbox, "trash", THREAD, result) == UndoResult(True, "The thread is out of Gmail's Trash.")
        assert mailbox.messages == before


async def test_a_thread_gmail_deleted_for_good_cant_come_back() -> None:
    mailbox = Mailbox(m1={"INBOX"})
    result = await do(mailbox, "trash", THREAD)
    mailbox.messages.clear()
    assert (await undo(mailbox, "trash", THREAD, result)).undone is False


# Drafts


async def test_a_draft_goes_to_trash_and_never_away_for_good() -> None:
    mailbox = Mailbox()
    result = await do(mailbox, "create_draft", MAIL)
    for _ in range(2):
        assert await undo(mailbox, "create_draft", MAIL, result) == UndoResult(True, "The draft is in Gmail's Trash.")
        assert mailbox.messages == {"d1": {"DRAFT", "TRASH"}}


async def test_a_draft_in_trash_that_gmail_lists_no_more_is_still_undone() -> None:
    mailbox = Mailbox()
    result = await do(mailbox, "create_draft", MAIL)
    mailbox.drafts.clear()
    mailbox.messages["d1"] = {"TRASH"}
    assert (await undo(mailbox, "create_draft", MAIL, result)).undone is True


async def test_a_draft_someone_edited_stays() -> None:
    mailbox = Mailbox()
    result = await do(mailbox, "create_draft", MAIL)
    mailbox.drafts["r-1"] = "d2"  # Gmail replaces a draft's message when it's edited
    mailbox.messages = {"d2": {"DRAFT"}}
    changes = mailbox.changes
    came = await undo(mailbox, "create_draft", MAIL, result)
    assert came == UndoResult(False, "This draft was edited since, so it stays.")
    assert mailbox.messages == {"d2": {"DRAFT"}} and mailbox.changes == changes


async def test_a_draft_that_was_sent_stays_sent() -> None:
    mailbox = Mailbox()
    result = await do(mailbox, "create_draft", MAIL)
    mailbox.drafts.clear()
    for sent in ({"s1": {"SENT"}}, {"d1": {"SENT"}}):  # a new message, or the same one with another label
        mailbox.messages = dict(sent)
        assert (await undo(mailbox, "create_draft", MAIL, result)).undone is False
        assert mailbox.messages == sent


# Gmail isn't there


async def test_when_gmail_cant_be_reached_it_isnt_said_to_be_undone_or_changed() -> None:
    mailbox = Mailbox(m1={"INBOX"})
    archived = await do(mailbox, "archive", THREAD)
    drafted = await do(mailbox, "create_draft", MAIL)
    mailbox.down = True
    for tool, args, result in (("archive", THREAD, archived), ("create_draft", MAIL, drafted)):
        with pytest.raises(GmailError):
            await undo(mailbox, tool, args, result)


def test_what_leaves_cant_be_undone() -> None:
    assert {tool.name for tool in gmail_plugin().tools if tool.undo} == {
        "add_labels",
        "remove_labels",
        "archive",
        "trash",
        "create_draft",
    }
