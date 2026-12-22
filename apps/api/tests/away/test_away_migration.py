"""The away report's migration: nullable columns on `memberships`, so nobody is "seen" or emailed because
of it. Alembic on a scratch SQLite file."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "7c3e9a1f5d20", "a4e8c2f6d1b9"
COLUMNS = {"last_seen_at", "previously_seen_at", "daily_email_minute", "daily_email_handled_at"}


def _columns(db: sqlite3.Connection) -> set[str]:
    return {row[1] for row in db.execute("PRAGMA table_info(memberships)")}


def test_members_start_with_nothing_seen_and_no_email_and_it_can_be_undone(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    user, org = _insert(db, "users", email="ali@acme.dev"), _insert(db, "organizations")
    db.execute(
        "INSERT INTO memberships (org_id, user_id, role, created_at) VALUES (?, ?, 'owner', CURRENT_TIMESTAMP)",
        (org, user),
    )
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    assert _columns(db) >= COLUMNS
    db.row_factory = sqlite3.Row
    member = dict(db.execute("SELECT * FROM memberships").fetchone())
    assert {member[column] for column in COLUMNS} == {None}
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert not _columns(db) & COLUMNS
    db.close()
