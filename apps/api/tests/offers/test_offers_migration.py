"""The offers migration makes the table the model describes, and takes it away again. Run with Alembic on a scratch
SQLite file."""

from pathlib import Path

from sqlalchemy import create_engine, inspect

from src.models import Offer
from tests.platform.test_migration_bindings import _alembic

BEFORE, AFTER = "5c8e1b7f4a29", "a3f6d8b20c71"


def test_the_table_is_the_models(tmp_path: Path) -> None:
    database = tmp_path / "botdesk.db"
    _alembic(database, "upgrade", AFTER)
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    found, model = inspect(engine), Offer.__table__

    assert {column["name"]: column["nullable"] for column in found.get_columns("offers")} == {
        column.name: column.nullable for column in model.columns
    }
    assert {index["name"] for index in found.get_indexes("offers")} == {index.name for index in model.indexes}  # type: ignore[attr-defined]
    keys = found.get_foreign_keys("offers")
    assert {(key["constrained_columns"][0], key["options"].get("ondelete")) for key in keys} == {
        (key.parent.name, key.ondelete) for key in model.foreign_keys
    }

    engine.dispose()
    _alembic(database, "downgrade", BEFORE)
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    assert "offers" not in inspect(engine).get_table_names()
    engine.dispose()
