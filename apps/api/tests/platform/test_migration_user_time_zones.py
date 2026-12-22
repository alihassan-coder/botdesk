"""The `users.timezone` migration: members from before it have none (their bots use UTC) until their browser
says it. Alembic on a scratch SQLite file."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "7c3e9a1f5d20", "b1d6f3a8c2e4"


def test_upgrade_adds_an_empty_time_zone_and_downgrade_drops_it(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    _insert(db, "users", email="ali@acme.dev")
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    assert db.execute("SELECT timezone FROM users").fetchall() == [(None,)]
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert "timezone" not in [column[1] for column in db.execute("PRAGMA table_info(users)")]
    assert db.execute("SELECT email FROM users").fetchall() == [("ali@acme.dev",)]
    db.close()
