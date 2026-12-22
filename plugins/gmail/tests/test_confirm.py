"""Reading back what the write tools did (ADR 0041 §1), through `FakeHttp`: one GET each, and only
"Gmail has it" counts as confirmed."""

import uuid
from typing import Any

import pytest
from botdesk_plugin_sdk import Confirmation, ConnectionInfo
from botdesk_plugin_sdk.testing import FakeHttp, confirm_call, make_context

from botdesk_gmail import GMAIL_API, GmailError, gmail_plugin

USERS_ME = f"{GMAIL_API}/gmail/v1/users/me"
MAIL = {"to": ["sara@acme.dev"], "subject": "Launch", "body": "Thursday at 3 PM works."}
DRAFT = {**MAIL, "draft_id": "r-5512"}
LABELS = {"thread_id": "18f0a0", "label_ids": ["STARRED", "Label_12"]}
THREAD = {"thread_id": "18f0a0"}


async def confirm(http: FakeHttp, tool: str, args: dict[str, Any], result: dict[str, Any]) -> Confirmation:
    ali = ConnectionInfo(id=uuid.uuid4(), connector_id="gmail", account_label="ali@acme.dev", owner_kind="member")
    found = await confirm_call(gmail_plugin(), tool, args, result, make_context(http=http, connection=ali))
    assert [request.method for request in http.requests] == ["GET"]
    assert http.requests[0].params == {"format": "minimal"}
    return found


@pytest.mark.parametrize(("tool", "args"), [("send", MAIL), ("send_draft", DRAFT)])
async def test_a_sent_email_is_confirmed_by_gmails_sent_folder(tool: str, args: dict[str, Any]) -> None:
    http = FakeHttp(gmail_plugin())
    http.route("GET", f"{USERS_ME}/messages/18f0b1", json={"id": "18f0b1", "labelIds": ["SENT"]})
    found = await confirm(http, tool, args, {"sent": True, "id": "18f0b1", "threadId": "18f0b0"})
    assert (found.confirmed, found.detail) == (True, "BotDesk found it in Gmail's Sent folder.")
    assert found.link == "https://mail.google.com/mail/?authuser=ali%40acme.dev#sent/18f0b1"


async def test_an_email_gmail_doesnt_have_isnt_confirmed() -> None:
    http = FakeHttp(gmail_plugin())
    http.route("GET", f"{USERS_ME}/messages/18f0b1", status=404)
    found = await confirm(http, "send", MAIL, {"id": "18f0b1"})
    assert (found.confirmed, found.detail, found.link) == (False, "Gmail has no such email.", None)


async def test_when_gmail_cant_be_asked_nothing_is_claimed() -> None:
    http = FakeHttp(gmail_plugin())
    http.route("GET", f"{USERS_ME}/messages/18f0b1", status=503)
    with pytest.raises(GmailError):
        await confirm(http, "send", MAIL, {"id": "18f0b1"})


async def test_a_draft_is_confirmed_by_gmails_drafts() -> None:
    http = FakeHttp(gmail_plugin())
    http.route("GET", f"{USERS_ME}/drafts/r-5512", json={"id": "r-5512", "message": {"id": "18f0c1"}})
    found = await confirm(http, "create_draft", MAIL, {"draftId": "r-5512", "messageId": "18f0c1"})
    assert (found.confirmed, found.detail) == (True, "BotDesk found it in Gmail's Drafts.")


@pytest.mark.parametrize(
    ("tool", "args", "labels", "confirmed", "detail"),
    [
        ("add_labels", LABELS, [["STARRED", "Label_12", "INBOX"]], True, "The thread has it in Gmail."),
        ("add_labels", LABELS, [["STARRED"]], False, "The thread doesn't have Label_12 in Gmail."),
        ("remove_labels", LABELS, [["INBOX"], []], True, "The thread doesn't have it any more in Gmail."),
        ("remove_labels", LABELS, [["INBOX"], ["STARRED"]], False, "The thread still has STARRED in Gmail."),
        ("archive", THREAD, [["Label_12"], []], True, "It's out of the inbox."),
        ("archive", THREAD, [["Label_12"], ["INBOX"]], False, "The thread is still in the inbox."),
        ("trash", THREAD, [["TRASH"], ["TRASH"]], True, "BotDesk found it in Gmail's Trash."),
        ("trash", THREAD, [["TRASH"], ["INBOX"]], False, "Not all of the thread is in Gmail's Trash."),
        ("trash", THREAD, None, False, "Gmail has no such email thread."),
    ],
)
async def test_a_changed_thread_is_confirmed_by_its_labels(
    tool: str, args: dict[str, Any], labels: list[list[str]] | None, confirmed: bool, detail: str
) -> None:
    http = FakeHttp(gmail_plugin())
    if labels is None:
        http.route("GET", f"{USERS_ME}/threads/18f0a0", status=404)
    else:
        messages = [{"id": f"m{n}", "labelIds": found} for n, found in enumerate(labels)]
        http.route("GET", f"{USERS_ME}/threads/18f0a0", json={"id": "18f0a0", "messages": messages})
    found = await confirm(http, tool, args, {"threadId": "18f0a0"})
    assert (found.confirmed, found.detail) == (confirmed, detail)


def test_every_tool_that_changes_gmail_can_be_confirmed() -> None:
    changes = [tool for tool in gmail_plugin().tools if tool.risk != "read"]
    assert all(tool.confirm for tool in changes)
    done = {
        tool.name: tool.done_summary(tool.args_model.model_validate(args))
        for tool in changes
        for args in [
            {
                "send": MAIL,
                "create_draft": MAIL,
                "send_draft": DRAFT,
                "add_labels": LABELS,
                "remove_labels": LABELS,
            }.get(tool.name, THREAD)
        ]
    }
    assert done == {
        "send": "Email sent to sara@acme.dev",
        "create_draft": "Draft saved for sara@acme.dev",
        "send_draft": "Draft sent to sara@acme.dev",
        "add_labels": "Labels STARRED, Label_12 added to an email thread",
        "remove_labels": "Labels STARRED, Label_12 removed from an email thread",
        "archive": "Email thread archived",
        "trash": "Email thread moved to Trash",
    }
