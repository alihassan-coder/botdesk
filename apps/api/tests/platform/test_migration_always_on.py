"""The migration for computers that are always on (ADR 0052): the ones linked before are the desktop app's, the
server before it goes on linking them, and a person has one open code."""

import sqlite3
from pathlib import Path

import pytest

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "e3b7a90d5c24", "b7c2e5f81a94"


def test_linked_computers_stay_the_apps_and_each_person_has_one_code(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    _insert(db, "desktops", user_id=user, token_hash="a")
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    _insert(db, "desktops", user_id=user, token_hash="b")  # as the old version does: it doesn't know the column
    assert db.execute("SELECT always_on FROM desktops").fetchall() == [(0,), (0,)]
    code = "INSERT INTO desktop_link_codes (user_id, code_hash, expires_at, created_at) VALUES (?, ?, '', '')"
    db.execute(code, (user, "hash"))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute(code, (user, "another"))
    db.execute("DELETE FROM desktops")
    db.execute("DELETE FROM users")
    assert db.execute("SELECT * FROM desktop_link_codes").fetchall() == []
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert "always_on" not in [column[1] for column in db.execute("PRAGMA table_info(desktops)")]
    db.close()
