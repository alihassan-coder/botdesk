"""The Files tools a bot calls (ADR 0017 §4), through the app's own registry as a run calls them:
its folder, the shared one, text and other files, and the same rules as people's uploads."""

import logging
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from botdesk_plugin_sdk import ToolContext
from fastapi import FastAPI

from src.services.file_tools import ToolFailed
from tests.conftest import TEST_SETTINGS, FakeProviders, api_client, sign_up


@dataclass
class BotAtWork:
    app: FastAPI
    client: httpx.AsyncClient
    org: str
    bot: dict[str, Any]
    ctx: ToolContext

    async def call(self, tool: str, **args: Any) -> dict[str, Any]:
        registered = self.app.state.runs.registry.get(f"files.{tool}")
        assert registered is not None
        result: dict[str, Any] = await registered.spec.handler(registered.spec.args_model(**args), self.ctx)
        return result


@pytest.fixture
async def inbox_manager() -> AsyncIterator[BotAtWork]:
    """Inbox Manager in a run of its own (a DM message starts one; runs never start in tests)."""
    async with api_client(TEST_SETTINGS, FakeProviders()) as (app, client):
        me = await sign_up(client)
        org_id = me["organizations"][0]["id"]
        org = f"/api/v1/orgs/{org_id}"
        bot = (await client.post(f"{org}/bots", json={"name": "Inbox Manager"})).json()
        thread = (await client.post(f"{org}/threads/dm", json={"botId": bot["id"]})).json()
        run_id = (await client.post(f"{org}/threads/{thread['id']}/messages", json={"text": "Hi"})).json()["runIds"][0]
        ctx = ToolContext(
            org_id=uuid.UUID(org_id),
            bot_id=uuid.UUID(bot["id"]),
            run_id=uuid.UUID(run_id),
            tool_call_id="call-1",
            idempotency_key=f"{run_id}:call-1",
            logger=logging.getLogger("test"),
        )
        yield BotAtWork(app, client, org, bot, ctx)


async def test_a_bot_saves_lists_and_reads_its_own_files(inbox_manager: BotAtWork) -> None:
    saved = await inbox_manager.call("save", path="reports/march.md", text="# March\nAll good.")
    assert saved["saved"] == "botdesk/inbox-manager/reports/march.md"

    listed = await inbox_manager.call("list")
    assert listed["folder"] == "botdesk/inbox-manager"
    assert [(f["path"], f["type"]) for f in listed["files"]] == [("reports/march.md", "text/markdown")]

    read = await inbox_manager.call("read", path="reports/march.md")
    assert read["text"] == "# March\nAll good."

    # People see what the bot saved, in the bot's Files.
    files = await inbox_manager.client.get(f"{inbox_manager.org}/files", params={"botId": inbox_manager.bot["id"]})
    assert [f["path"] for f in files.json()] == ["reports/march.md"]


async def test_long_text_comes_in_parts(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("save", path="long.txt", text="a" * 20_000 + "b" * 5)
    first = await inbox_manager.call("read", path="long.txt")
    assert (len(first["text"]), first["next_start"]) == (20_000, 20_000)
    rest = await inbox_manager.call("read", path="long.txt", start=first["next_start"])
    assert (rest["text"], "next_start" in rest) == ("bbbbb", False)


async def test_files_that_are_not_text_say_what_they_are(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("logo.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("read", path="logo.png")
    assert (read["type"], read["size"], "text" in read) == ("image/png", 8, False)


async def test_the_shared_folder_is_separate(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("save", path="brand.md", text="Be kind.", shared=True)
    assert (await inbox_manager.call("list"))["files"] == []
    shared = await inbox_manager.call("list", shared=True)
    assert (shared["folder"], [f["path"] for f in shared["files"]]) == ("botdesk/_shared", ["brand.md"])


async def test_deleting_and_missing_files(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("save", path="old.txt", text="x")
    assert (await inbox_manager.call("delete", path="old.txt")) == {"deleted": "old.txt"}
    with pytest.raises(ToolFailed, match=r"no file called old\.txt"):
        await inbox_manager.call("read", path="old.txt")


async def test_bots_follow_the_same_path_rules_as_people(inbox_manager: BotAtWork) -> None:
    with pytest.raises(ToolFailed, match="usable file path"):
        await inbox_manager.call("save", path="../other-bot/x.txt", text="x")


def _pdf(*pages: str) -> bytes:
    """A small real PDF with one line of text per page."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>"]
    kids = " ".join(f"{3 + 2 * n} 0 R" for n in range(len(pages)))
    objects.append(f"<< /Type /Pages /Kids [{kids}] /Count {len(pages)} >>")
    font = 3 + 2 * len(pages)
    for n, text in enumerate(pages):
        stream = f"BT /F1 18 Tf 72 720 Td ({text}) Tj ET"
        objects.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {4 + 2 * n} 0 R "
            f"/Resources << /Font << /F1 {font} 0 R >> >> >>"
        )
        objects.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
    objects.append("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>")
    out, offsets = b"%PDF-1.4\n", []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{offset:010d} 00000 n \n" for offset in offsets).encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return out


async def test_a_bot_reads_a_pdf_as_text_page_by_page(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("report.pdf", _pdf("Revenue grew 12 percent", "Costs fell"), "application/pdf")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("read", path="report.pdf")
    assert read["text"] == "--- Page 1 ---\nRevenue grew 12 percent\n\n--- Page 2 ---\nCosts fell"


async def test_a_damaged_pdf_says_so(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("broken.pdf", b"%PDF-1.4 not really", "application/pdf")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("read", path="broken.pdf")
    assert read["text"] == ""
    assert "couldn't be read" in read["note"] or "no text" in read["note"]


async def test_saving_and_deleting_are_confirmed_by_reading_storage_back(inbox_manager: BotAtWork) -> None:
    async def confirmed(tool: str, **args: Any) -> tuple[bool, str]:
        registered = inbox_manager.app.state.runs.registry.get(f"files.{tool}")
        assert registered is not None and registered.spec.confirm is not None
        found = await registered.spec.confirm(registered.spec.args_model(**args), {}, inbox_manager.ctx)
        return found.confirmed, found.detail

    await inbox_manager.call("save", path="report.md", text="Total: 42")
    assert await confirmed("save", path="report.md", text="Total: 42") == (
        True,
        "BotDesk read it back and it holds what was saved.",
    )
    assert (await confirmed("save", path="report.md", text="Total: 43"))[0] is False
    assert await confirmed("save", path="other.md", text="x") == (False, "There's no such file.")
    assert await confirmed("delete", path="report.md") == (False, "The file is still there.")
    await inbox_manager.call("delete", path="report.md")
    assert await confirmed("delete", path="report.md") == (True, "The file isn't there any more.")
