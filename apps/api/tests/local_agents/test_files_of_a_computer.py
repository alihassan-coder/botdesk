"""Files between a member's computer and BotDesk (ADR 0057): what a local agent sends is there to open in the
chat, what people attached can be copied to the computer, and only a bot on a computer has these tools."""

import hashlib
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from src.models import File, Run
from src.plugins.files import ON_A_COMPUTER
from src.runtime import toolset
from tests.local_agents.conftest import Desk
from tests.local_agents.desktops import DESKTOP, bearer
from tests.local_agents.test_local_tools import call, calls, working

REPORT = b"PK\x03\x04 not really a workbook \x00\xff"


async def send(desk: Desk, turn: str, data: bytes = REPORT, *, path: str = "march.xlsx", call_id: str = "c1") -> Any:
    answer = await post(desk, turn, data, path=path, call_id=call_id)
    assert answer.status_code == 200, answer.text
    return answer.json()


async def post(desk: Desk, turn: str, data: bytes, **query: str) -> httpx.Response:
    params = {"callId": query.get("call_id", "c1"), "path": query.get("path", "march.xlsx")}
    headers = {**bearer(desk.token), "content-type": "application/octet-stream"}
    return await desk.client.post(f"{DESKTOP}/turns/{turn}/files", content=data, params=params, headers=headers)


async def fetch(desk: Desk, turn: str, path: str, *, shared: bool = False) -> httpx.Response:
    return await desk.post(turn, "files/fetch", {"path": path, "shared": shared})


async def files(desk: Desk) -> list[File]:
    async with desk.db() as db:
        return list(await db.scalars(select(File).order_by(File.path)))


async def test_the_app_is_told_about_the_two_tools_apart_from_the_others(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    listed = (await desk.client.get(f"{DESKTOP}/turns/{turn}/tools", headers=bearer(desk.token))).json()

    tools = {tool["name"]: tool for tool in listed["fileTools"]["tools"]}
    assert set(tools) == {"files__send", "files__fetch"}
    assert set(tools["files__send"]["inputSchema"]["properties"]) == {"path", "name"}  # a path on the computer
    assert (tools["files__send"]["readOnly"], tools["files__fetch"]["readOnly"]) == (False, True)
    assert listed["fileTools"]["maxBytes"] >= 4 * 1024 * 1024
    assert "can't open this computer's folders" in listed["fileTools"]["instructions"]
    assert not {"files__send", "files__fetch"} & {tool["name"] for tool in listed["tools"]}  # an older app can't


async def test_a_file_the_agent_sends_is_in_its_folder_and_under_its_reply(desk: Desk) -> None:
    thread, turn, run_id = await working(desk, "Make the March sheet")

    sent = await send(desk, turn)

    assert (sent["status"], sent["isError"]) == ("done", False), sent
    assert "march.xlsx" in sent["text"]
    (file,) = await files(desk)
    assert (file.path, str(file.bot_id), file.run_id) == ("march.xlsx", desk.bot_id, run_id)
    assert file.sha256 == hashlib.sha256(REPORT).hexdigest()
    (done,) = await calls(desk, run_id)
    assert (done.tool_name, done.status, done.decision) == ("files.send", "succeeded", "auto")

    await desk.finish(turn, reply="Here it is.")

    reply = (await desk.messages(thread))[-1]
    (card,) = [part for part in reply["parts"] if part["type"] == "file"]
    assert (card["fileId"], card["path"]) == (str(file.id), "march.xlsx")
    content = await desk.client.get(f"{desk.org}/files/{file.id}/content")
    assert content.content == REPORT


async def test_the_app_may_ask_again_and_the_file_is_sent_once(desk: Desk) -> None:
    _, turn, run_id = await working(desk)

    first, again = await send(desk, turn), await send(desk, turn)

    assert first == again
    assert len(await calls(desk, run_id)) == 1


async def test_a_file_changed_before_it_is_sent_again_is_sent_as_it_is_now(desk: Desk) -> None:
    """The app gives a call it makes again the same id, and reads the file anew."""
    _, turn, run_id = await working(desk)
    await send(desk, turn, b"old")

    await send(desk, turn, b"new")

    (file,) = await files(desk)
    assert file.sha256 == hashlib.sha256(b"new").hexdigest()
    assert len(await calls(desk, run_id)) == 2


@pytest.mark.parametrize(
    ("title", "detail", "outside"),
    [
        ("Read from-botdesk/plan.pdf", None, True),
        ("Read a file", "C:\\work\\from-botdesk\\plan.pdf", True),
        ("Read from-the-web/shop.example.com-1a2b3c.png", None, True),  # what the browser saved (ADR 0058)
        ("Read notes.md", None, False),
    ],
)
async def test_a_copy_from_an_earlier_turn_is_still_outside_text(
    desk: Desk, title: str, detail: str | None, outside: bool
) -> None:
    _, turn, run_id = await working(desk)

    step = {"type": "step", "id": "s1", "title": title, "kind": "read", "status": "succeeded", "detail": detail}
    assert (await desk.post(turn, "events", {"events": [step]})).status_code == 200

    assert (await desk.run(run_id)).tainted is outside


async def test_the_same_name_replaces_the_file_and_undo_puts_the_old_one_back(desk: Desk) -> None:
    _, turn, run_id = await working(desk)
    await send(desk, turn, b"first")
    await send(desk, turn, b"second", call_id="c2")
    await desk.finish(turn, reply="Done.")
    (file,) = await files(desk)
    assert file.sha256 == hashlib.sha256(b"second").hexdigest()

    second = max(await calls(desk, run_id), key=lambda made: made.created_at)
    undone = await desk.client.post(f"{desk.org}/actions/undo", json={"actionIds": [str(second.id)]})
    await desk.idle()

    assert undone.status_code == 200, undone.text
    (file,) = await files(desk)
    assert file.sha256 == hashlib.sha256(b"first").hexdigest()


async def test_a_name_that_leaves_the_folder_and_a_file_too_big_are_refused(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    outside = await send(desk, turn, path="../other/march.xlsx")
    assert outside["isError"] is True

    desk.app.state.settings = desk.app.state.settings.model_copy(update={"file_max_mb": 0})
    too_big = await post(desk, turn, b"x", call_id="c2")
    assert too_big.status_code == 413
    assert too_big.json()["detail"] == "That file is too big for this BotDesk server."
    assert await files(desk) == []


async def test_a_file_people_attached_is_copied_as_it_is_and_counts_as_outside_text(desk: Desk) -> None:
    uploaded = await desk.client.post(f"{desk.org}/files", files={"file": ("plan.pdf", REPORT, "application/pdf")})
    assert uploaded.status_code == 201, uploaded.text
    _, turn, run_id = await working(desk, "What's in the plan?")

    got = await fetch(desk, turn, "plan.pdf", shared=True)

    assert (got.status_code, got.headers["content-type"]) == (200, "application/octet-stream")
    assert got.content == REPORT
    async with desk.db() as db:
        run = await db.get(Run, run_id)
        assert run is not None and run.tainted
    (made,) = await calls(desk, run_id)
    assert (made.tool_name, made.status, made.args["path"]) == ("files.fetch", "succeeded", "plan.pdf")
    assert (await fetch(desk, turn, "plan.pdf", shared=True)).content == REPORT  # as often as it likes


async def test_a_file_that_isnt_there_says_so_as_json(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    missing = await fetch(desk, turn, "nothing.pdf")

    assert (missing.status_code, missing.json()["isError"]) == (200, True)
    assert "There's no file called nothing.pdf in your folder" in missing.json()["text"]


async def test_as_an_ordinary_call_there_is_no_such_tool(desk: Desk) -> None:
    _, turn, _ = await working(desk)

    refused = await call(desk, turn, "files__send", {"path": "march.xlsx", "sha256": "0"})

    assert refused["isError"] is True
    assert await files(desk) == []


async def test_a_run_that_isnt_on_a_computer_never_has_them(desk: Desk) -> None:
    _, _, run_id = await working(desk)
    async with desk.db() as db:
        elsewhere = await toolset.load(db, desk.app.state.runs.registry, run_id)
        there = await toolset.load(db, desk.app.state.runs.registry, run_id, on_a_computer=True)

    assert {tool.name for tool in there.tools()} - {tool.name for tool in elsewhere.tools()} == ON_A_COMPUTER


async def test_a_turn_that_ended_and_another_computers_turn_take_no_files(desk: Desk) -> None:
    _, turn, _ = await working(desk)
    await desk.finish(turn, reply="Done.")

    assert (await post(desk, turn, REPORT)).status_code == 409
    assert (await fetch(desk, turn, "plan.pdf")).status_code == 409
    assert await files(desk) == []
