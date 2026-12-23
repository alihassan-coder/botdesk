"""When Undo is offered (ADR 0051): only while the record has something to go by, on receipts and on "While you were
away" alike, and with the files it would take away, so people are asked first."""

from dataclasses import replace
from typing import Any

import pytest
from sqlalchemy import delete, select, update

from src.models import Connection, ToolExecution
from src.storage import database
from tests.checking.test_check_step import Office
from tests.undo.conftest import Desk


async def _home(client: Any, org: str) -> list[dict[str, Any]]:
    report = (await client.get(f"{org}/away")).json()
    return [action for item in [*report["done"], *report["failed"]] for action in item["actions"]]


async def _offers(office: Office) -> tuple[list[Any], list[Any]]:
    """What each line offers: on the last receipt, and on Home."""
    _, receipt = await office.last()
    rows = [row["undo"] for row in receipt["rows"] if "undo" in row]
    return rows, [action["undo"] for action in await _home(office.client, office.org)]


@pytest.fixture
async def writer(office: Office) -> Office:
    await office.set_bot(security_level="autonomous")
    return office


def save(path: str, text: str) -> tuple[str, dict[str, Any]]:
    return "files__save", {"path": path, "text": text}


async def test_files_the_bot_made_are_named_and_those_it_changed_arent(writer: Office) -> None:
    writer.worker.script = [save("report.md", "one"), save("report.md", "two"), save("notes.md", "one"), "Done."]
    await writer.run("Write it")
    rows, (line,) = await _offers(writer)
    assert [row["removes"] for row in rows] == [["report.md"], [], ["notes.md"]]
    assert line["removes"] == ["notes.md", "report.md"] and len(line["actionIds"]) == 3

    newest = line["actionIds"][0]
    await writer.client.post(f"{writer.org}/actions/undo", json={"actionIds": [newest]})
    (line,) = (await _offers(writer))[1]
    assert line["removes"] == ["report.md"]
    writer.worker.script = [save("report.md", "three"), "Done."]
    await writer.run("Change it")
    assert [row["removes"] for row in (await _offers(writer))[0]] == [[]]


async def test_a_save_that_changed_nothing_offers_nothing(writer: Office) -> None:
    writer.worker.script = [save("report.md", "one"), "Done."]
    await writer.run("Write it")
    writer.worker.script = [save("report.md", "one"), "Done."]
    await writer.run("Write it again")
    rows, home = await _offers(writer)
    assert rows == [None] and sorted(offer is None for offer in home) == [False, True]


async def test_what_couldnt_be_kept_offers_nothing(writer: Office, monkeypatch: pytest.MonkeyPatch) -> None:
    writer.worker.script = [save("report.md", "one"), "Done."]
    await writer.run("Write it")

    async def not_kept(*_: Any, **__: Any) -> None:
        raise database.StorageError("The storage doesn't answer.")

    monkeypatch.setattr("src.services.file_history._set_aside", not_kept)
    writer.worker.script = [save("report.md", "two"), "Done."]
    await writer.run("Change it")
    assert (await _offers(writer))[0] == [None]


async def test_work_from_before_this_release_offers_nothing_on_home(writer: Office) -> None:
    writer.worker.script = [save("report.md", "one"), "Done."]
    run = await writer.run("Write it")
    async with writer.app.state.sessionmaker() as db:  # as the version before leaves it
        call = await db.scalar(select(ToolExecution).where(ToolExecution.run_id == run.id))
        before = {key: value for key, value in call.result.items() if key not in ("before", "sha256")}
        await db.execute(update(ToolExecution).values(result=before))
        await db.commit()
    assert (await _offers(writer))[1] == [None]


async def test_an_account_that_is_gone_offers_nothing(desk: Desk) -> None:
    registry = desk.team.app.state.runs.registry
    tool = registry.get("shelf.put")
    registry._tools[tool.name] = replace(tool, spec=replace(tool.spec, scopes=("shelf.write",)))
    await desk.did("a book", account=await desk.connect())
    assert [bool(action["undo"]) for action in await _home(desk.team.client, desk.org)] == [True]
    async with desk.team.db() as db:
        await db.execute(update(ToolExecution).values(connection_id=None))  # what Postgres does by itself
        await db.execute(delete(Connection))
        await db.commit()
    assert [bool(action["undo"]) for action in await _home(desk.team.client, desk.org)] == [False]


async def test_an_app_that_changed_nothing_offers_nothing(desk: Desk) -> None:
    await desk.did("a book", account=await desk.connect(), call={"result": {"put": ""}})
    (row,) = await desk.rows()
    assert row["undo"] is None
    assert [action["undo"] for action in await _home(desk.team.client, desk.org)] == [None]
