"""The Files tools a bot calls (ADR 0017 §4), through the app's own registry as a run calls them:
its folder, the shared one, text and other files, and the same rules as people's uploads."""

import threading
import time
from collections.abc import AsyncIterator
from typing import Any

import pytest
from botdesk_plugin_sdk import NotDone, Retry

from src.runtime import tool_pipeline
from src.services import file_service, file_tools, storage_service, text_files
from src.services.file_tools import ToolFailed
from src.services.storage_service import OrgStorage
from src.services.text_files import Search
from tests.conftest import TEST_SETTINGS
from tests.files.test_storage_s3 import FakeS3, _storage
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
    """The bot reads every character: no part is cut on its way to the model, also of a file full of quotes and tags."""
    text = "\n".join(f'<td class="n">{number}</td>,"{number * 7}"' for number in range(1_500)) + "  \n" + "a" * 20_000
    await inbox_manager.call("files.save", path="long.txt", text=text)
    parts: list[str] = []
    start = 0
    while True:
        read = await inbox_manager.call("files.read", path="long.txt", start=start)
        assert "cut from the middle" not in tool_pipeline.success("files.read", read, untrusted=True).text
        parts.append(read["text"])
        if "next_start" not in read:
            break
        assert read["length"] == len(text)
        start = read["next_start"]
    assert "".join(parts) == text

    past_the_end = await inbox_manager.call("files.read", path="long.txt", start=900_000)
    assert past_the_end["text"] == "" and "ends before that" in past_the_end["note"]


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
    assert (await inbox_manager.call("files.delete", path="old.txt"))["deleted"] == "old.txt"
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


async def _confirmed(work: BotAtWork, tool: str, **args: Any) -> tuple[bool, str]:
    registered = work.app.state.runs.registry.get(tool)
    assert registered is not None and registered.spec.confirm is not None
    found = await registered.spec.confirm(registered.spec.args_model(**args), {}, work.ctx)
    return found.confirmed, found.detail


REPORT = "# March\n\nTotal: 42\nOwner: Ali\n"


async def test_a_bot_changes_one_part_and_the_rest_stays(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="march.md", text=REPORT)
    change = {"path": "march.md", "before": "Total: 42", "after": "Total: 43"}

    changed = await inbox_manager.call("files.edit", **change)

    assert (changed["changed"], changed["line"]) == ("march.md", 3)
    read = await inbox_manager.call("files.read", path="march.md")
    assert read["text"] == REPORT.replace("42", "43")
    assert await _confirmed(inbox_manager, "files.edit", **change) == (
        True,
        "BotDesk read it back and the change is there.",
    )
    await inbox_manager.call("files.save", path="march.md", text=REPORT)
    assert (await _confirmed(inbox_manager, "files.edit", **change))[0] is False

    await inbox_manager.call("files.edit", path="march.md", before="Owner: Ali\n", after="")  # taken out
    assert (await inbox_manager.call("files.read", path="march.md"))["text"] == "# March\n\nTotal: 42\n"


@pytest.mark.parametrize(
    ("before", "after", "why"),
    [
        ("Total: 44", "x", r"isn't in march\.md, so nothing was changed\. Read the file again"),
        ("total:  42", "x", r"Line 3 has the same words with other spaces, .* start=9 and copy it exactly"),
        ("a", "x", r"in march\.md 2 times \(lines 1, 3\), so nothing was changed"),
        ("Total: 42", "Total: 42", "the same as the old one"),
    ],
)
async def test_a_change_that_doesnt_fit_changes_nothing_and_says_what_to_do(
    inbox_manager: BotAtWork, before: str, after: str, why: str
) -> None:
    await inbox_manager.call("files.save", path="march.md", text=REPORT)
    with pytest.raises(Exception, match=why):
        await inbox_manager.call("files.edit", path="march.md", before=before, after=after)
    assert (await inbox_manager.call("files.read", path="march.md"))["text"] == REPORT


async def test_a_file_from_windows_keeps_its_line_breaks(inbox_manager: BotAtWork) -> None:
    upload = {"file": ("notes.txt", b"one\r\ntwo\r\nthree\r\n", "text/plain")}
    await inbox_manager.client.post(f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload)
    change = {"path": "notes.txt", "before": "one\ntwo", "after": "one\nand two"}
    await inbox_manager.call("files.edit", **change)
    assert (await inbox_manager.call("files.read", path="notes.txt"))["text"] == "one\r\nand two\r\nthree\r\n"
    assert (await _confirmed(inbox_manager, "files.edit", **change))[0] is True


async def test_a_change_doesnt_hold_up_everyone_else(inbox_manager: BotAtWork, monkeypatch: pytest.MonkeyPatch) -> None:
    """The text work of a big file runs beside the server's event loop, not on it."""
    ran_in: list[int] = []

    def noting_the_thread(*args: Any, **kwargs: Any) -> tuple[str, int]:
        ran_in.append(threading.get_ident())
        return text_files.replace_once(*args, **kwargs)

    monkeypatch.setattr(file_tools, "replace_once", noting_the_thread)
    await inbox_manager.call("files.save", path="march.md", text=REPORT)
    await inbox_manager.call("files.edit", path="march.md", before="42", after="43")
    assert ran_in and threading.get_ident() not in ran_in


async def test_only_text_can_be_changed_in_part(inbox_manager: BotAtWork) -> None:
    for name, data, kind in (("a.pdf", a_pdf("Hi"), "application/pdf"), ("old.txt", b"caf\xe9 one", "text/plain")):
        upload = {"file": (name, data, kind)}
        await inbox_manager.client.post(
            f"{inbox_manager.org}/files", data={"botId": inbox_manager.bot["id"]}, files=upload
        )
    with pytest.raises(ToolFailed, match="isn't a text file"):
        await inbox_manager.call("files.edit", path="a.pdf", before="Hi", after="Ho")
    with pytest.raises(ToolFailed, match="isn't saved as UTF-8"):
        await inbox_manager.call("files.edit", path="old.txt", before="one", after="two")
    with pytest.raises(ToolFailed, match=r"no file called none\.txt"):
        await inbox_manager.call("files.edit", path="none.txt", before="one", after="two")


async def test_a_change_never_overwrites_what_someone_saved_meanwhile(
    inbox_manager: BotAtWork, monkeypatch: pytest.MonkeyPatch
) -> None:
    await inbox_manager.call("files.save", path="march.md", text=REPORT)
    read, theirs = file_service.load, REPORT + "Seen by Sara\n"

    async def someone_saves_after_the_read(*args: Any, **kwargs: Any) -> bytes:
        data = await read(*args, **kwargs)
        monkeypatch.setattr(file_service, "load", read)
        await inbox_manager.call("files.save", path="march.md", text=theirs)
        return data

    monkeypatch.setattr(file_service, "load", someone_saves_after_the_read)
    with pytest.raises(ToolFailed, match="at the same moment, so nothing was changed"):
        await inbox_manager.call("files.edit", path="march.md", before="Total: 42", after="Total: 43")
    assert (await inbox_manager.call("files.read", path="march.md"))["text"] == theirs


@pytest.mark.parametrize("kept_in", ["the database", "the organization's own bucket"])
async def test_changing_and_searching_work_wherever_files_are_kept(
    kept_in: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    bucket = FakeS3()
    if kept_in != "the database":

        async def own_bucket(*_args: Any, **_kwargs: Any) -> OrgStorage:
            return OrgStorage(_storage(bucket), "s3:r2.example.com/files/team")

        monkeypatch.setattr(storage_service, "open_storage", own_bucket)
    async with a_bot_at_work("Scout", TEST_SETTINGS.model_copy(update={"local_files": False})) as work:
        for month in ("march", "april"):
            await work.call("files.save", path=f"{month}.md", text=REPORT)
        await work.call("files.edit", path="march.md", before="Total: 42", after="Total: 43")
        found = await work.call("files.search", query="Total")
        assert {(m["path"], m["text"]) for m in found["matches"]} == {
            ("march.md", "Total: 43"),
            ("april.md", "Total: 42"),
        }
    if kept_in != "the database":
        assert bucket.objects["team/botdesk/scout/march.md"] == REPORT.replace("42", "43").encode()


async def test_what_a_bot_writes_is_text_whatever_the_name_says(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="app/Dockerfile", text="FROM python:3.13\n")
    await inbox_manager.call("files.edit", path="app/Dockerfile", before="3.13", after="3.14")
    assert (await inbox_manager.call("files.read", path="app/Dockerfile"))["text"] == "FROM python:3.14\n"


async def test_a_bot_finds_words_in_all_its_text_files(inbox_manager: BotAtWork) -> None:
    await inbox_manager.call("files.save", path="reports/march.md", text=REPORT)
    await inbox_manager.call("files.save", path="reports/april.md", text="# April\r\nTOTAL: 50\r\n")
    await inbox_manager.call("files.save", path="todo.txt", text="ask Ali for the total")
    await inbox_manager.call("files.save", path="brand.md", text="Total: shared", shared=True)

    found = await inbox_manager.call("files.search", query="total:")
    assert {(m["path"], m["line"], m["text"]) for m in found["matches"]} == {
        ("reports/march.md", 3, "Total: 42"),
        ("reports/april.md", 2, "TOTAL: 50"),
    }
    assert (found["lines_found"], found["files_searched"], "note" in found) == (2, 3, False)
    march = next(m for m in found["matches"] if m["path"] == "reports/march.md")
    rest = await inbox_manager.call("files.read", path="reports/march.md", start=march["start"])
    assert rest["text"].startswith("Total: 42")

    async def paths(**args: Any) -> list[str]:
        return sorted(m["path"] for m in (await inbox_manager.call("files.search", **args))["matches"])

    assert await paths(query=r"total: \d+$", pattern=True, folder="/reports/") == [
        "reports/april.md",
        "reports/march.md",
    ]
    assert await paths(query="Total:", match_case=True) == ["reports/march.md"]
    assert await paths(query="total", shared=True) == ["brand.md"]
    assert await paths(query=r"\d+") == []  # not a pattern unless it says so


async def test_a_search_says_what_it_left_out(inbox_manager: BotAtWork, monkeypatch: pytest.MonkeyPatch) -> None:
    await inbox_manager.call("files.save", path="log.txt", text="error here\n" * 100)
    await inbox_manager.call("files.save", path="big.txt", text="error " * 1_000)
    monkeypatch.setattr(file_tools, "MAX_SEARCHED_FILE", 5_000)
    found = await inbox_manager.call("files.search", query="error")
    assert (len(found["matches"]), found["lines_found"]) == (15, 100)
    assert "85 more lines fit" in found["note"] and "1 files weren't searched" in found["note"]
    with pytest.raises(NotDone, match=r"That pattern can't be read: .*Correct it") as unreadable:
        await inbox_manager.call("files.search", query="(open", pattern=True)
    assert unreadable.value.retry == Retry.other_arguments("query", "pattern")


def test_a_pattern_that_never_finishes_is_given_up(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(text_files, "SEARCH_SECONDS", 0.3)
    started = time.monotonic()
    search = Search(r"^(a|aa)+$", pattern=True).through({"a.txt": "aaa", "b.txt": "a" * 60 + "b"})
    assert search.out_of_time and time.monotonic() - started < 3
    assert (search.searched, [m.path for m in search.matches]) == (1, ["a.txt"])


def test_a_long_line_shows_the_part_that_fits() -> None:
    line = "x" * 5_000 + " needle " + "y" * 5_000
    (match,) = Search("needle").through({"a.json": f"first\n{line}"}).matches
    assert "needle" in match.text and len(match.text) <= 160
    assert f"first\n{line}"[match.start :].startswith(match.text)
