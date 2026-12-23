"""The migration for local turns that wait (ADR 0040). The server before it goes on writing turns, one at work
while it's applied carries on, and going back cancels what the old version couldn't finish."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "9b4e7d2c6a18", "c91f4e2ab7d0"


def test_turns_can_wait_and_the_old_version_still_writes_them(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="coder")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)

    def turn(state: str, **more: object) -> tuple[str, str]:
        run = _insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread, status="waiting_desktop")
        ids = {"org_id": org, "thread_id": thread, "bot_id": bot, "run_id": run}
        return run, _insert(db, "local_turns", **ids, state=state, **more)

    _, at_work = turn("working")
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    # As the old version writes one: it leaves the columns it doesn't know to their defaults.
    not_begun_run, not_begun = turn("queued")
    new = "can_resume, attempts, cut_offs, limits_used, worked_seconds, waiting_reason, taken_at"
    rows = db.execute(f"SELECT {new} FROM local_turns").fetchall()  # noqa: S608  (our names)
    assert rows == [(0, 0, 0, 0, 0, None, None)] * 2
    waiting_run, waiting = turn("waiting_limit")
    begun_run, begun = turn("queued", attempts=1)  # its limit has reset: it goes on where it left off
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    states = dict(db.execute("SELECT id, state FROM local_turns"))
    assert (states[at_work], states[waiting]) == ("working", "cancelled")
    # The old version would start it from the beginning; one nobody has begun, it may.
    assert (states[begun], states[not_begun]) == ("cancelled", "queued")
    runs = dict(db.execute("SELECT id, status FROM runs"))
    assert (runs[waiting_run], runs[begun_run], runs[not_begun_run]) == ("cancelled", "cancelled", "waiting_desktop")
    assert "waiting_reason" not in [column[1] for column in db.execute("PRAGMA table_info(local_turns)")]
    db.close()
