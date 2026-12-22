"""The earned trust migration (ADR 0041 §3): `promotions` and `approvals.note`. At most one open question
per bot, a chapter outlives the rule it was about, and down again the approvals stay. Alembic on a scratch
SQLite file."""

import sqlite3
from pathlib import Path

import pytest

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "e6b0c4d92f17", "9b4e7d2c6a18"


def test_upgrade_adds_promotions_and_notes_and_downgrade_keeps_the_approvals(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="scout")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)
    run = _insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread, status="succeeded")
    call = _insert(db, "tool_executions", org_id=org, run_id=run, tool_call_id="a:1", tool_name="demo.draft_email")
    common = {"org_id": org, "run_id": run, "thread_id": thread, "bot_id": bot, "risk": "write-external"}
    approval = _insert(db, "approvals", **common, tool_execution_id=call, status="denied", note="Wrong attachment")
    rule = _insert(db, "approval_rules", org_id=org, bot_id=bot, tool_name="demo.draft_email")
    kind = {"org_id": org, "bot_id": bot, "tool_name": "demo.draft_email", "command_prefix": None}
    accepted = _insert(db, "promotions", **kind, status="accepted", rule_id=rule, approval_id=approval)
    _insert(db, "promotions", **kind, status="offered")
    db.commit()

    with pytest.raises(sqlite3.IntegrityError):  # one open question per bot
        _insert(db, "promotions", **kind, status="offered")
    db.rollback()
    db.execute("DELETE FROM approval_rules WHERE id = ?", (rule,))
    assert db.execute("SELECT status, rule_id FROM promotions WHERE id = ?", (accepted,)).fetchone() == (
        "accepted",
        None,
    )
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert "promotions" not in {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    assert "note" not in [column[1] for column in db.execute("PRAGMA table_info(approvals)")]
    assert db.execute("SELECT id, status FROM approvals").fetchall() == [(approval, "denied")]
    db.close()
