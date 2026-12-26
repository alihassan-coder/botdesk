"""The lessons migration makes the table the model describes, and takes it away again. Run with Alembic on a scratch
SQLite file."""

from pathlib import Path

from sqlalchemy import create_engine, inspect

from src.models import Lesson
from tests.platform.test_migration_bindings import _alembic

BEFORE, AFTER = "3f8a6c1d7b42", "7d2c5e9b1a43"


def test_the_table_is_the_models(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", AFTER)
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    found, model = inspect(engine), Lesson.__table__

    assert {column["name"]: column["nullable"] for column in found.get_columns("lessons")} == {
        column.name: column.nullable for column in model.columns
    }
    assert {index["name"] for index in found.get_indexes("lessons")} == {
        "ix_lessons_bot_id_status",
        "ix_lessons_org_id",
        "ix_lessons_thread_id",
        "ix_lessons_for_user_id",
        "ix_lessons_replaces_id",
    }
    keys = found.get_foreign_keys("lessons")
    assert {(key["constrained_columns"][0], key["options"].get("ondelete")) for key in keys} == {
        (key.parent.name, key.ondelete) for key in model.foreign_keys
    }
    assert [each["column_names"] for each in found.get_unique_constraints("lessons")] == [["run_id"]]

    engine.dispose()
    _alembic(database, "downgrade", BEFORE)
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    assert "lessons" not in inspect(engine).get_table_names()
    engine.dispose()
