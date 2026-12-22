"""The local agents migration (ADR 0033): `desktops`, `local_turns` and `approvals.local_turn_id`, and room
for the "local_agent_unavailable" error code. Down again, runs waiting for a desktop are cancelled and the
approvals of local turns go. Alembic on a scratch SQLite file."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "2d5a22ea81a3", "7c3e9a1f5d20"
WITH_PLAN = "a4d81c6be073"
BEFORE_WAITS, WAITS = "d27b6e90c4a8", "c91f4e2ab7d0"


def test_upgrade_adds_desktops_and_local_turns_and_downgrade_cancels_runs_waiting_for_one(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="coder")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)
    desktop = _insert(db, "desktops", user_id=user, token_hash="a" * 64, token_hint="1234")
    waiting = _insert(
        db, "runs", org_id=org, bot_id=bot, thread_id=thread, status="waiting_desktop", error_code="x" * 23
    )
    done = _insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread, status="succeeded")
    turn = _insert(
        db,
        "local_turns",
        org_id=org,
        run_id=waiting,
        thread_id=thread,
        desktop_id=desktop,
        agent="claude-code",
        model="sonnet",
        state="working",
    )
    call = _insert(db, "tool_executions", org_id=org, run_id=waiting, tool_call_id="a:1", tool_name="local.x.Bash")
    common = {"org_id": org, "run_id": waiting, "thread_id": thread, "bot_id": bot, "risk": "destructive"}
    local = _insert(db, "approvals", **common, tool_execution_id=call, local_turn_id=turn, status="pending")
    db.commit()
    assert db.execute("SELECT agents FROM desktops").fetchone() == ("[]",)
    db.execute("DELETE FROM desktops WHERE id = ?", (desktop,))  # unlinking keeps the turn, without its desktop
    assert db.execute("SELECT desktop_id FROM local_turns").fetchone() == (None,)
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    names = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert not {"desktops", "local_turns"} & names
    assert dict(db.execute("SELECT id, status FROM runs")) == {waiting: "cancelled", done: "succeeded"}
    assert db.execute("SELECT id FROM approvals WHERE id = ?", (local,)).fetchall() == []
    assert "local_turn_id" not in [column[1] for column in db.execute("PRAGMA table_info(approvals)")]
    db.close()


def test_the_plan_of_a_local_turn_comes_and_goes_and_turns_stay(tmp_path: Path) -> None:
    """ADR 0036: a nullable column, so a server still on the old version keeps writing turns."""
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="coder")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)
    run = _insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread, status="waiting_desktop")
    turn = _insert(db, "local_turns", org_id=org, run_id=run, thread_id=thread, agent="codex", model="default")
    db.commit()
    db.close()

    _alembic(database, "upgrade", WITH_PLAN)
    db = sqlite3.connect(database)
    assert db.execute("SELECT id, plan FROM local_turns").fetchall() == [(turn, None)]
    db.close()

    _alembic(database, "upgrade", WAITS)  # ADR 0040: nothing waited before
    db = sqlite3.connect(database)
    found = db.execute("SELECT attempts, waiting_reason, resume_at, full_prompt, switched_to FROM local_turns")
    assert found.fetchall() == [(0, None, None, None, None)]
    db.execute("UPDATE local_turns SET state = 'waiting_limit'")
    db.commit()
    db.close()

    _alembic(database, "downgrade", WITH_PLAN)  # the old version doesn't know a turn that waits
    db = sqlite3.connect(database)
    assert db.execute("SELECT state FROM local_turns").fetchall() == [("failed",)]
    db.close()

    _alembic(database, "downgrade", AFTER)
    db = sqlite3.connect(database)
    assert db.execute("SELECT id FROM local_turns").fetchall() == [(turn,)]
    assert "plan" not in [column[1] for column in db.execute("PRAGMA table_info(local_turns)")]
    db.close()


def test_runs_made_before_or_by_an_older_server_havent_read_a_computer(tmp_path: Path) -> None:
    """ADR 0042: the database fills in the default for a server that doesn't know the column."""
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", WITH_PLAN)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="coder")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)
    before = _insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread)
    db.commit()
    db.close()

    _alembic(database, "upgrade", "d27b6e90c4a8")
    db = sqlite3.connect(database)
    assert db.execute("SELECT id, has_read FROM runs").fetchall() == [(before, 0)]
    db.close()

    _alembic(database, "downgrade", WITH_PLAN)
    db = sqlite3.connect(database)
    assert db.execute("SELECT id FROM runs").fetchall() == [(before,)]
    db.close()
