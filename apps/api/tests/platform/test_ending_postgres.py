"""The same on Postgres (`test_ending`): the server's own connections, and what is left on the other side."""

import pytest
from sqlalchemy import text

from src.core.config import Settings
from src.core.database import create_engine
from tests.conftest import postgres_url
from tests.platform.test_ending import HALFWAY, cancelled_halfway

IN_A_TRANSACTION = text(
    "SELECT count(*) FROM pg_stat_activity "
    "WHERE datname = current_database() AND pid <> pg_backend_pid() AND xact_start IS NOT NULL"
)


@pytest.mark.parametrize("times", [1, 2])
@pytest.mark.parametrize("statement", HALFWAY, ids=["update", "select"])
async def test_what_was_cancelled_halfway_leaves_no_transaction(statement: str, times: int) -> None:
    engine = create_engine(Settings(database_url=postgres_url(), _env_file=None).sqlalchemy_url)
    try:
        await cancelled_halfway(engine, statement, times)
        async with engine.connect() as db:
            assert await db.scalar(IN_A_TRANSACTION) == 0
    finally:
        async with engine.begin() as db:
            await db.execute(text("DROP TABLE IF EXISTS halfway"))
        await engine.dispose()
