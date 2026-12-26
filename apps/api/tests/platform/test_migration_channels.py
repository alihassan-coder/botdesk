"""The Slack migration (ADR 0063): chats that were there stay as they were, one Slack person is one member, and down
again the chats stay. Alembic on a scratch SQLite file."""

import sqlite3
import uuid
from pathlib import Path

import pytest

from tests.platform.test_migration_bindings import _alembic, _insert

BEFORE, AFTER = "7d4a1f9c3e58", "c4a7e1d93f58"
TABLES = {
    "channel_apps",
    "channel_accounts",
    "channel_link_codes",
    "channel_chats",
    "channel_updates",
    "channel_deliveries",
}


def _tables(db: sqlite3.Connection) -> set[str]:
    return {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}


def test_one_slack_person_is_one_member_and_down_again_the_chats_stay(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", BEFORE)
    db = sqlite3.connect(database)
    org = _insert(db, "organizations", name="Acme", slug="acme")
    sara, omar = (_insert(db, "users", email=f"{name}@acme.dev", handle=name) for name in ("sara", "omar"))
    thread = _insert(db, "threads", org_id=org, kind="dm", title="Ada", created_by=sara)
    db.commit()
    db.close()

    _alembic(database, "upgrade", AFTER)
    db = sqlite3.connect(database)
    db.execute("PRAGMA foreign_keys=ON")
    assert db.execute("SELECT began_in FROM threads").fetchall() == [(None,)]
    app = _insert(db, "channel_apps", org_id=org, kind="slack", external_id="T1/B1")
    account = _insert(db, "channel_accounts", channel_app_id=app, external_user_id="U1", user_id=sara)
    assert db.execute("SELECT may_approve FROM channel_accounts").fetchall() == [(1,)]
    _insert(db, "channel_chats", channel_app_id=app, account_id=account, thread_id=thread, external_chat_id="D1")
    db.commit()
    with pytest.raises(sqlite3.IntegrityError):  # already somebody else's
        _insert(db, "channel_accounts", channel_app_id=app, external_user_id="U1", user_id=omar)
    db.rollback()
    seen = {"channel_app_id": app, "account_id": account, "external_chat_id": "D1", "external_message_id": "1.1"}
    _insert(db, "channel_updates", **seen)
    with pytest.raises(sqlite3.IntegrityError):  # the same message again
        _insert(db, "channel_updates", **seen)
    db.rollback()
    db.execute("DELETE FROM channel_accounts WHERE id = ?", (account,))  # disconnected: the chat stays
    assert db.execute("SELECT COUNT(*) FROM channel_chats").fetchone() == (0,)
    assert db.execute("SELECT id FROM threads").fetchall() == [(thread,)]
    db.commit()
    db.close()

    _alembic(database, "downgrade", BEFORE)
    db = sqlite3.connect(database)
    assert not TABLES & _tables(db)
    assert db.execute("SELECT id FROM threads").fetchall() == [(thread,)]
    assert uuid.UUID(thread)
    db.close()
