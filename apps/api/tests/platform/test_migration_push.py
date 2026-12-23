"""The phone notifications migration (ADR 0048): a device goes with its sign-in, nobody is told twice, and
down again people stay signed in. Alembic on a scratch SQLite file."""

import sqlite3
import uuid
from pathlib import Path

import pytest

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "9b4e7d2c6a18", "7d1e5c9a3b60"
TABLES = {"push_keys", "push_subscriptions", "push_notices", "push_settings"}


def _tables(db: sqlite3.Connection) -> set[str]:
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_devices_go_with_their_sign_in_and_down_again_people_stay_signed_in(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    sessions = [_insert(db, "sessions", user_id=user, token_hash=token) for token in ("a", "b")]
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    assert db.execute("SELECT DISTINCT looked_at FROM sessions").fetchall() == [(None,)]
    for session in sessions:
        _insert(db, "push_subscriptions", user_id=user, session_id=session, endpoint=f"https://p/{session}")
    approval = uuid.uuid4().hex
    _insert(db, "push_notices", user_id=user, kind="approval", subject_id=approval)
    db.commit()
    with pytest.raises(sqlite3.IntegrityError):  # told once
        _insert(db, "push_notices", user_id=user, kind="approval", subject_id=approval)
    db.rollback()
    db.execute("DELETE FROM sessions WHERE id = ?", (sessions[0],))
    assert db.execute("SELECT session_id FROM push_subscriptions").fetchall() == [(sessions[1],)]
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert not TABLES & _tables(db)
    assert "looked_at" not in [column[1] for column in db.execute("PRAGMA table_info(sessions)")]
    assert db.execute("SELECT id FROM sessions").fetchall() == [(sessions[1],)]
    db.close()
