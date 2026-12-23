"""The Undo migration (ADR 0051): what bots did before it can't be undone, replaced files go with their bot, and
down again their bytes don't stay behind. Alembic on a scratch SQLite file."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "a52e7c4d18f6", "e3b7a90d5c24"
UNDO = {"undo_state", "undo_detail", "undo_by", "undo_at", "undo_message_id"}


def _columns(db: sqlite3.Connection, table: str) -> set[str]:
    return {column[1] for column in db.execute(f"PRAGMA table_info({table})")}


def test_replaced_files_come_with_their_bot_and_leave_nothing_behind(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    org = _insert(db, "organizations", name="Acme", slug="acme")
    bots = [_insert(db, "bots", org_id=org, name=name, handle=name) for name in ("scout", "sam")]
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    assert _columns(db, "tool_executions") >= UNDO
    for bot in bots:
        _insert(db, "file_versions", org_id=org, bot_id=bot, path="plan.md", storage_key=f"botdesk/_replaced/{bot}/x")
    db.execute("DELETE FROM bots WHERE id = ?", (bots[0],))
    assert db.execute("SELECT bot_id FROM file_versions").fetchall() == [(bots[1],)]
    for key in ("botdesk/_replaced/1/plan.md", "botdesk/scout/plan.md", "botdesk/xreplaced/plan.md"):
        db.execute("INSERT INTO file_blobs (org_id, storage_key, size_bytes, data) VALUES (?, ?, 1, 'x')", (org, key))
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert not UNDO & _columns(db, "tool_executions")
    assert _columns(db, "file_versions") == set()
    kept = {key for (key,) in db.execute("SELECT storage_key FROM file_blobs")}
    assert kept == {"botdesk/scout/plan.md", "botdesk/xreplaced/plan.md"}
    db.close()
