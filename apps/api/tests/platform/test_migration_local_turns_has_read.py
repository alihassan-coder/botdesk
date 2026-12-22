"""The local_turns.has_read migration: a session an old turn left may already know this computer's files,
so turns with recorded steps count as having read. Alembic on a scratch SQLite file, up then down."""

import sqlite3
from pathlib import Path

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "7c3e9a1f5d20", "e6b0c4d92f17"


def test_turns_with_steps_count_as_having_read(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    user = _insert(db, "users", email="ali@acme.dev")
    org = _insert(db, "organizations")
    bot = _insert(db, "bots", org_id=org, created_by=user, handle="coder")
    thread = _insert(db, "threads", org_id=org, kind="dm", bot_id=bot, created_by=user)
    turns = [
        _insert(db, "local_turns", org_id=org, thread_id=thread, bot_id=bot, steps=steps,
                run_id=_insert(db, "runs", org_id=org, bot_id=bot, thread_id=thread))
        for steps in (0, 3)
    ]  # fmt: skip
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    assert dict(db.execute("SELECT id, has_read FROM local_turns")) == {turns[0]: 0, turns[1]: 1}
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert "has_read" not in [column[1] for column in db.execute("PRAGMA table_info(local_turns)")]
    db.close()
