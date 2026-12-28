"""TEMPORARY (`pytest -p tests.support.probe_lock`): which connections to SQLite are thrown away with a statement still
open, in which test, and who holds on when the database is locked."""

import gc
import os
import sqlite3
import uuid
import weakref
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

OUT = Path(os.environ.get("PROBE_OUT", "."))
NAME = f"{os.environ.get('PROBE_NAME', 'x')}"
left: "weakref.WeakSet[Tracked]" = weakref.WeakSet()


def note(what: str, sql: str) -> None:
    test = os.environ.get("PYTEST_CURRENT_TEST", "?").split("::")[-1].split(" ")[0].split("[")[0]
    with (OUT / f"{NAME}-{os.getpid()}-{uuid.uuid4().hex[:6]}.log").open("a") as file:
        file.write(f"{NAME} | {what} | {test} | {' '.join(sql.split())[:90]}\n")


class Tracked(sqlite3.Cursor):
    rows_open, sql = False, ""

    def execute(self, sql: str, *args: Any) -> Any:
        self.sql = sql
        try:
            found = super().execute(sql, *args)
        except sqlite3.OperationalError as error:
            holding = [each.sql for each in list(left)]
            note(str(error)[:40], f"{sql[:40]} <- left open: {holding or 'nothing'}")
            raise
        self.rows_open = self.description is not None
        return found

    def fetchall(self) -> Any:
        found = super().fetchall()
        self.rows_open = False
        return found

    def close(self) -> None:
        self.rows_open = False
        super().close()


def tracks(base: Any) -> Any:
    class Connection(base):  # type: ignore[misc]
        def __init__(self, *args: Any, **options: Any) -> None:
            super().__init__(*args, **options)
            self.mine: weakref.WeakSet[Tracked] = weakref.WeakSet()

        def cursor(self, *_: Any, **__: Any) -> Any:
            cursor = super().cursor(Tracked)
            self.mine.add(cursor)
            return cursor

        def close(self) -> None:
            for cursor in list(self.mine):
                if cursor.rows_open:
                    left.add(cursor)
                    note(f"thrown away open, in a transaction: {self.in_transaction}", cursor.sql)
            super().close()

    return Connection


@pytest.fixture(autouse=True)
def tracked(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from src.core import database

    kind = tracks(getattr(database, "_LetsGo", sqlite3.Connection))

    def connect(path: str, **options: Any) -> Any:
        connection = database._StopsOnce(lambda: sqlite3.connect(path, factory=kind, **options), iter_chunk_size=64)
        connection._thread.daemon = True
        return connection

    monkeypatch.setattr(database, "_connect_sqlite", connect)
    if os.environ.get("PROBE_NO_GC"):
        gc.disable()
    yield
    gc.enable()


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item: Any, call: Any) -> Any:
    report = (yield).get_result()
    if report.when == "call":
        note(f"TEST {report.outcome}", "")
