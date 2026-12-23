"""The Files tools a bot calls (ADR 0017 §4), through the app's own registry as a run calls them:
its folder, the shared one, text and other files, and the same rules as people's uploads."""

from collections.abc import AsyncIterator
from typing import Any

import pytest

from src.services.file_tools import ToolFailed
from tests.support.bot_at_work import BotAtWork, a_bot_at_work
from tests.support.pdf import a_pdf


@pytest.fixture
async def inbox_manager() -> AsyncIterator[BotAtWork]:
    async with a_bot_at_work("Inbox Manager") as work:
        yield work


async def test_a_bot_saves_lists_and_reads_its_own_files(inbox_manager: BotAtWork) -> None:
    saved = await inbox_manager.call("files.save", path="reports/march.md", text="# March\nAll good.")
    assert saved["saved"] == "botdesk/inbox-manager/reports/march.md"

    listed = await inbox_manager.call("files.list")
    assert listed["folder"] == "botdesk/inbox-manager"
    assert [(f["path"], f["type"]) for f in listed["files"]] == [("reports/march.md", "text/markdown")]

    read = await inbox_manager.call("files.read", path="reports/march.md")
    assert read["text"] == "# March\nAll good."

    # People see what the bot saved, in the bot's Files.
    files = await inbox_manager.client.get(f"{inbox_manager.org}/files", params={"botId": inbox_manager.bot["id"]})
    assert [f["path"] for f in files.json()] == ["reports/march.md"]


async def test_long_text_comes_in_parts(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="long.txt", text="a" * 20_000 + "b" * 5)
    first = await inbox_manager.call("files.read", path="long.txt")
    assert (len(first["text"]), first["next_start"]) == (20_000, 20_000)
    rest = await inbox_manager.call("files.read", path="long.txt", start=first["next_start"])
    assert (rest["text"], "next_start" in rest) == ("bbbbb", False)


async def test_files_that_are_not_text_say_what_they_are(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("logo.png", b"\x89PNG\r\n\x1a\n", "image/png")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("files.read", path="logo.png")
    assert (read["type"], read["size"], "text" in read) == ("image/png", 8, False)


async def test_the_shared_folder_is_separate(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="brand.md", text="Be kind.", shared=True)
    assert (await inbox_manager.call("files.list"))["files"] == []
    shared = await inbox_manager.call("files.list", shared=True)
    assert (shared["folder"], [f["path"] for f in shared["files"]]) == ("botdesk/_shared", ["brand.md"])


async def test_deleting_and_missing_files(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="old.txt", text="x")
    assert (await inbox_manager.call("files.delete", path="old.txt")) == {"deleted": "old.txt"}
    with pytest.raises(ToolFailed, match=r"no file called old\.txt"):
        await inbox_manager.call("files.read", path="old.txt")


async def test_bots_follow_the_same_path_rules_as_people(inbox_manager: BotAtWork) -> None:
    with pytest.raises(ToolFailed, match="usable file path"):
        await inbox_manager.call("files.save", path="../other-bot/x.txt", text="x")


async def test_a_bot_reads_a_pdf_as_text_page_by_page(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("report.pdf", a_pdf("Revenue grew 12 percent", "Costs fell"), "application/pdf")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("files.read", path="report.pdf")
    assert read["text"] == "--- Page 1 ---\nRevenue grew 12 percent\n\n--- Page 2 ---\nCosts fell"


async def test_a_damaged_pdf_says_so(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("broken.pdf", b"%PDF-1.4 not really", "application/pdf")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    read = await inbox_manager.call("files.read", path="broken.pdf")
    assert read["text"] == ""
    assert "couldn't be read" in read["note"] or "no text" in read["note"]


async def test_saving_and_deleting_are_confirmed_by_reading_storage_back(inbox_manager: BotAtWork) -> None:
    async def confirmed(tool: str, **args: Any) -> tuple[bool, str]:
        registered = inbox_manager.app.state.runs.registry.get(f"files.{tool}")
        assert registered is not None and registered.spec.confirm is not None
        found = await registered.spec.confirm(registered.spec.args_model(**args), {}, inbox_manager.ctx)
        return found.confirmed, found.detail

    await inbox_manager.call("files.save", path="report.md", text="Total: 42")
    assert await confirmed("save", path="report.md", text="Total: 42") == (
        True,
        "BotDesk read it back and it holds what was saved.",
    )
    assert (await confirmed("save", path="report.md", text="Total: 43"))[0] is False
    assert await confirmed("save", path="other.md", text="x") == (False, "There's no such file.")
    assert await confirmed("delete", path="report.md") == (False, "The file is still there.")
    await inbox_manager.call("files.delete", path="report.md")
    assert await confirmed("delete", path="report.md") == (True, "The file isn't there any more.")
